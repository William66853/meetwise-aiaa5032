"""Matched prompt-lookup decoding policies. CPU trace replay or explicit local GPU model."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from statistics import mean
from time import perf_counter

from meetwise.inference import PROMPTS

ROOT = Path(__file__).resolve().parents[1]
POLICIES = ("off", "fixed2", "fixed4", "dynamic")


def propose(prefix, k):
    """Find the most recent earlier suffix match; only already-visible units can be copied."""
    if k:
        for width in (3, 2, 1):
            if len(prefix) <= width:
                continue
            suffix = prefix[-width:]
            for i in range(len(prefix)-width-1, -1, -1):
                if prefix[i:i+width] == suffix:
                    return prefix[i+width:i+width+k]
    return []


def decode(prompt, policy, first, verify, maximum, eos=()):
    output = [first]
    rounds = accepted = drafted = verified = 0
    k = {"off":0, "fixed2":2, "fixed4":4, "dynamic":2}[policy]
    history = Counter()
    while len(output) < maximum and output[-1] not in eos:
        history[k] += 1
        draft = propose(prompt + output, min(k, maximum-len(output)-1))
        target = verify(output, draft)
        rounds += 1
        verified += 1 + len(draft)
        drafted += len(draft)
        matched = 0
        for i, token in enumerate(target):
            output.append(token)
            same = i < len(draft) and draft[i] == token
            matched += int(same)
            if not same or token in eos or len(output) == maximum:
                break
        accepted += matched
        if policy == "dynamic" and draft:
            if matched == len(draft):
                k = min(4,k+1)
            elif matched * 2 < len(draft):
                k = max(1,k-1)
    return output, dict(rounds=rounds, drafted=drafted, accepted=accepted,
                        scored_positions=verified, length=len(output), k_histogram=dict(history))


def records():
    def read(path):
        return [json.loads(line) for line in (ROOT/path).read_text().splitlines()]
    inputs = {r["id"]:r["text"] for r in read("experiments/heldout.jsonl")}
    for row in read("evidence/gpu/quality/model_operations.jsonl"):
        if row.get("status")=="accepted" and isinstance(row.get("output"),dict):
            yield row["id"], row["operation"], inputs[row["id"]], row["output"]


def gpu_runner(path):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, DynamicCache
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(path, torch_dtype="auto", device_map={"":"cuda:0"}, local_files_only=True)
    model.eval()
    eos = model.generation_config.eos_token_id
    end = eos if isinstance(eos,list) else [eos]
    def run(op, text, policy):
        chat = [{"role":"system","content":PROMPTS[op]}, {"role":"user","content":text}]
        prompt = tokenizer.apply_chat_template(chat, tokenize=True, add_generation_prompt=True, enable_thinking=False)
        cache = DynamicCache()
        def forward(ids):
            tensor = torch.tensor([ids],device=model.device)
            result = model(input_ids=tensor,past_key_values=cache,use_cache=True)
            return result.logits[0].argmax(dim=-1).tolist()
        with torch.inference_mode():
            torch.cuda.synchronize()
            begin=perf_counter()
            first=forward(prompt)[-1]
            prefilled=perf_counter()
            def verify(output,draft):
                cache.crop(len(prompt)+len(output)-1)
                return forward([output[-1],*draft])
            output, row=decode(prompt,policy,first,verify,192,end)
            torch.cuda.synchronize()
            elapsed=perf_counter()-begin
        row.update(ttft_ms=1000*(prefilled-begin), total_ms=1000*elapsed,
                   tpot_ms=1000*(elapsed-(prefilled-begin))/(len(output)-1) if len(output)>1 else None)
        return output,row
    return run


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--gpu-model",type=Path,help="Explicitly opt into a local Hugging Face causal checkpoint on CUDA")
    ap.add_argument("--limit",type=int,default=90)
    args=ap.parse_args()
    if args.limit < 1:
        ap.error("limit must be positive")
    rows=[]
    gpu=gpu_runner(args.gpu_model) if args.gpu_model else None
    if gpu:
        gpu("extract_intent","Schedule a meeting tomorrow.","off")
    for idx,(identity,op,text,saved) in enumerate(list(records())[:args.limit]):
        lex=lambda s:re.findall(r"\w+|[^\w\s]",s)
        prompt=lex(PROMPTS[op]+" "+text)
        target=lex(json.dumps(saved,ensure_ascii=False))
        by_policy={}
        for i in range(4):
            policy=POLICIES[(idx+i)%4]
            if gpu:
                out,row=gpu(op,text,policy)
            else:
                def verify(output,draft):
                    start=len(output)
                    return target[start:start+len(draft)+1]
                out,row=decode(prompt,policy,target[0],verify,len(target))
                assert out == target
            digest=hashlib.sha256(json.dumps(out).encode()).hexdigest()
            by_policy[policy]=dict(row,output_hash=digest)
        equal=len({r["output_hash"] for r in by_policy.values()})==1
        rows.append(dict(id=identity,operation=op,output_equal=equal,policies=by_policy))
    summary={}
    for policy in POLICIES:
        data=[r["policies"][policy] for r in rows]
        summary[policy]={k:sum(x[k] for x in data) for k in ("rounds","drafted","accepted","scored_positions","length")}
        if gpu:
            for k in ("ttft_ms","total_ms","tpot_ms"):
                values=[x[k] for x in data if x[k] is not None]
                summary[policy][k]=mean(values) if values else None
    report=dict(mode="transformers_cuda_greedy" if gpu else "cpu_archived_output_replay",
                units="checkpoint token ids" if gpu else "words and punctuation from reserialized JSON",
                model=str(args.gpu_model) if gpu else None,
                requests=len(rows),identical=sum(r["output_equal"] for r in rows),summary=summary,results=rows)
    args.out.parent.mkdir(exist_ok=True,parents=True)
    args.out.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({k:v for k,v in report.items() if k!="results"}))
    if report["identical"]!=len(rows):
        raise SystemExit("Output mismatch; inspect per-request hashes before interpreting speed.")


if __name__=="__main__":
    main()
