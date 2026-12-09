"""Agent B integrates the teammate's checked scheduler and consent workflow."""

import importlib.util
import sys
from copy import deepcopy
from datetime import datetime
from pathlib import Path

from .inference import ModelError
from .language import PEOPLE, key_for

HANDOFF = Path(__file__).resolve().parents[1] / "ModuleB"
spec = importlib.util.spec_from_file_location(
    "meetwise_handoff_server", HANDOFF / "meeting_app" / "server.py"
)
handoff_web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handoff_web)
from agent_flow import SchedulingFlow
from agent_policy import next_action
from integration import _explain
from scheduler import schedule

FIXTURE = handoff_web.FIXTURE


def trusted_context():
    return deepcopy(FIXTURE)


def resolve_people(names, context):
    ids, unknown = [], []
    for name in names:
        uid = key_for(name, PEOPLE)
        if uid in context["participants"]:
            if uid not in ids:
                ids.append(uid)
        else:
            unknown.append(name)
    return ids, unknown


def check_indices(value, size):
    indices = value["indices"]
    if (
        not isinstance(indices, list)
        or len(indices) > 2
        or len(set(indices)) != len(indices)
        or any(type(i) is not int or not 0 <= i < size for i in indices)
        or (size and not indices)
    ):
        raise ValueError("invalid evidence indices")
    return indices


class SchedulingAgent:
    def __init__(self):
        self.flow = SchedulingFlow()

    def submit(self, task, context):
        return self.flow.submit(task, context)

    def decide(self, offer, accepted, context):
        return self.flow.decide(offer, accepted, context)

    @staticmethod
    def explain(result, router, allow_cloud):
        trace = []

        def select(snapshot):
            evidence = [
                {"index": i, "rule": row.get("rule"), "room": row.get("room")}
                for i, row in enumerate(snapshot["evidence"])
            ]
            if not evidence:
                return []
            try:
                indices, rows = router.call(
                    "explain",
                    {"status": snapshot["status"], "evidence": evidence},
                    lambda v: check_indices(v, len(evidence)),
                    allow_cloud=allow_cloud,
                    tokens=65,
                )
                trace.extend(rows)
                return indices
            except ModelError as exc:
                trace.extend(exc.trace)
                raise

        answer = _explain(result, select)
        return answer["explanation"], trace


class FirstFeasibleAgent(SchedulingAgent):
    """Experiment baseline using the teammate's chronological search and one candidate."""

    def submit(self, task, context):
        result = schedule(task, context, strategy="first", max_results=1)
        return {"scheduling": result, "next_action": next_action(result), "offers": []}
