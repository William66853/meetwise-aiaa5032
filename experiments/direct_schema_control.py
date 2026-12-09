"""Match the independent extraction baseline's prompt to its actual JSON validator."""

import argparse
import os
from collections import Counter
from pathlib import Path

from meetwise.inference import InferenceAgent, PROMPTS
from meetwise.language import mock_backend
from meetwise.scheduling import trusted_context
from .bench import quality_one, stream, summarize, write
from .dataset import read


def run(out):
    os.environ["MEETWISE_MODE"] = "local"
    base = PROMPTS["direct_task"]
    explicit = base + (
        ' The "intent" value must be exactly one of "create", "modify", "cancel", or "query".'
        ' Use create to schedule a new meeting, modify to change one, cancel to remove one,'
        ' and query to look one up.'
    )
    PROMPTS["direct_task"] = explicit
    router = InferenceAgent.from_env(mock_backend)
    out.mkdir(parents=True, exist_ok=True)
    try:
        context = trusted_context()
        data = read("heldout")
        rows = stream(
            out / "direct_task_enum.jsonl",
            data,
            lambda row: quality_one(row, "direct_task", router, None, context),
            6,
        )
        write(
            out / "summary.json",
            {
                "design": "Supplementary paired control, added after the original direct extraction prompt failed validation. Same 90 held-out inputs, model and scoring. Only the prompt states the four intent values already required by the validator.",
                "original_prompt": base,
                "control_prompt": explicit,
                "statuses": dict(Counter(r["status"] for r in rows)),
                "score": summarize(rows),
            },
        )
    finally:
        router.close()
        PROMPTS["direct_task"] = base


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    run(parser.parse_args().out)
