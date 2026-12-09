"""Measure B's verified single-equipment offers on independently checked synthetic cases."""

import argparse
import json
from pathlib import Path
from meetwise.scheduling import SchedulingAgent, trusted_context
from .bench import write
from .dataset import read
from .oracle import expected, instant, valid_candidate


def run(output):
    ctx = trusted_context()
    rows = []
    for case in read("heldout"):
        if expected(case, ctx) != "infeasible_proven":
            continue
        task = {
            "request_id": case["id"],
            "start": instant(case, "start").isoformat(),
            "end": instant(case, "end").isoformat(),
            "duration_minutes": case["duration"],
            "attendees": case["attendees"],
            "participants": case["people"],
            "equipment": case["equipment"],
        }
        agent = SchedulingAgent()
        original = agent.submit(task, ctx)
        row = {
            "id": case["id"],
            "original": original["scheduling"]["status"],
            "offered": bool(original["offers"]),
        }
        if original["offers"]:
            offer = original["offers"][0]
            adjusted = dict(
                case,
                equipment=[
                    e for e in case["equipment"] if e != offer["change"]["remove_required_equipment"]
                ],
            )
            result = agent.decide(offer["offer_id"], True, ctx)
            candidates = result["scheduling"]["candidates"]
            row["verified_recovery"] = bool(candidates) and all(
                valid_candidate(adjusted, ctx, c) for c in candidates
            )
            row["new_request"] = result["revised_request_id"] != result["previous_request_id"]
            other = SchedulingAgent()
            separate = other.submit(task, ctx)
            declined = other.decide(separate["offers"][0]["offer_id"], False, ctx)
            row["decline_respected"] = (
                declined.get("flow_status") == "declined" and "scheduling" not in declined
            )
        rows.append(row)
    output.mkdir(parents=True, exist_ok=True)
    (output / "cases.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    write(
        output / "summary.json",
        {
            "backend": "deterministic CPU with structured gold inputs",
            "infeasible_cases": len(rows),
            "offers": sum(r["offered"] for r in rows),
            "verified_after_consent": sum(r.get("verified_recovery", False) for r in rows),
            "declines_respected": sum(r.get("decline_respected", False) for r in rows),
            "fresh_request_ids": sum(r.get("new_request", False) for r in rows),
        },
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    run(a.out)
