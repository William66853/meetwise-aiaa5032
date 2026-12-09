"""Paired clarification ablation on the same requests and scripted user replies."""

import argparse
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from meetwise.conversation import Coordinator
from meetwise.inference import InferenceAgent
from meetwise.language import mock_backend
from meetwise.scheduling import trusted_context
from .bench import write
from .dataset import read
from .oracle import expected, valid_candidate


def run(out, mode):
    os.environ["MEETWISE_MODE"] = mode
    router = InferenceAgent.from_env(mock_backend)
    app = Coordinator(router)
    cases = [c for c in read("heldout") if c["family"] in {"missing_duration", "missing_window"}]

    def one(c):
        truth = dict(c, family="complete")
        if c["family"] == "missing_duration":
            reply = "Thirty minutes (30 minutes), please."
            truth["duration"] = 30
        else:
            reply = "From 14:00 to 15:00."
            truth.update(start="14:00", end="15:00")
        first = app.message({"text": c["text"], "explain": False})
        result = (
            first
            if first["status"] != "needs_information"
            else app.message({"session_id": first["session_id"], "text": reply, "explain": False})
        )
        target = expected(truth, trusted_context())

        def correct(response):
            checked = response.get("scheduling", {}).get("candidates", [])
            return (
                response["status"] == target
                and (target != "feasible" or bool(checked))
                and all(valid_candidate(truth, trusted_context(), x) for x in checked)
            )

        return {
            "id": c["id"],
            "expected_after_reply": target,
            "reply": reply,
            "initial": first,
            "after": result,
            "one_pass_correct": correct(first),
            "with_clarification_correct": correct(result),
            "turns": 1 + int(first["status"] == "needs_information"),
        }

    try:
        with ThreadPoolExecutor(max_workers=6) as p:
            rows = list(p.map(one, cases))
        out.mkdir(parents=True, exist_ok=True)
        (out / "dialogues.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows))
        write(
            out / "summary.json",
            {
                "mode": mode,
                "n": len(rows),
                "one_pass_correct": sum(x["one_pass_correct"] for x in rows),
                "with_clarification_correct": sum(x["with_clarification_correct"] for x in rows),
                "mean_turns": sum(x["turns"] for x in rows) / len(rows),
            },
        )
    finally:
        router.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--mode", choices=["local", "mock"], default="mock")
    a = p.parse_args()
    run(a.out, a.mode)
