import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer

from meetwise.conversation import Coordinator
from meetwise.inference import InferenceAgent, ModelError
from meetwise.language import mock_backend, temporal, validate_slots
from meetwise.scheduling import trusted_context, check_indices
from meetwise.web import build_handler

EXAMPLE = "I need a meeting for four with Prof. Li on December 1. Video is required."


class Conversations(unittest.TestCase):
    def test_model_case_changes_resolve_to_actual_source_characters(self):
        text = "Schedule with Prof. Li. Video is required."
        data = {
            "intent": "create",
            "cue": "schedule",
            "people": ["prof. li"],
            "required": ["video"],
            "preferred": [],
            "unsupported": [],
        }
        corrected = validate_slots(data, text)
        self.assertEqual(corrected["required"], ["Video"])
        self.assertEqual(corrected["people"], ["Prof. Li"])
        with self.assertRaises(ValueError):
            validate_slots(dict(data, required=["webcam"]), text)

    def setUp(self):
        self.router = InferenceAgent(mock_backend, mode="mock")
        self.addCleanup(self.router.close)
        self.agent = Coordinator(self.router)

    def turn(self, text, sid="demo", **extra):
        return self.agent.message(dict(session_id=sid, text=text, **extra))

    def test_dialogue_and_consent(self):
        first = self.turn(EXAMPLE)
        self.assertEqual(first["status"], "needs_information")
        second = self.turn("From 2 to 3 pm for 60 minutes.")
        self.assertEqual(second["status"], "infeasible_proven")
        self.assertEqual(first["task"]["task_id"], second["task"]["task_id"])
        self.assertEqual(second["task"]["evidence"]["duration"]["turn"], 2)
        offer = second["offers"][0]["offer_id"]
        self.assertEqual(
            self.agent.message(dict(session_id="demo", accepted=True, offer_id="bogus"))["error"],
            "unknown_offer",
        )
        args = dict(session_id="demo", accepted=True, offer_id=offer, request_id="decision")
        final = self.agent.message(args)
        self.assertEqual(["R201", "Seminar"], [c["room"] for c in final["scheduling"]["candidates"]])
        self.assertEqual(self.agent.message(args), final)
        self.assertNotEqual(
            final["trace"][0]["previous_request_id"], final["trace"][0]["new_request_id"]
        )

    def test_decline_and_independent_sessions(self):
        result = self.turn(EXAMPLE + " From 2 to 3 pm for 60 minutes.")
        args = dict(accepted=False, offer_id=result["offers"][0]["offer_id"])
        self.assertEqual(
            self.agent.message(dict(session_id="other", **args))["error"], "expired_session"
        )
        self.assertEqual(self.agent.message(dict(session_id="demo", **args))["status"], "declined")

    def test_directory_timezone_and_constraints(self):
        r = self.turn("Book 30 minutes with Dr. Vega tomorrow from 09:00 to 10:00.")
        self.assertTrue(r["task"]["unresolved_references"])
        self.assertEqual(self.turn("With Chen.")["status"], "feasible")
        r = self.turn(
            "Book a weekly meeting with Chen tomorrow from 9am to 10am for 30 minutes.", "repeat"
        )
        self.assertEqual(r["status"], "needs_information")
        self.assertEqual(self.turn("Drop the weekly requirement.", "repeat")["status"], "feasible")

    def test_typed_intent_and_modality(self):
        self.assertEqual(self.turn("Cancel my meeting.")["status"], "interpreted_only")
        r = self.agent.message({"modality": "audio", "text": "hello"})
        self.assertEqual(r["error"], "unsupported_modality")

    def test_retry_and_scope_of_trusted_identity(self):
        body = {"text": EXAMPLE, "request_id": "same"}
        self.assertEqual(self.agent.message(body), self.agent.message(body))
        with self.assertRaises(ValueError):
            self.agent.message(dict(body, text="Cancel."))

        def denied():
            c = trusted_context()
            c["identity"]["permissions"] = []
            return c

        engine = Coordinator(self.router, context_provider=denied)
        res = engine.message(
            {
                "text": EXAMPLE + " From 2 to 3 pm for 60 minutes.",
                "identity": {"verified": True, "permissions": ["schedule"]},
            }
        )
        self.assertEqual(res["next_action"], "stop_permission_denied")

    def test_temporal(self):
        for text, start, end in [
            ("from 2 to 3 pm", "14:00", "15:00"),
            ("between 11 and 1 pm", "11:00", "13:00"),
            ("14:00–15:00", "14:00", "15:00"),
        ]:
            f, _, _ = temporal(text, 1)
            self.assertEqual((f["start"], f["end"]), (start, end))
        self.assertEqual(temporal("tomorrow for half an hour", 1)[0]["duration"], 30)
        self.assertTrue(temporal("February 30, 2026", 1)[2])


