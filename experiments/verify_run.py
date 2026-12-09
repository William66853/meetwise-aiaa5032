"""Verify evaluation completeness and recompute the headline numbers from raw rows."""

import argparse
import hashlib
import json
import tarfile
from collections import Counter
from pathlib import Path

from .bench import p95, summarize
from .dataset import HERE, read
from .oracle import expected, valid_candidate
from meetwise.scheduling import trusted_context


def rows(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]


def verify(root):
    transfer = root.parent / "transfer-verified.json"
    sealed = root.parent / "gpu-raw.tar.gz"
    if root.name == "gpu" and transfer.is_file() and sealed.is_file():
        receipt = json.loads(transfer.read_text())
        assert hashlib.sha256(sealed.read_bytes()).hexdigest() == receipt["sha256"]
        with tarfile.open(sealed) as archive:
            originals = [m for m in archive.getmembers() if m.isfile()]
            assert len(originals) == receipt["file_count"]
            for m in originals:
                assert Path(m.name).parts[:2] == ("evidence", "gpu") and ".." not in Path(m.name).parts
                file = root.joinpath(*Path(m.name).parts[2:])
                assert file.read_bytes() == archive.extractfile(m).read()
    cases = read("heldout")
    by_id = {r["id"]: r for r in cases}
    ids = set(by_id)
    context = trusted_context()
    assert (root / "job.exit").read_text().strip() == "0"
    env = json.loads((root / "quality/environment.json").read_text())
    assert env["mode"] == "local" and env["gpu"]
    assert env["data_sha256"] == hashlib.sha256((HERE / "heldout.jsonl").read_bytes()).hexdigest()
    sequence = rows(root / "demo.jsonl")
    assert [r["status"] for r in sequence] == ["needs_information", "infeasible_proven", "feasible"]
    assert any(t.get("backend") == "local" for r in sequence for t in r["trace"])
    assert {c["room"] for c in sequence[-1]["scheduling"]["candidates"]} == {"R201", "Seminar"}
    http = json.loads((root / "live_http.json").read_text())
    assert http["status"] == "feasible" and http["scheduling"]["candidates"]
    assert any(t.get("backend") == "local" for t in http["trace"])
    manifest = json.loads((root / "model-manifest.json").read_text())
    shards = [f for f in manifest if f["file"].endswith(".safetensors")]
    assert len(shards) == 2 and all(len(f["sha256"]) == 64 and f["bytes"] > 0 for f in shards)
    scores = json.loads((root / "quality/quality.json").read_text())
    for policy, saved in scores.items():
        raw = rows(root / "quality" / (policy + ".jsonl"))
        expected_ids = (
            {r["id"] for r in cases if r["intent"] == "create"} if policy == "direct_schedule" else ids
        )
        assert {r["id"] for r in raw} == expected_ids and len(raw) == len(expected_ids)
        assert summarize(raw) == saved
        if policy in {"integrated", "rules", "direct_schedule"}:
            for r in raw:
                case = by_id[r["id"]]
                assert r["expected"] == expected(case, context)
                output = r.get("output", {})
                if policy != "direct_schedule":
                    output = output.get("scheduling", {})
                checks = [valid_candidate(case, context, c) for c in output.get("candidates", [])]
                assert checks == r.get("valid_candidates", [])
                expected_correct = r["status"] == r["expected"] and all(checks)
                if r["expected"] == "feasible":
                    expected_correct = expected_correct and bool(checks)
                if policy == "direct_schedule" and r["expected"] != "feasible":
                    expected_correct = expected_correct and not checks
                assert r["correct"] == expected_correct
        if policy == "model_operations":
            assert Counter(r["operation"] for r in raw) == dict.fromkeys(
                ("extract_intent", "extract_slots", "explain"), 30
            )
    counts = {}
    for name, levels in (
        ("burst", [1, 10, 30, 100]),
        ("sustained", [10]),
        ("tight_deadline", [30, 100]),
    ):
        overview = json.loads((root / name / "load.json").read_text())
        policies = {"local_first", "adaptive"}
        if env["external_cloud"] == "configured":
            policies.add("cloud")
        assert {(r["clients"], r["policy"], r["repeat"]) for r in overview} == {
            (c, p, rep) for c in levels for p in policies for rep in (1, 2, 3)
        }
        counts[name] = 0
        for r in overview:
            tag = f"{r['arrival']}_{r['policy']}_c{r['clients']}_r{r['repeat']}"
            raw = rows(root / name / (tag + ".jsonl"))
            accepted = [v for v in raw if v["status"] == "accepted"]
            assert len(raw) == r["n"] and len(accepted) == r["accepted"]
            assert dict(Counter(v["status"] for v in raw)) == r["outcomes"]
            assert sum(v["correct"] for v in raw) == r["semantic_correct"]
            assert p95([v["elapsed_ms"] for v in accepted]) == r["p95_success_ms"]
            counts[name] += len(raw)
    dialogues = rows(root / "clarification/dialogues.jsonl")
    d = json.loads((root / "clarification/summary.json").read_text())
    assert (
        len(dialogues) == d["n"]
        and sum(x["with_clarification_correct"] for x in dialogues) == d["with_clarification_correct"]
    )
    control = root / "direct-control"
    control_n = 0
    if control.is_dir():
        assert (control / "run.exit").read_text().strip() == "0"
        control_raw = rows(control / "direct_task_enum.jsonl")
        control_summary = json.loads((control / "summary.json").read_text())
        assert {r["id"] for r in control_raw} == ids and len(control_raw) == len(ids)
        assert all(r["policy"] == "direct_task" for r in control_raw)
        assert summarize(control_raw) == control_summary["score"]
        control_n = len(control_raw)
    snapshot = root / "source-snapshots.json"
    if snapshot.is_file():
        recorded = json.loads(snapshot.read_text())
        with tarfile.open(root / "measured-source.tar.gz") as archive:
            sources = {m.name: archive.extractfile(m).read() for m in archive.getmembers() if m.isfile()}
        assert {name: hashlib.sha256(data).hexdigest() for name, data in sources.items()} == recorded["included"]
        phase_hashes = set()
        for include_control in (False, True):
            h = hashlib.sha256()
            for directory in ("meetwise", "experiments", "ModuleB/module_b"):
                for name in sorted(k for k in sources if str(Path(k).parent) == directory):
                    if not include_control and name == "experiments/direct_schema_control.py":
                        continue
                    h.update(name.encode())
                    h.update(sources[name])
            phase_hashes.add(h.hexdigest())
        assert env["code_sha256"] in phase_hashes
        for phase in ("burst", "sustained", "tight_deadline"):
            assert json.loads((root / phase / "environment.json").read_text())["code_sha256"] in phase_hashes
    return {
        "verified_requests": len(ids),
        "verified_load_calls": counts,
        "verified_paired_dialogues": len(dialogues),
        "verified_supplementary_extractions": control_n,
        "verified_shards": len(shards),
        "gpu": env["gpu"],
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    a = p.parse_args()
    print(json.dumps(verify(a.root), indent=2))
