"""Run from the project root, for example python -m experiments.bench quality --mode local."""

import argparse
import hashlib
import json
import math
import os
import platform
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from meetwise.conversation import Coordinator
from meetwise.inference import InferenceAgent, ModelError, PROMPTS
from meetwise.language import mock_backend, validate_slots, key_for, PEOPLE, EQUIPMENT, REF
from meetwise.scheduling import trusted_context, check_indices, FirstFeasibleAgent
from .dataset import read
from .oracle import expected, valid_candidate

ROOT = Path(__file__).resolve().parents[1]


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def p95(values):
    return round(sorted(values)[math.ceil(len(values) * 0.95) - 1], 2) if values else None


def fields(row, val):
    if row["intent"] != "create":
        return None
    predicted = set()
    gold = set()
    for k in ("date", "start", "end", "duration", "attendees", "people", "equipment"):

        def atoms(obj):
            v = obj.get(k)
            if v is None or v == "":
                return set()
            return {(k, str(x).lower()) for x in (v if isinstance(v, list) else [v])}

        target = atoms(row)
        given = atoms(val)
        gold.update(target)
        predicted.update(given)
    return [len(gold & predicted), len(predicted - gold), len(gold - predicted)]


def summarize(rows):
    triples = [r["field_counts"] for r in rows if r.get("field_counts") is not None]
    tp, fp, fn = [sum(t[i] for t in triples) for i in range(3)]
    asked = [r for r in rows if r.get("expected") == "needs_information"]
    candidates = [v for r in rows for v in r.get("valid_candidates", [])]
    intent_rows = [r for r in rows if "intent_correct" in r]
    valid = [r for r in rows if r.get("expected") in {"feasible", "infeasible_proven"}]
    return {
        "n": len(rows),
        "correct": sum(r["correct"] for r in rows),
        "accuracy": round(sum(r["correct"] for r in rows) / len(rows), 4) if rows else None,
        "intent_accuracy": (
            round(sum(r["intent_correct"] for r in intent_rows) / len(intent_rows), 4)
            if intent_rows
            else None
        ),
        "field_micro_f1": round(2 * tp / (2 * tp + fp + fn), 4) if 2 * tp + fp + fn else None,
        "clarification_recall": (
            round(sum(r.get("status") == "needs_information" for r in asked) / len(asked), 4)
            if asked
            else None
        ),
        "executable_correct": sum(r["correct"] for r in valid),
        "executable_n": len(valid),
        "hard_violations": sum(not x for x in candidates),
        "returned_candidates": len(candidates),
        "p95_ms": p95([r["elapsed_ms"] for r in rows]),
    }


def normal_fields(task):
    w = task.get("window", {})
    loc = task.get("location", {})
    return {
        "date": w.get("date"),
        "start": w.get("earliest_start"),
        "end": w.get("latest_end"),
        "duration": w.get("duration_min"),
        "people": sorted(
            {
                key_for(n, PEOPLE)
                for n in task.get("participants", {}).get("required", [])
                if key_for(n, PEOPLE)
            }
        ),
        "attendees": loc.get("capacity_min"),
        "equipment": loc.get("equipment", []),
    }


def validate_direct(v):
    if not isinstance(v, dict) or v.get("intent") not in {"create", "modify", "cancel", "query"}:
        raise ValueError("bad direct output")
    for key in ("people", "equipment"):
        if not isinstance(v.get(key), list) or not all(isinstance(x, str) for x in v[key]):
            raise ValueError(key)
    return v


