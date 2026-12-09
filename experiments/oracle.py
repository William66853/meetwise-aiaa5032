"""An independent finite-grid checker for the held-out request labels."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Shanghai")


def stamp(t):
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def instant(row, key):
    return datetime.fromisoformat(row["date"] + "T" + row[key]).replace(tzinfo=ZONE)


def valid_candidate(case, snapshot, candidate):
    try:
        if case["intent"] != "create" or case["family"] in {"unknown_person", "recurrence"}:
            return False
        start, end = stamp(candidate["start"]), stamp(candidate["end"])
        room = next(r for r in snapshot["rooms"] if r["id"] == candidate["room"])
        if not start.tzinfo or not end.tzinfo or not case["start"] or not case["duration"]:
            return False
        if not instant(case, "start") <= start < end <= instant(case, "end"):
            return False
        if end - start != timedelta(minutes=case["duration"]):
            return False
        if (start - instant(case, "start")).total_seconds() % 1800:
            return False
        if room["capacity"] < case["attendees"] or not set(case["equipment"]) <= set(room["equipment"]):
            return False
        if not any(
            stamp(w["start"]) <= start and end <= stamp(w["end"]) for w in snapshot["working_windows"]
        ):
            return False
        for event in snapshot["events"]:
            if start < stamp(event["end"]) and stamp(event["start"]) < end:
                if event["room"] == room["id"] or set(event["participants"]).intersection(
                    case["people"]
                ):
                    return False
        return True
    except (KeyError, TypeError, ValueError, StopIteration):
        return False


def expected(case, context):
    if case["intent"] in {"query", "cancel"}:
        return "interpreted_only"
    if case["family"] in {"unknown_person", "missing_window", "missing_duration", "recurrence"}:
        return "needs_information"
    start = instant(case, "start")
    while start + timedelta(minutes=case["duration"]) <= instant(case, "end"):
        end = start + timedelta(minutes=case["duration"])
        if any(
            valid_candidate(
                case, context, {"start": start.isoformat(), "end": end.isoformat(), "room": r["id"]}
            )
            for r in context["rooms"]
        ):
            return "feasible"
        start += timedelta(minutes=30)
    return "infeasible_proven"
