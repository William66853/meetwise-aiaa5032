"""Run HTTP acceptance cases against a disposable planner database."""

import base64
import concurrent.futures
import json
import os
import argparse
import tempfile
import threading
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.request import build_opener, ProxyHandler, Request
from meetwise.conversation import Coordinator
from meetwise.inference import InferenceAgent
from meetwise.language import mock_backend
from meetwise.web import build_handler
from meetwise.planner import EXAMPLES

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=["mock", "local"], default="mock")
    args = parser.parse_args()
    report = {"mode": args.mode}
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(
            MEETWISE_DB=d + "/db",
            MEETWISE_MODE=args.mode,
            MEETWISE_MEDIA_PROVIDER="local",
            MEETWISE_TEXT_PROVIDER="rules",
        )
        router = InferenceAgent.from_env(mock_backend)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), build_handler(Coordinator(router)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = "http://127.0.0.1:" + str(srv.server_port)

        def api(path, body=None):
            request = Request(
                url + "/api/" + path,
                None if body is None else json.dumps(body).encode(),
                headers={"Content-Type": "application/json"},
            )
            with build_opener(ProxyHandler({})).open(request, timeout=120) as r:
                return json.load(r)

        def plan(text):
            return api("planner/plan", {"text": text})

        def confirm(p):
            return api("planner/confirm", {"id": p["id"], "choice": 0})

        try:
            payload = {"text": ""}
            for key, name, mime in [
                ("image", "exam.png", "image/png"),
                ("audio", "request.wav", "audio/wav"),
            ]:
                payload[key] = (
                    "data:"
                    + mime
                    + ";base64,"
                    + base64.b64encode(
                        (ROOT / "examples/planner" / name).read_bytes()
                    ).decode()
                )
            result = api("planner/plan", payload)
            assert result["status"] == "ready", result
            slots = result["options"][0]
            assert [(s["day"], s["start"][11:16]) for s in slots] == [
                ("2026-12-09", "20:00"),
                ("2026-12-10", "19:00"),
            ]
            assert all(s["room"] in ("S201", "S203") for s in slots)
            assert confirm(result)["status"] == confirm(result)["status"] == "booked"
            rows = [e for e in api("planner/home")["events"] if e["kind"] == "预约"]
            assert len(rows) == 2
            report["media_and_idempotent_commit"] = dict(
                evidence=result["evidence"], slots=slots, bookings=len(rows)
            )
            for s in EXAMPLES[1:4]:
                res = plan(s)
                assert res["status"] == "ready" and confirm(res)["status"] == "booked"
                report[s] = res["options"][0]
            assert plan("12月8日下午预约20人讨论室，60分钟")["status"] == "unavailable"
            assert plan("帮我预约讨论室")["status"] == "clarify"
            report["missing_date_and_impossible_capacity"] = "passed"
            race = "12月7日下午帮我预约四人讨论室，要白板，60分钟"
            drafts = [plan(race), plan(race)]
            with concurrent.futures.ThreadPoolExecutor(2) as pool:
                states = sorted(x["status"] for x in pool.map(confirm, drafts))
            assert states == ["booked", "changed"]
            report["race"] = states
            # With evening one fully occupied, return just the second night.
            busy = plan("12月9日20:00到22:00帮我预约自习室，120分钟")
            assert busy["status"] == "unavailable"
            # The existing second night leaves no two-hour gap inside 19–21.
            partial = plan(
                "考试是12月11日，帮我预约考前两晚自习室，18:00到19:00，每次60分钟"
            )
            assert partial["status"] == "partial" and [
                x["day"] for x in partial["options"][0]
            ] == ["2026-12-10"]
            report["partial_offer"] = partial["options"][0]
            # Occupy the second session after preview and verify the first insert rolls back.
            pending = plan("12月7日和12月8日18:00到19:00帮我预约自习室，每次60分钟")
            blocker = plan("12月8日18:00到19:00帮我预约自习室，60分钟")
            assert (
                confirm(blocker)["status"] == "booked"
                and confirm(pending)["status"] == "changed"
            )
            assert not any(
                e.get("id") == pending["id"] for e in api("planner/home")["events"]
            )
            report["two_day_rollback"] = "zero rows from rejected bundle"
            flexible = plan(
                "考试是12月11日，帮我在考前任选两个晚上预约自习室，18:00到19:00，每次60分钟"
            )
            assert flexible["status"] == "ready" and len(flexible["options"][0]) == 2, (
                flexible
            )
            report["flexible_dates"] = flexible["options"][0]
            diag = api("operations/diagnose", {})
            log = api("operations/drill", {})["events"]
            assert (
                "circuit_open" in [e["outcome"] for e in log]
                and log[-1]["operation"] == "C · 恢复接入"
            )
            report["diagnosis"] = diag
            report["isolated_drill"] = log
            report["acceptance"] = "passed"
        except Exception as error:
            report["acceptance"] = "failed"
            report["error"] = str(error) or type(error).__name__
            raise
        finally:
            report["operations"] = api("operations")
            args.output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n"
            )
            srv.shutdown()
            srv.server_close()
            router.close()


if __name__ == "__main__":
    main()