def quality_one(row, policy, router, engine, context):
    start = time.monotonic()
    goal = expected(row, context)
    record = {"id": row["id"], "family": row["family"], "expected": goal, "policy": policy}
    try:
        if policy in {"rules", "integrated"}:
            result = engine.message({"text": row["text"], "explain": policy == "integrated"})
            task = result.get("task", {})
            intent = task.get("intent", {}).get("name")
            candidates = result.get("scheduling", {}).get("candidates", [])
            status = result["status"]
            record.update(
                field_counts=fields(row, normal_fields(task)),
                intent_correct=intent == row["intent"],
                output=result,
                valid_candidates=[valid_candidate(row, context, c) for c in candidates],
            )
            correct = (
                status == goal
                and (goal != "feasible" or bool(candidates))
                and all(record["valid_candidates"])
            )
        elif policy == "direct_task":
            val, trace = router.call(
                "direct_task",
                {"reference_date": REF.isoformat(), "timezone": "Asia/Shanghai", "text": row["text"]},
                validate_direct,
                tokens=245,
                policy="local",
            )
            counts = fields(row, val)
            correct = val["intent"] == row["intent"] and (counts is None or counts[1:] == [0, 0])
            record.update(
                output=val,
                trace=trace,
                intent_correct=val["intent"] == row["intent"],
                field_counts=counts,
            )
            status = "parsed"
        else:

            def validate(v):
                if (
                    not isinstance(v, dict)
                    or not isinstance(v.get("candidates"), list)
                    or v.get("status") not in {"feasible", "infeasible_proven", "needs_information"}
                ):
                    raise ValueError("bad recommendation")
                return v

            val, trace = router.call(
                "direct_schedule",
                {
                    "text": row["text"],
                    "reference_date": REF.isoformat(),
                    "timezone": "Asia/Shanghai",
                    "snapshot": context,
                },
                validate,
                policy="local",
                tokens=220,
            )
            status = val["status"]
            candidates = val["candidates"]
            checks = [valid_candidate(row, context, c) for c in candidates]
            correct = (
                status == goal
                and (bool(candidates) if goal == "feasible" else not candidates)
                and all(checks)
            )
            record.update(output=val, trace=trace, valid_candidates=checks)
        record.update(status=status, correct=correct)
    except ModelError as exc:
        record.update(status=exc.code, correct=False, trace=exc.trace)
        if policy != "direct_schedule":
            record.update(intent_correct=False, field_counts=fields(row, {}))
    record["elapsed_ms"] = round((time.monotonic() - start) * 1000, 2)
    return record


def operation(row, i):
    if i % 3 == 0:
        return (
            "extract_intent",
            {"text": row["text"]},
            lambda v: validate_slots(v, row["text"], just_intent=True),
            lambda v: v["intent"] == row["intent"],
        )
    if i % 3 == 1:

        def check(v):
            if row["intent"] != "create":
                return v["intent"] == row["intent"]
            people = {key_for(x, PEOPLE) for x in v["people"] if key_for(x, PEOPLE)}
            gear = {key_for(x, EQUIPMENT) for x in v["required"]}
            return (
                v["intent"] == row["intent"]
                and people == set(row["people"])
                and gear == set(row["equipment"])
            )

        return "extract_slots", {"text": row["text"]}, lambda v: validate_slots(v, row["text"]), check
    rules = ["equipment", "capacity", "participant_conflict"]
    focus = rules[i // 3 % 3]
    offset = i // 9 % 3
    order = rules[offset:] + rules[:offset]
    payload = {
        "status": "infeasible_proven",
        "focus_rule": focus,
        "evidence": [
            {"index": j, "rule": rule, "room": room}
            for j, (rule, room) in enumerate(zip(order, ["R201", "R305", "Seminar"]))
        ],
    }
    return "explain", payload, lambda v: check_indices(v, 3), lambda v: v == [order.index(focus)]


def op_one(row, i, router, policy, deadline=None):
    start = time.monotonic()
    op, payload, validate, check = operation(row, i)
    try:
        v, tr = router.call(
            op,
            payload,
            validate,
            policy=policy,
            allow_cloud=policy != "local",
            timeout=deadline,
            tokens=160,
        )
        out = {"status": "accepted", "correct": check(v), "output": v}
    except ModelError as exc:
        tr = exc.trace
        out = {"status": exc.code, "correct": False}
    return dict(
        out, id=row["id"], operation=op, trace=tr, elapsed_ms=round((time.monotonic() - start) * 1000, 2)
    )


def stream(path, items, worker, clients):
    with ThreadPoolExecutor(max_workers=clients) as pool, path.open("w", encoding="utf-8") as f:
        for row in pool.map(worker, items):
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]


