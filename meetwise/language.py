"""Ground semantic model output in the current turn and normalize explicit times."""

import calendar
import re
from datetime import date, datetime, timedelta

REF = date(2026, 11, 30)
PEOPLE = {
    "prof-li": r"\b(?:prof(?:essor)?\.?\s+li|dr\.?\s+li|prof-li)\b",
    "chen": r"\b(?:ziyi\s+)?chen\b",
    "wu": r"\b(?:jingwen\s+)?wu\b",
    "jiang": r"\b(?:runqing\s+)?jiang\b",
}
EQUIPMENT = {
    "video": r"\b(?:video(?:conferenc(?:e|ing))?|webcam|teleconference)\b",
    "projector": r"\b(?:projector|projection)\b",
    "whiteboard": r"\b(?:whiteboard|white board)\b",
}
NUMS = dict(
    zip("zero one two three four five six seven eight nine ten eleven twelve".split(), range(13))
)
NUMBER = r"(?:\d+|" + "|".join(NUMS) + ")"
MONTHS = {
    name.lower(): i for i in range(1, 13) for name in (calendar.month_name[i], calendar.month_abbr[i])
}
DAYS = [d.lower() for d in calendar.day_name]
CLOCK = r"(?:[0-2]?\d(?::[0-5]\d)?\s*(?:[ap](?:\.?m\.?)?)?)"
RANGE = re.compile(
    r"\b(?:from\s+|between\s+)?("
    + CLOCK
    + r")\s*(?:to|until|through|and|[-–—])\s*("
    + CLOCK
    + r")(?![\w:])",
    re.I,
)
DURATION = re.compile(r"\b(" + NUMBER + r")[-\s]*(hours?|hrs?|minutes?|mins?)\b", re.I)
UNSUPPORTED = r"\b(?:every\s+(?:week|day|month|tuesday)|weekly|recurring|wheelchair(?:[- ]accessible)?|accessible|hybrid lab|recording studio|microphones?)\b"
ALIASES = {**PEOPLE, **EQUIPMENT}


def number(word):
    return int(word) if word.isdigit() else NUMS[word.lower()]


def hits(text, pattern):
    return [m.group() for m in re.finditer(pattern, text, re.I)]


def intent_rule(text, follow=False):
    for intent, pattern in (
        ("cancel", r"\b(?:cancel|delete)\b"),
        ("query", r"\b(?:show|list|what meetings|which meetings|check my)\b"),
        ("modify", r"\b(?:change|move|correct|instead|reschedule)\b"),
    ):
        match = re.search(pattern, text, re.I)
        if match:
            return intent, match.group()
    match = re.search(r"\b(?:schedule|arrange|set up|book|meeting|meet|need)\b", text, re.I)
    return ("modify" if follow and not match else "create"), (
        match.group() if match else text.strip().split()[0]
    )


def soft_cue(text, at):
    clause = re.split(r"[.;!?]|\b(?:but|must|required|need)\b", text[:at], flags=re.I)[-1]
    return bool(re.search(r"\b(?:prefer\w*|ideally|optional|if possible|nice to have)\b", clause, re.I))


def rule_slots(text, follow=False):
    intent, cue = intent_rule(text, follow)
    required, preferred = [], []
    for pat in EQUIPMENT.values():
        for m in re.finditer(pat, text, re.I):
            (preferred if soft_cue(text, m.start()) else required).append(m.group())
    people = [hit for pat in PEOPLE.values() for hit in hits(text, pat)]
    return {
        "intent": intent,
        "cue": cue,
        "people": people,
        "required": required,
        "preferred": preferred,
        "unsupported": hits(text, UNSUPPORTED),
    }


def original_quote(text, proposed, field):
    """Return actual source characters, allowing unambiguous case/spacing normalization."""
    if isinstance(proposed, str) and proposed.strip():
        proposed = proposed.strip()
        if proposed in text:
            return proposed
        pattern = r"\s+".join(re.escape(w) for w in proposed.split())
        matches = list(re.finditer(r"(?<!\w)" + pattern + r"(?!\w)", text, re.I))
        if len(matches) == 1:
            return matches[0].group()
    raise ValueError("ungrounded " + field)


