"""A's clarification loop and the coordinator for checked scheduling revisions."""

import hashlib
import json
import re
import threading
import time
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .inference import ModelError
from .language import REF, evidence, normalized_semantics, temporal, validate_slots
from .scheduling import SchedulingAgent, resolve_people, trusted_context

ZONE = ZoneInfo("Asia/Shanghai")
QUESTIONS = {
    "people": "Who must attend? Please give a name from the demo directory.",
    "date": "Which date should I search?",
    "window": "What is the earliest start and latest finish?",
    "duration": "How many minutes should the meeting last?",
    "attendees": "How many people will attend?",
}
DIRECTORY = "Prof. Li, Chen, Wu, Jiang"


@dataclass
class Session:
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    fields: dict = field(default_factory=dict)
    proof: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)
    revision: int = 0
    stage: str = "new"
    cached: dict = field(default_factory=dict)
    lock: object = field(default_factory=threading.Lock)
    touched: float = field(default_factory=time.monotonic)
    b: object = field(default_factory=SchedulingAgent)


def normalized_task(s, intent, missing, unknown):
    f = s.fields
    return {
        "schema_version": "scheduling_task.v0.1.0",
        "task_id": s.task_id,
        "revision": s.revision,
        "created_at": f["created_at"],
        "reference": {
            "reference_date": REF.isoformat(),
            "week_start": "Monday",
            "timezone": "Asia/Shanghai",
        },
        "intent": {"name": intent, "evidence": s.proof.get("intent")},
        "turn": {"index": s.revision, "modality": "text"},
        "participants": {"required": f.get("people", []), "optional": []},
        "window": {
            "date": f.get("date"),
            "earliest_start": f.get("start"),
            "latest_end": f.get("end"),
            "duration_min": f.get("duration"),
        },
        "location": {
            "capacity_min": f.get("attendees"),
            "preferred_room": f.get("preferred_room"),
            "equipment": f.get("required", []),
        },
        "constraints": {"hard": f.get("required", []), "soft": f.get("preferred", [])},
        "evidence": s.proof.copy(),
        "unresolved_references": unknown,
        "missing_fields": missing,
        "unsupported_constraints": list(s.issues),
    }