def bench(args):
    os.environ["MEETWISE_MODE"] = args.mode
    router = InferenceAgent.from_env(mock_backend)
    rules = InferenceAgent(mock_backend, mode="rules")
    target = args.out
    target.mkdir(parents=True, exist_ok=True)
    data = read(args.split)
    if args.limit:
        data = data[: args.limit]
    gpu = None
    try:
        gpu = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        pass
    code = hashlib.sha256()
    for directory in ("meetwise", "experiments", "ModuleB/module_b"):
        for file in sorted((ROOT / directory).glob("*.py")):
            code.update(str(file.relative_to(ROOT)).encode())
            code.update(file.read_bytes())
    meta = {
        "mode": args.mode,
        "model": "qwen3-14b-awq" if args.mode == "local" else None,
        "gpu": gpu,
        "code_sha256": code.hexdigest(),
        "python": platform.python_version(),
        "split": args.split,
        "n": len(data),
        "data_sha256": hashlib.sha256(
            (ROOT / "experiments" / (args.split + ".jsonl")).read_bytes()
        ).hexdigest(),
        "prompts_sha256": hashlib.sha256(json.dumps(PROMPTS, sort_keys=True).encode()).hexdigest(),
        "external_cloud": (
            "configured" if "cloud" in router.lanes and router.cloud_left > 0 else "not configured"
        ),
        "local_workers": router.lanes["local"].workers,
        "reference_date": REF.isoformat(),
    }
    write(target / "environment.json", meta)
    try:
        if args.kind == "quality":
            ctx = trusted_context()
            engines = {
                "rules": Coordinator(rules, scheduling_agent=FirstFeasibleAgent),
                "integrated": Coordinator(router),
            }
            scores = {}
            for system in args.systems.split(","):
                if system == "direct_schedule":
                    selected = [r for r in data if r["intent"] == "create"]
                else:
                    selected = data
                output = stream(
                    target / (system + ".jsonl"),
                    selected,
                    lambda r: quality_one(r, system, router, engines.get(system), ctx),
                    args.clients,
                )
                scores[system] = summarize(output)
                write(target / "quality.json", scores)
                print(system, json.dumps(scores[system]), flush=True)
            output = stream(
                target / "model_operations.jsonl",
                list(enumerate(data)),
                lambda t: op_one(t[1], t[0], router, "local"),
                args.clients,
            )
            scores["model_operations"] = summarize(output)
            write(target / "quality.json", scores)
            write(
                target / "operations_by_type.json",
                {
                    op: summarize([r for r in output if r["operation"] == op])
                    for op in sorted({r["operation"] for r in output})
                },
            )
        else:
            rows = []
            calibration = read("dev")
            for i in range(6):
                op_one(calibration[i], i, router, "local")
            initial_estimates = router.lanes["local"].estimates.copy()
            for policy in args.policies.split(","):
                if policy == "cloud" and meta["external_cloud"] != "configured":
                    continue
                for clients in (int(x) for x in args.levels.split(",")):
                    for rep in range(args.repeats):
                        local_lane = router.lanes["local"]
                        while local_lane.forecast("extract_slots")[0]:
                            time.sleep(0.05)
                        with local_lane.lock:
                            local_lane.estimates = initial_estimates.copy()
                        # Same operation sequence for every policy in a paired comparison.
                        n = max(clients, args.requests)
                        jobs = [(i, data[i % len(data)]) for i in range(n)]
                        with ThreadPoolExecutor(max_workers=clients) as pool:
                            begin = time.monotonic()
                            futures = []
                            for i, case in jobs:
                                if args.rate and i:
                                    time.sleep(max(0, begin + i / args.rate - time.monotonic()))
                                futures.append(
                                    pool.submit(op_one, case, i, router, policy, args.deadline)
                                )
                            output = [future.result() for future in futures]
                            elapsed = time.monotonic() - begin
                        name = f"{args.arrival}_{policy}_c{clients}_r{rep+1}"
                        (target / (name + ".jsonl")).write_text(
                            "".join(json.dumps(x) + "\n" for x in output)
                        )
                        ok = [r for r in output if r["status"] == "accepted"]
                        rows.append(
                            {
                                "policy": policy,
                                "clients": clients,
                                "repeat": rep + 1,
                                "arrival": args.arrival,
                                "n": n,
                                "accepted": len(ok),
                                "semantic_correct": sum(r["correct"] for r in output),
                                "elapsed_s": round(elapsed, 3),
                                "success_per_s": round(len(ok) / elapsed, 3),
                                "p95_all_ms": p95([r["elapsed_ms"] for r in output]),
                                "p95_success_ms": p95([r["elapsed_ms"] for r in ok]),
                                "deadline_s": args.deadline,
                                "offered_rate": args.rate,
                                "outcomes": {
                                    s: sum(r["status"] == s for r in output)
                                    for s in sorted({r["status"] for r in output})
                                },
                            }
                        )
                        write(target / "load.json", rows)
                        print(name, rows[-1]["accepted"], n, flush=True)
    finally:
        router.close()
        rules.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("kind", choices=["quality", "load"])
    p.add_argument("--mode", choices=["mock", "local"], default="mock")
    p.add_argument("--split", choices=["dev", "heldout"], default="heldout")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--systems", default="rules,integrated,direct_task,direct_schedule")
    p.add_argument("--policies", default="local_first,adaptive,cloud")
    p.add_argument("--levels", default="1,10,30,100")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--clients", type=int, default=6)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--requests", type=int, default=12)
    p.add_argument("--deadline", type=float, default=12)
    p.add_argument("--arrival", choices=["burst", "sustained"], default="burst")
    p.add_argument("--rate", type=float, default=0)
    bench(p.parse_args())