def validate_slots(value, text, *, just_intent=False):
    if not isinstance(value, dict) or value.get("intent") not in {"create", "modify", "cancel", "query"}:
        raise ValueError("intent")
    cue = original_quote(text, value.get("cue"), "intent evidence")
    if just_intent:
        return {"intent": value["intent"], "cue": cue}
    checked = {"intent": value["intent"], "cue": cue}
    for key in ("people", "required", "preferred", "unsupported"):
        items = value.get(key)
        if not isinstance(items, list) or len(items) > 24:
            raise ValueError("ungrounded " + key)
        checked[key] = list(dict.fromkeys(original_quote(text, item, key) for item in items))
    return checked


def evidence(text, quote, turn):
    at = text.index(quote)
    return {"quote": quote, "start": at, "end": at + len(quote), "turn": turn}


def key_for(quote, directory):
    return next((key for key, pattern in directory.items() if re.search(pattern, quote, re.I)), None)


def parse_clock(value, suffix=""):
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*([ap](?:\.?m\.?)?)?", value.strip(), re.I)
    if not m:
        raise ValueError("clock")
    hour, minute = int(m[1]), int(m[2] or 0)
    mer = (m[3] or suffix).lower()[:1]
    if mer:
        if not 1 <= hour <= 12:
            raise ValueError("12 hour clock")
        hour = hour % 12 + (12 if mer == "p" else 0)
    if not (0 <= hour < 24 and minute < 60):
        raise ValueError("clock")
    return f"{hour:02d}:{minute:02d}"


def temporal(text, turn, reference=REF):
    fields, proof, issues = {}, {}, []

    def record(key, value, quote):
        fields[key] = value
        proof[key] = evidence(text, quote, turn)

    pattern = (
        r"\b(?:\d{4}-\d\d-\d\d|(?:"
        + "|".join(sorted(MONTHS, key=len, reverse=True))
        + r")\.?\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+20\d\d)?|today|tomorrow|(?:(?:this|next)\s+)?(?:"
        + "|".join(DAYS)
        + r"))\b"
    )
    dm = re.search(pattern, text, re.I)
    if dm:
        token = dm.group().lower()
        try:
            if re.match(r"\d{4}", token):
                day = date.fromisoformat(token)
            elif token in {"today", "tomorrow"}:
                day = reference + timedelta(days=int(token == "tomorrow"))
            elif token.split()[-1] in DAYS:
                target = DAYS.index(token.split()[-1])
                offset = (target - reference.weekday()) % 7
                if token.startswith("next "):
                    offset = 7 - reference.weekday() + target
                day = reference + timedelta(days=offset)
            else:
                m = re.match(r"([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d\d))?", token)
                day = date(int(m[3] or reference.year), MONTHS[m[1]], int(m[2]))
            record("date", day.isoformat(), dm.group())
        except (ValueError, KeyError):
            issues.append("invalid date")
    # Blank the date so its hyphenated digits cannot become a clock range.
    timed = text if not dm else text[: dm.start()] + " " * len(dm.group()) + text[dm.end() :]
    clock_match = RANGE.search(timed)
    try:
        if clock_match:
            left, right = clock_match[1].strip(), clock_match[2].strip()
            suffix = re.search(r"[ap](?:\.?m\.?)?$", right, re.I)
            start = parse_clock(left, suffix.group() if suffix else "")
            prev = re.search(r"[ap](?:\.?m\.?)?$", left, re.I)
            end = parse_clock(right, prev.group() if prev else "")
            if start >= end and suffix and not prev and suffix.group().lower().startswith("p"):
                start = parse_clock(left, "am")
            if start >= end:
                raise ValueError("order")
            record("start", start, clock_match.group())
            record("end", end, clock_match.group())
            fields["exact_start"] = False
        else:
            exact = re.search(r"\bat\s+(" + CLOCK + r")(?![\w:])", timed, re.I)
            period = re.search(r"\b(morning|afternoon)\b", timed, re.I)
            if exact:
                record("start", parse_clock(exact[1]), exact.group())
                fields["exact_start"] = True
            elif period:
                start, end = ("08:00", "12:00") if period[1].lower() == "morning" else ("12:00", "18:00")
                record("start", start, period.group())
                record("end", end, period.group())
                fields["exact_start"] = False
    except ValueError:
        issues.append("invalid time window")
    half = re.search(r"\bhalf[- ](?:an?[- ])?hour\b", text, re.I)
    dm2 = DURATION.search(text)
    if half:
        record("duration", 30, half.group())
    elif dm2:
        minutes = number(dm2[1]) * (60 if dm2[2].lower().startswith("h") else 1)
        if 0 < minutes <= 1440:
            record("duration", minutes, dm2.group())
        else:
            issues.append("invalid duration")
    group = re.search(
        r"\b(?:for|of)\s+(" + NUMBER + r")\s*(?:people|attendees|participants|students|persons)?\b",
        text,
        re.I,
    )
    if group and not re.match(r"[-\s]*(?:hours?|minutes?|mins?|hrs?)\b", text[group.end(1) :], re.I):
        record("attendees", number(group[1]), group.group().rstrip())
    group = re.search(
        r"\b(" + NUMBER + r")[- ](?:people|attendees|participants|students|persons)\b", text, re.I
    )
    if group:
        record("attendees", number(group[1]), group.group())
    room = re.search(r"\b(?:R201|R305|Seminar)\b", text, re.I)
    if room:
        canonical = {"r201": "R201", "r305": "R305", "seminar": "Seminar"}[room.group().lower()]
        if soft_cue(text, room.start()):
            record("preferred_room", canonical, room.group())
        else:
            issues.append("fixed room " + room.group())
    if re.search(r"\b(?:UTC|GMT|EST|PST|CET|New York|London time)\b", text, re.I) and not re.search(
        r"(?:UTC|GMT)\+0?8", text, re.I
    ):
        issues.append("timezone outside Asia/Shanghai")
    return fields, proof, issues


