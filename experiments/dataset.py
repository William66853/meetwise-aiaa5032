"""Deterministic synthetic requests. Split template families before any model runs."""

import json
import random
from itertools import product
from pathlib import Path
from .challenge import challenge_rows

HERE = Path(__file__).parent
NAMES = [("Prof. Li", "prof-li"), ("Chen", "chen"), ("Wu", "wu"), ("Jiang", "jiang")]
GEAR = ["video", "projector", "whiteboard"]
TIMES = [("09:00", "10:00"), ("10:00", "11:00"), ("14:00", "15:00"), ("15:00", "16:00")]
FAMILIES = [
    "complete",
    "equipment_conflict",
    "missing_duration",
    "missing_window",
    "soft_equipment",
    "unknown_person",
    "recurrence",
    "query",
    "cancel",
    "complete",
]


def generate(split, count):
    rng = random.Random(5032 if split == "dev" else 7291)
    variations = list(product(range(4), range(4), GEAR, [30, 60], [4, 8, 16]))
    rng.shuffle(variations)
    rows = []
    seen = set()
    for person, time_id, gear, duration, headcount in variations:
        i = len(rows)
        if i == count:
            break
        family = FAMILIES[i % len(FAMILIES)]
        name, uid = NAMES[person]
        start, end = TIMES[time_id]
        if family == "equipment_conflict":
            gear, start, end = "video", "14:00", "15:00"
        if family == "unknown_person":
            name, uid = "Dr. Vega", None
        if split == "dev":
            text = f"Schedule a meeting for {headcount} people with {name} on December 1, 2026."
            window = f" From {start} to {end}."
            length = f" Duration: {duration} minutes."
            equip = f" We require a {gear}."
        else:
            text = f"Could you arrange a meeting with {name} for {headcount} attendees tomorrow?"
            window = f" The window is between {start} and {end}."
            length = f" It should last {duration} minutes."
            equip = f" A {gear} is required."
        if family != "missing_window":
            text += window
        if family != "missing_duration":
            text += length
        if family == "soft_equipment":
            text += f" Ideally a {gear} would be available."
        else:
            text += equip
        if family == "recurrence":
            text += " Repeat every week."
        intent = "create"
        if family in ("query", "cancel"):
            intent = family
            cue = (
                ("List" if split == "dev" else "Show")
                if family == "query"
                else ("Cancel" if split == "dev" else "Please cancel")
            )
            text = f"{cue} my meeting with {name} on December 1 at {start} for {headcount} people, reference {split}-{i}."
        if text in seen:
            continue
        seen.add(text)
        rows.append(
            {
                "id": f"{split}-{i:03}",
                "family": family,
                "text": text,
                "intent": intent,
                "origin": "synthetic_template",
                "people": [uid] if uid else [],
                "name": name,
                "attendees": headcount,
                "date": "2026-12-01",
                "start": None if family == "missing_window" else start,
                "end": None if family == "missing_window" else end,
                "duration": None if family == "missing_duration" else duration,
                "equipment": [] if family == "soft_equipment" else [gear],
                "preferred": [gear] if family == "soft_equipment" else [],
            }
        )
    return rows


def read(split):
    return [json.loads(line) for line in (HERE / (split + ".jsonl")).read_text().splitlines()]


if __name__ == "__main__":
    for split, n in (("dev", 60), ("heldout", 90)):
        rows = generate(split, 60)
        if split == "heldout":
            rows += challenge_rows()
        assert len({x["text"] for x in rows}) == n
        (HERE / (split + ".jsonl")).write_text(
            "".join(json.dumps(x, sort_keys=True) + "\n" for x in rows)
        )
