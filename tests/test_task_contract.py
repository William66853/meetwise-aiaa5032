import json
import unittest
from pathlib import Path
from jsonschema import Draft202012Validator, FormatChecker
from meetwise.conversation import Coordinator
from meetwise.inference import InferenceAgent
from meetwise.language import mock_backend


class Contract(unittest.TestCase):
    def test_schema_and_offsets_across_revisions(self):
        root = Path(__file__).resolve().parents[1]
        schema = json.loads((root / "contracts/scheduling_task.v0.1.0.json").read_text())
        validator = Draft202012Validator(schema, format_checker=FormatChecker())
        agent = InferenceAgent(mock_backend, mode="mock")
        self.addCleanup(agent.close)
        app = Coordinator(agent)
        turns = ["Schedule with Chen tomorrow.", "From 09:00 to 10:00 for 30 minutes."]
        for i, text in enumerate(turns):
            task = app.message({"text": text, "session_id": "schema"})["task"]
            validator.validate(task)
            for spans in task["evidence"].values():
                for s in spans if isinstance(spans, list) else [spans]:
                    self.assertEqual(turns[s["turn"] - 1][s["start"] : s["end"]], s["quote"])