class Routing(unittest.TestCase):
    def test_idempotent_operation_and_conflicting_replay(self):
        calls = []

        def fn(*args):
            calls.append(1)
            return {"value": 2}, {}

        agent = InferenceAgent(fn)
        self.addCleanup(agent.close)
        results = [
            agent.call("extract_intent", {"text": "a"}, lambda x: x, request_id="same") for _ in range(2)
        ]
        self.assertEqual(results[0], results[1])
        self.assertEqual(len(calls), 1)
        with self.assertRaises(ModelError) as error:
            agent.call("extract_intent", {"text": "b"}, lambda x: x, request_id="same")
        self.assertEqual(error.exception.code, "request_id_reused")

    def test_adaptive_routes_around_a_busy_local_lane(self):
        entered = threading.Event()
        release = threading.Event()

        def local(*args):
            entered.set()
            release.wait(0.5)
            return {"where": "local"}, {}

        def cloud(*args):
            return {"where": "cloud"}, {}

        agent = InferenceAgent(local, cloud=cloud, workers=1, cloud_calls=1)
        self.addCleanup(agent.close)
        with ThreadPoolExecutor(max_workers=1) as pool:
            f = pool.submit(agent.call, "explain", {}, lambda x: x, policy="local")
            self.assertTrue(entered.wait(0.2))
            try:
                value, trace = agent.call("explain", {}, lambda x: x, timeout=0.1, allow_cloud=True)
                self.assertEqual(value["where"], "cloud")
                self.assertEqual(trace[0]["action"], "local_queue_deadline")
                with self.assertRaises(ModelError) as err:
                    agent.call("explain", {}, lambda x: x, timeout=0.1, allow_cloud=False)
                self.assertEqual(err.exception.code, "predicted_deadline_miss")
            finally:
                release.set()
            self.assertEqual(f.result()[0]["where"], "local")

    def test_repair_then_allowed_escalation(self):
        seen = []

        def bad(*a):
            seen.append("local")
            return {"bad": True}, {}

        def good(*a):
            seen.append("cloud")
            return {"good": True}, {}

        agent = InferenceAgent(bad, cloud=good, cloud_calls=1)
        self.addCleanup(agent.close)
        val, rows = agent.call("explain", {}, lambda v: v["good"], allow_cloud=True)
        self.assertTrue(val)
        self.assertEqual(seen, ["local", "local", "cloud"])
        self.assertEqual(len({r["attempt_id"] for r in rows}), 3)
        with self.assertRaises(ModelError):
            agent.call("explain", {}, lambda v: v["good"], allow_cloud=True)
        self.assertEqual(seen.count("cloud"), 1)

    def test_bounded_admission_and_late_result(self):
        gate = threading.Event()
        started = threading.Event()

        def busy(*a):
            started.set()
            gate.wait(0.3)
            return {}, {}

        agent = InferenceAgent(busy, workers=1, queue=0, timeout=0.12)
        self.addCleanup(agent.close)
        with ThreadPoolExecutor(max_workers=1) as pool:
            f = pool.submit(agent.call, "explain", {}, lambda v: v)
            self.assertTrue(started.wait(0.1))
            with self.assertRaises(ModelError) as e:
                agent.call("explain", {}, lambda v: v, policy="local")
            self.assertEqual(e.exception.code, "overloaded")
            with self.assertRaises(ModelError) as e:
                f.result()
            self.assertEqual(e.exception.code, "deadline")
            self.assertEqual(agent.lanes["local"].forecast("explain")[0], 1)
            gate.set()

    def test_explanation_cannot_change_schedule(self):
        def provider(op, *a):
            if op == "explain":
                return {"indices": [900]}, {}
            return mock_backend(op, *a)

        agent = InferenceAgent(provider)
        self.addCleanup(agent.close)
        out = Coordinator(agent).message({"text": EXAMPLE + " From 2 to 3 pm for 60 minutes."})
        self.assertEqual(out["status"], "infeasible_proven")
        self.assertEqual(out["explanation"]["status"], "unavailable")
        for invalid in ([True], [0, 0], [], [-1]):
            with self.assertRaises(ValueError):
                check_indices({"indices": invalid}, 1)


class HttpEntry(unittest.TestCase):
    def test_live_http_contract(self):
        agent = InferenceAgent(mock_backend, mode="mock")
        server = ThreadingHTTPServer(("127.0.0.1", 0), build_handler(Coordinator(agent)))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            for endpoint in ("/api/module-a", "/api/module-c"):
                data = json.dumps({"text": EXAMPLE}).encode()
                with urlopen(
                    Request(base + endpoint, data, {"Content-Type": "application/json"}), timeout=4
                ) as r:
                    value = json.load(r)
                    self.assertTrue(value["trace"])
            with urlopen(base + "/api/status") as r:
                self.assertEqual(json.load(r)["mode"], "mock")
        finally:
            server.shutdown()
            server.server_close()
            agent.close()