def normalized_semantics(text, slots, turn):
    base = rule_slots(text)
    result, proof = {}, {}
    raw_people = list(dict.fromkeys(slots["people"] + base["people"]))
    if raw_people:
        result["people"] = raw_people
        proof["people"] = [evidence(text, s, turn) for s in raw_people]
    equipment = {"required": [], "preferred": []}
    for key in equipment:
        for quote in slots[key] + base[key]:
            gear = key_for(quote, EQUIPMENT)
            if gear:
                # Explicit preference cues win when both model and rule see the same item.
                target = "preferred" if soft_cue(text, text.index(quote)) else key
                if gear not in equipment[target]:
                    equipment[target].append(gear)
                proof.setdefault("equipment", []).append(evidence(text, quote, turn))
    for gear in equipment["preferred"]:
        if gear in equipment["required"]:
            equipment["required"].remove(gear)
    if equipment["required"] or equipment["preferred"]:
        result.update(equipment)
    unsupported = list(
        dict.fromkeys(
            slots["unsupported"]
            + base["unsupported"]
            + [q for q in slots["required"] if not key_for(q, EQUIPMENT)]
        )
    )
    # Preserve unknown explicitly named invitees in rules-only/offline mode too.
    for m in re.finditer(r"\b(?:Prof(?:essor)?\.?|Dr\.?)\s+[A-Z][a-z]+\b", text):
        if not key_for(m.group(), PEOPLE) and m.group() not in raw_people:
            result.setdefault("people", []).append(m.group())
            proof.setdefault("people", []).append(evidence(text, m.group(), turn))
    return result, proof, unsupported


def mock_backend(op, payload, remaining, limit, repair):
    if op == "explain":
        if payload.get("focus_rule"):
            return {
                "indices": [
                    r["index"] for r in payload["evidence"] if r["rule"] == payload["focus_rule"]
                ][:2]
            }, {}
        return {"indices": list(range(min(2, len(payload["evidence"]))))}, {}
    value = rule_slots(payload["text"], payload.get("active", False))
    if op == "extract_intent":
        value = {k: value[k] for k in ("intent", "cue")}
    return value, {}