class Coordinator:
    def __init__(
        self,
        router,
        context_provider=trusted_context,
        ttl=900,
        capacity=256,
        scheduling_agent=SchedulingAgent,
    ):
        self.router = router
        self.scheduling_agent = scheduling_agent
        self.context_provider = context_provider
        self.sessions = {}
        self.lock = threading.Lock()
        self.ttl, self.capacity = ttl, capacity

    def message(self, body):
        if not isinstance(body, dict):
            raise ValueError("expected JSON object")
        rid = body.get("request_id") or uuid.uuid4().hex
        sid = body.get("session_id") or uuid.uuid5(uuid.NAMESPACE_URL, "meetwise:" + str(rid)).hex
        for key in (sid, rid):
            if not isinstance(key, str) or not 1 <= len(key) <= 96:
                raise ValueError("invalid session/request ID")
        if body.get("modality", "text") != "text":
            return {"status": "error", "error": "unsupported_modality", "session_id": sid, "trace": []}
        is_decision = "accepted" in body
        if is_decision:
            if type(body["accepted"]) is not bool or not isinstance(body.get("offer_id"), str):
                raise ValueError("explicit boolean and offer ID required")
        elif not isinstance(body.get("text"), str) or not 0 < len(body["text"].strip()) <= 4000:
            raise ValueError("expected 1 to 4000 characters")
        now = time.monotonic()
        with self.lock:
            for key in [
                k for k, s in self.sessions.items() if now - s.touched > self.ttl and not s.lock.locked()
            ]:
                del self.sessions[key]
            if sid not in self.sessions:
                if is_decision:
                    return {
                        "status": "error",
                        "error": "expired_session",
                        "session_id": sid,
                        "trace": [],
                    }
                if len(self.sessions) >= self.capacity:
                    return {"status": "error", "error": "sessions_full", "session_id": sid, "trace": []}
                self.sessions[sid] = Session(b=self.scheduling_agent())
            s = self.sessions[sid]
            s.touched = now
        signature = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        with s.lock:
            if rid in s.cached:
                previous, answer = s.cached[rid]
                if previous != signature:
                    raise ValueError("request ID reused with changed input")
                return deepcopy(answer)
            if len(s.cached) >= 20:
                return {"status": "error", "error": "turn_limit", "session_id": sid, "trace": []}
            allow = body.get("allow_cloud") is True
            try:
                if is_decision:
                    if s.stage != "offer":
                        answer = {"status": "error", "error": "no_pending_offer", "trace": []}
                    else:
                        out = s.b.decide(body["offer_id"], body["accepted"], self.context_provider())
                        if out["flow_status"] == "rechecked":
                            s.revision += 1
                            answer = self._present(s, out, allow, body.get("explain", True))
                            answer["trace"].insert(
                                0,
                                {
                                    "agent": "B",
                                    "action": "consent_and_recheck",
                                    "previous_request_id": out["previous_request_id"],
                                    "new_request_id": out["revised_request_id"],
                                },
                            )
                        elif out["flow_status"] == "declined":
                            s.stage = "done"
                            answer = {
                                "status": "declined",
                                "trace": [{"agent": "B", "action": "respect_decline"}],
                            }
                        else:
                            answer = {"status": "error", "error": out["flow_status"], "trace": []}
                elif s.stage in {"done", "offer"}:
                    answer = {
                        "status": "error",
                        "error": "start_new_session" if s.stage == "done" else "offer_decision_required",
                        "trace": [],
                    }
                else:
                    answer = self._interpret(s, body["text"].strip(), allow, body.get("explain", True))
            except ModelError as exc:
                answer = {"status": "error", "error": exc.code, "trace": exc.trace}
            answer.update(session_id=sid, request_id=rid)
            s.cached[rid] = (signature, deepcopy(answer))
            s.touched = time.monotonic()
            return answer

    def _interpret(self, s, text, allow, explain):
        active = s.stage == "clarify"
        clock, clockproof, issues = temporal(text, s.revision + 1)
        remainder = text
        for span in clockproof.values():
            remainder = remainder.replace(span["quote"], " ")
        if (
            active
            and clockproof
            and not issues
            and not re.sub(
                r"\b(?:for|from|on|at|please|and|the|window|duration|is)\b|[\s.,!?;:()]+",
                "",
                remainder,
                flags=re.I,
            )
        ):
            slots = {
                "intent": "modify",
                "cue": next(iter(clockproof.values()))["quote"],
                "people": [],
                "required": [],
                "preferred": [],
                "unsupported": [],
            }
            trace = [{"agent": "A", "action": "normalize_time_reply", "fields": list(clockproof)}]
        else:
            slots, trace = self.router.call(
                "extract_slots",
                {"text": text, "active": active},
                lambda val: validate_slots(val, text),
                allow_cloud=allow,
            )
        s.revision += 1
        if "created_at" not in s.fields:
            s.fields["created_at"] = datetime.now(ZONE).isoformat()
        intent = slots["intent"]
        if not active or intent in {"query", "cancel"}:
            s.proof["intent"] = evidence(text, slots["cue"], s.revision)
        if intent in {"cancel", "query"} or (intent == "modify" and not active):
            s.stage = "done"
            trace.append({"agent": "A", "action": "report_supported_scope", "intent": intent})
            return {
                "status": "interpreted_only",
                "intent": intent,
                "task": normalized_task(s, intent, [], []),
                "trace": trace,
            }
        semantic, slotproof, other = normalized_semantics(text, slots, s.revision)
        old = s.fields
        if clock.get("exact_start"):
            old.pop("end", None)
            s.proof.pop("end", None)
        old.update(clock)
        old.update(semantic)
        s.proof.update(clockproof)
        s.proof.update(slotproof)
        # Unsupported requirements persist until explicitly withdrawn.
        if "drop" in text.lower() or "remove" in text.lower():
            withdrawn = [item for item in s.issues if item.lower() in text.lower()]
            s.issues = [item for item in s.issues if item not in withdrawn]
            other = [item for item in other if item not in withdrawn]
            issues = [item for item in issues if item not in withdrawn]
        s.issues = list(
            dict.fromkeys(s.issues + other + [i for i in issues if not i.startswith("invalid ")])
        )
        raw = old.get("people", [])
        context = self.context_provider()
        people, unknown = resolve_people(raw, context)
        missing = [k for k in ("people", "date", "duration") if not old.get(k)]
        if not old.get("start") or (not old.get("end") and not old.get("exact_start")):
            missing.append("window")
        if old.get("attendees", len(people)) < len(people):
            missing.append("attendees")
        transient = [i for i in issues if i.startswith("invalid ")]
        task = normalized_task(s, "create", missing, unknown)
        questions = [QUESTIONS[k] for k in missing]
        if unknown:
            questions.append(
                "Please identify " + ", ".join(unknown) + " using the directory: " + DIRECTORY + "."
            )
        for problem in s.issues + transient:
            questions.append("Please revise or explicitly drop this requirement: " + problem + ".")
        if questions:
            s.stage = "clarify"
            trace.append(
                {"agent": "A", "action": "ask_clarification", "missing": missing, "unresolved": unknown}
            )
            return {
                "status": "needs_information",
                "questions": questions[:3],
                "task": task,
                "trace": trace,
            }
        start = datetime.fromisoformat(old["date"] + "T" + old["start"]).replace(tzinfo=ZONE)
        end = (
            start + timedelta(minutes=old["duration"])
            if old.get("exact_start")
            else datetime.fromisoformat(old["date"] + "T" + old["end"]).replace(tzinfo=ZONE)
        )
        if end <= start or end.date() != start.date():
            s.stage = "clarify"
            return {
                "status": "needs_information",
                "questions": [QUESTIONS["window"]],
                "task": task,
                "trace": trace + [{"agent": "A", "action": "ask_clarification", "missing": ["window"]}],
            }
        task["window"]["latest_end"] = end.strftime("%H:%M")
        btask = {
            "request_id": f'{s.task_id}-{s.revision}-{context["snapshot_version"]}',
            "start": start.isoformat(),
            "end": end.isoformat(),
            "duration_minutes": old["duration"],
            "participants": people,
            "attendees": old.get("attendees", len(people)),
            "equipment": old.get("required", []),
        }
        if old.get("preferred_room"):
            btask["preferred_room"] = old["preferred_room"]
        trace.append({"agent": "A", "action": "submit_checked_task", "revision": s.revision})
        answer = self._present(s, s.b.submit(btask, context), allow, explain)
        answer.update(
            task=task,
            defaults=[] if "attendees" in old else ["headcount = named participants"],
            unscored_preferences=old.get("preferred", []),
            trace=trace + answer["trace"],
        )
        return answer

    def _present(self, s, out, allow, explain):
        result = out["scheduling"]
        action = out["next_action"]["action"]
        trace = [
            {
                "agent": "B",
                "action": action,
                "status": result["status"],
                "checked": result.get("checked", 0),
                "snapshot": result["snapshot_version"],
            }
        ]
        s.stage = "offer" if out["offers"] else "done"
        explanation = {"status": "not_requested", "evidence": []}
        if explain and result["evidence"]:
            explanation, rows = s.b.explain(result, self.router, allow)
            trace.extend(rows)
        return {
            "status": result["status"],
            "scheduling": result,
            "offers": out["offers"],
            "next_action": action,
            "explanation": explanation,
            "trace": trace,
        }
