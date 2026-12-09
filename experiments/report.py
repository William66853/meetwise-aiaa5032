"""Regenerate the project-level evidence report from real per-request records."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from .bench import summarize
from .dataset import read


def lines(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8").splitlines() if s]


def report(root, plot):
    env = json.loads((root / "quality/environment.json").read_text())
    if env["mode"] != "local" or not env["gpu"]:
        raise ValueError("A measured local GPU run is required")
    cases = {r["id"]: r for r in read("heldout")}
    quality = {
        m: lines(root / "quality" / (m + ".jsonl"))
        for m in ("rules", "direct_task", "direct_schedule", "integrated")
    }
    comparison = {r["id"] for r in quality["direct_schedule"]}
    text = [
        "# Meetwise on Qwen3-14B-AWQ",
        "",
        f"Experiments ran on **{env['gpu']}**. "
        "The server used one GPU and a synthetic read-only campus timetable. Model inference, time in the queue, repairs "
        "and errors are included in client timing. The ranked scheduler checks room and participant availability on the CPU.",
        "",
        "## How the three agents work",
        "",
        "- **A interprets and clarifies.** It links semantic fields to quoted text and resolves times against a fixed date and time zone. It asks for missing information and passes a versioned task to B once it can be checked.",
        "- **B searches and negotiates.** It checks the trusted schedule, ranks feasible candidates and can propose a verified change to an equipment requirement. A user decision triggers a fresh check. Qwen can select evidence for the explanation, while the scheduler determines feasibility.",
        "- **C routes inference.** A and B share one Qwen3-14B-AWQ deployment. C observes the queue and recent service times, chooses whether to admit a call, enforces its deadline and limits repair attempts. The routing decisions themselves run in Python.",
        "",
        "## End-to-end outcomes on all 90 requests",
        "",
        "| System | Correct outcome and valid candidates | Correct on requests ready for scheduling¹ |",
        "|---|---:|---:|",
    ]
    for m, label in (("rules", "Rules + first feasible"), ("integrated", "Three-agent system")):
        s = summarize(quality[m])
        text.append(
            f"| {label} | {s['correct']} / {s['n']} | {s['executable_correct']} / {s['executable_n']} |"
        )
    text += [
        "",
        "¹ The denominator is the set with enough information for a feasible or proven-infeasible verdict. "
        "The other requests require clarification or only ask to query or cancel. "
        "The rules baseline performed best on this fixture. The interactive case below shows where checked alternatives and an explicit user decision add value.",
        "",
        "## Scheduling the same creation requests",
        "",
        "| System | Correct status and valid candidates | Hard-rule violations / candidates |",
        "|---|---:|---:|",
    ]
    names = {
        "rules": "Rules + first feasible",
        "integrated": "Three-agent system",
        "direct_schedule": "Direct Qwen recommendation",
        "direct_task": "Direct Qwen extraction",
    }
    for m in ("rules", "direct_schedule", "integrated"):
        rows = [r for r in quality[m] if r["id"] in comparison]
        s = summarize(rows)
        text.append(
            f"| {names[m]} | {s['correct']} / {s['n']} | {s['hard_violations']} / {s['returned_candidates']} |"
        )
    text += [
        "",
        "The independent checker verifies time range, duration, grid, capacity, equipment, "
        "working hours and conflicts. The direct baseline receives the same synthetic context. "
        "Query and cancel requests are scored separately as interpreted intents.",
        "",
        "## Language understanding",
        "",
        "| System | Correct intent | Field micro-F1 |",
        "|---|---:|---:|",
    ]
    for m in ("rules", "direct_task", "integrated"):
        s = summarize(quality[m])
        label = names[m] + (" (original prompt)" if m == "direct_task" else "")
        text.append(f"| {label} | {s['intent_accuracy']:.1%} | {s['field_micro_f1']:.3f} |")
    control = root / "direct-control" / "summary.json"
    if control.is_file():
        control_rows = lines(control.parent / "direct_task_enum.jsonl")
        s = summarize(control_rows)
        text.append(
            f"| Direct Qwen extraction (explicit intent values) | {s['intent_accuracy']:.1%} | {s['field_micro_f1']:.3f} |"
        )
        original_rejects = sum(r["status"] == "invalid_output" for r in quality["direct_task"])
        parsed = sum(r["status"] == "parsed" for r in control_rows)
        text += [
            "",
            f"The original direct-extraction prompt omitted the four intent labels required by its validator. "
            f"{original_rejects} of 90 were rejected. A supplementary control named those labels and preserved "
            f"the same requests, model, validation, token limit, six clients and scoring. {parsed} of 90 outputs "
            f"then passed validation. Intent and field scores include invalid responses. Both prompts and all paired outputs "
            f"are available in the direct-control directory. This comparison was added after observing the validation failures.",
        ]
    text += [
        "",
        "Fields include date, window, duration, named people, headcount and required equipment. "
        "The 90 held-out requests include 60 template cases and 30 separately worded AI-authored cases. "
        "All 90 are synthetic. The development split has 60 separate requests.",
        "",
        "| Integrated system by source | Correct / requests |",
        "|---|---:|",
    ]
    for label in ("synthetic_template", "assistant_authored_synthetic"):
        sel = [r for r in quality["integrated"] if cases[r["id"]]["origin"] == label]
        text.append(f"| {label.replace('_',' ')} | {sum(r['correct'] for r in sel)} / {len(sel)} |")
    dlg = json.loads((root / "clarification/summary.json").read_text())
    text += [
        "",
        f"On {dlg['n']} paired requests with a missing time or duration, one pass yielded "
        f"{dlg['one_pass_correct']} correct scheduling outcomes. After a scripted user reply, "
        f"{dlg['with_clarification_correct']} were correct. Mean turns: {dlg['mean_turns']:.2f}.",
        "",
        "## Checked conflict recovery",
        "",
    ]
    demo = lines(root / "demo.jsonl")
    recovery = root.parent / "b-recovery" / "summary.json"
    if recovery.is_file():
        b = json.loads(recovery.read_text())
        text.append(
            f"With structured gold inputs, B proved {b['infeasible_cases']} cases infeasible. "
            f"It offered {b['offers']} single-equipment adjustments; {b['verified_after_consent']} "
            f"were independently verified after acceptance and all {b['declines_respected']} tested declines were respected."
        )
    text.append("GPU demo sequence: " + " → ".join(r["status"] for r in demo) + ".")
    if demo and demo[-1].get("scheduling", {}).get("candidates"):
        text.append(
            "After explicit consent, B checked again and returned "
            + ", ".join(c["room"] for c in demo[-1]["scheduling"]["candidates"])
            + "."
        )
    text += [
        "",
        "## Inference routing",
        "",
        "| Held-out operation | Semantically correct / calls |",
        "|---|---:|",
    ]
    ops = lines(root / "quality/model_operations.jsonl")
    for op in sorted({r["operation"] for r in ops}):
        sel = [r for r in ops if r["operation"] == op]
        text.append(f"| {op} | {sum(r['correct'] for r in sel)} / {len(sel)} |")
    groups = defaultdict(list)
    outcomes = Counter()
    for arrival in ("burst", "sustained", "tight_deadline"):
        for r in json.loads((root / arrival / "load.json").read_text()):
            groups[(arrival, r["clients"], r["policy"])].append(r)
            outcomes.update(r["outcomes"])
    text += [
        "",
        "| Arrival | Clients | Policy | Repeats | Accepted / offered | Semantically correct | Median successful req/s | Median successful P95 (s) |",
        "|---|---:|---|---:|---:|---:|---:|---:|",
    ]
    for (arrival, c, p), rows in sorted(groups.items()):
        tails = [r["p95_success_ms"] / 1000 for r in rows if r["p95_success_ms"] is not None]
        p95 = f"{median(tails):.2f}" if tails else "—"
        text.append(
            f"| {arrival} | {c} | {p} | {len(rows)} | {sum(r['accepted'] for r in rows)} / {sum(r['n'] for r in rows)} | "
            f"{sum(r['semantic_correct'] for r in rows)} | {median(r['success_per_s'] for r in rows):.2f} | {p95} |"
        )
    if all((a, 100, p) in groups for a in ("burst", "tight_deadline") for p in ("local_first", "adaptive")):
        text.append("")
        for arrival, label in (("burst", "12-second"), ("tight_deadline", "2.5-second")):
            fixed = groups[(arrival, 100, "local_first")]
            adaptive = groups[(arrival, 100, "adaptive")]
            text.append(
                f"At 100 clients with a {label} deadline, fixed local admission completed "
                f"{sum(r['accepted'] for r in fixed)} of {sum(r['n'] for r in fixed)} calls and "
                f"adaptive admission completed {sum(r['accepted'] for r in adaptive)} of {sum(r['n'] for r in adaptive)}."
            )
    text += [
        "",
        "A burst is submitted to a pool capped at the stated number of clients. Sustained arrivals are paced at "
        "3 per second. The regular deadline is 12 seconds and the predeclared tight-deadline burst uses 2.5 seconds. Each reachable setting is repeated three times. Both policies use the same local "
        "worker limit. Adaptive admission can return an early rejection when the predicted local completion "
        "would miss the deadline. An accepted inference returns a structurally valid response within the time budget. "
        "The semantic column also checks its contents against the reference answer. Each client requests one model operation.",
        "",
        "All load outcomes: " + ", ".join(f"{k} = {v}" for k, v in sorted(outcomes.items())) + ".",
        "",
        "External cloud endpoint: **"
        + env["external_cloud"]
        + "**. Cloud cost and local–cloud speedups require a measured cloud run.",
        "",
        "## Failures and scope",
        "",
    ]
    failures = [r for r in quality["integrated"] if not r["correct"]]
    if failures:
        for r in failures:
            text.append(
                f"- {r['id']} ({r['family']}): expected {r['expected']}, observed {r['status']}."
            )
    else:
        text.append(
            "All held-out statuses and returned candidates passed the defined end-to-end checks in this run."
        )
    text += [
        "",
        "The final scope is English creation requests on a fixed snapshot. The evaluation does not cover simultaneous bookings, student-written requests, external calendars or a production identity provider.",
        "",
        "Raw rows are in the quality, clarification, burst, sustained and tight_deadline folders. Each load row identifies its backend, decision, attempts and elapsed time. "
        "The environment file records prompt, dataset and source hashes. The model manifest lists the verified SHA-256 of each downloaded file.",
    ]
    if plot:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        fig, axes = plt.subplots(1, 2, figsize=(9, 3.8), layout="constrained")
        for policy, color in (("local_first", "#345d82"), ("adaptive", "#ba5a38")):
            pts = sorted(
                (c, rs) for (arrival, c, p), rs in groups.items() if arrival == "burst" and p == policy
            )
            for ax, metric, scale in ((axes[0], "success_per_s", 1), (axes[1], "p95_success_ms", 1000)):
                xs = []
                mids = []
                lo = []
                hi = []
                for c, rs in pts:
                    vals = [r[metric] / scale for r in rs if r[metric] is not None]
                    if not vals:
                        continue
                    m = median(vals)
                    xs.append(str(c))
                    mids.append(m)
                    lo.append(m - min(vals))
                    hi.append(max(vals) - m)
                ax.errorbar(xs, mids, yerr=[lo, hi], label=policy, color=color, marker="o", capsize=3)
                ax.set_xlabel("Concurrent clients")
                ax.grid(axis="y", alpha=0.22)
        axes[0].set_ylabel("Successful requests / s")
        axes[1].set_ylabel("Successful request P95 (s)")
        axes[0].legend(frameon=False)
        fig.suptitle("Qwen3-14B-AWQ · burst load, median and range across repeats")
        fig.savefig(root / "burst-performance.png", dpi=165)
        plt.close(fig)
        text += ["", "![Burst load performance](burst-performance.png)"]
    (root / "RESULTS.md").write_text("\n".join(text) + "\n", encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("--plot", action="store_true")
    a = p.parse_args()
    report(a.root, a.plot)
