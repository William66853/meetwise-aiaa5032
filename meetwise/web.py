import argparse
import json
import os
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .operations import diagnose
from .planner import Planner
from .conversation import Coordinator
from .inference import InferenceAgent, ModelError
from .language import mock_backend, validate_slots
from .scheduling import handoff_web

STATIC = Path(__file__).parent / "static"
REPLAY = Path(__file__).resolve().parents[1] / "evidence" / "gpu" / "demo.jsonl"


def build_handler(engine):
    planner = Planner(engine.router)

    class Handler(handoff_web.Handler):
        def do_GET(self):
            path = urlparse(self.path).path
            if path in {"/api/planner/home", "/api/operations"}:
                return self.respond(
                    200,
                    planner.home() if path.endswith("home") else planner.ops.snapshot(),
                )
            if path in {"/examples/exam.png", "/examples/request.wav"}:
                data = (
                    STATIC.parents[1] / "examples" / "planner" / Path(path).name
                ).read_bytes()
                self.send_response(200)
                self.send_header(
                    "Content-Type", "image/png" if path.endswith("png") else "audio/wav"
                )
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            if path in {
                "/",
                "/index.html",
                "/structured",
                "/structured-adapters.js",
                "/legacy",
                "/operations",
                "/planner.css",
                "/planner.js",
                "/meetwise.css",
                "/meetwise.js",
            }:
                name = {
                    "/": "planner.html",
                    "/index.html": "planner.html",
                    "/legacy": "index.html",
                    "/operations": "operations.html",
                    "/structured": "structured.html",
                }.get(path, path.lstrip("/"))
                data = (STATIC / name).read_bytes()
                hub_url = os.getenv("MEETWISE_DESKTOP_HOME")
                if hub_url and name.endswith(".html"):
                    label = (
                        "DeepSeek 演示"
                        if engine.router.mode == "deepseek"
                        else "本地模型 · 实际推理"
                    )
                    data = data.replace(
                        b"</nav>",
                        f'<a href="{hub_url}/">切换模式</a><a href="{hub_url}/monitor">监控演示</a></nav>'.encode(),
                    )
                    if name == "planner.html":
                        data = data.replace(
                            b"</aside>",
                            f'<iframe title="C 监控演示请求动态" src="{hub_url}/activity" style="width:100%;height:120px;border:0;border-radius:12px"></iframe></aside>'.encode(),
                        )
                        data = data.replace(
                            "课程、考试和预约，都在你的个人日历里。".encode(),
                            label.encode(),
                        )
                mime = {
                    ".html": "text/html",
                    ".css": "text/css",
                    ".js": "application/javascript",
                }[Path(name).suffix]
                self.send_response(200)
                self.send_header("Content-Type", mime + "; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif path == "/api/replay":
                if not REPLAY.is_file():
                    return self.respond(404, {"error": "recording_unavailable"})
                self.respond(
                    200,
                    {
                        "source": "recorded_gpu",
                        "turns": [
                            json.loads(line)
                            for line in REPLAY.read_text(encoding="utf-8").splitlines()
                            if line
                        ],
                    },
                )
            elif path == "/api/status":
                self.respond(
                    200,
                    {
                        "mode": engine.router.mode,
                        "model": (
                            os.getenv("MEETWISE_MODEL", "qwen3-14b-awq")
                            if engine.router.mode == "local"
                            else "deepseek-flash" if engine.router.mode == "deepseek" else None
                        ),
                        "snapshot": engine.context_provider()["snapshot_version"],
                        "recorded_demo": REPLAY.is_file()
                        and engine.router.mode != "deepseek",
                    },
                )
            else:
                super().do_GET()

        def do_POST(self):
            if os.getenv("MEETWISE_DESKTOP_HOME"):
                host = self.headers.get("Host")
                port = self.server.server_port
                if (host not in {f"127.0.0.1:{port}", f"localhost:{port}"}
                    or self.headers.get("Origin") not in {None, f"http://{host}"}
                    or self.headers.get_content_type() != "application/json"):
                    return self.respond(403, {"error": "请从本机工作台提交"})
            path = urlparse(self.path).path
            if path in {
                "/api/planner/plan",
                "/api/planner/confirm",
                "/api/planner/event",
                "/api/operations/drill",
                "/api/operations/diagnose",
            }:
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 1 <= size <= 17 * 1024 * 1024:
                        raise ValueError("请求大小超限")
                    body = json.loads(self.rfile.read(size))
                    if not isinstance(body, dict):
                        raise ValueError("请求格式错误")
                    if path.endswith("/drill"):
                        result = {"events": planner.ops.drill()}
                    elif path.endswith("/diagnose"):
                        result = diagnose(planner.ops, engine.router)
                    elif path.endswith("/event"):
                        result = planner.change_event(body)
                    elif path.endswith("/confirm"):
                        result = planner.confirm(body.get("id"), body.get("choice"))
                    else:
                        result = planner.plan(body)
                    return self.respond(200, result)
                except (ValueError, TypeError, KeyError) as exc:
                    return self.respond(400, {"error": str(exc)})
                except ModelError as exc:
                    return self.respond(503, {"error": f"推理服务未完成请求（{exc.code}），请检查模型服务连接后重试。"})
                except Exception as exc:
                    return self.respond(
                        503, {"error": "服务暂时不可用 · " + type(exc).__name__}
                    )
            if path not in {"/api/chat", "/api/module-a", "/api/module-c"}:
                return super().do_POST()
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 1 <= size <= 16384:
                    return self.respond(400, {"error": "invalid_size"})
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError("expected object")
                if path == "/api/module-c":
                    text = body.get("text")
                    op = body.get("task_type", body.get("operation", "extract_intent"))
                    if (
                        not isinstance(text, str)
                        or not text.strip()
                        or len(text) > 4000
                        or op not in {"extract_intent", "extract_slots"}
                    ):
                        raise ValueError("unsupported operation or input")
                    timeout = body.get("timeout_ms", int(engine.router.timeout * 1000))
                    limit = body.get("max_output_tokens", 240)
                    if (
                        type(timeout) is not int
                        or not 1 <= timeout <= 120000
                        or type(limit) is not int
                        or not 8 <= limit <= 512
                    ):
                        raise ValueError("invalid model-call budget")
                    if body.get("expected_schema_version", op + ".v1") != op + ".v1":
                        raise ValueError("unsupported expected_schema_version")
                    v, t = engine.router.call(
                        op,
                        {"text": text, "active": False},
                        lambda val: validate_slots(
                            val, text, just_intent=op == "extract_intent"
                        ),
                        allow_cloud=body.get("allow_cloud") is True,
                        timeout=timeout / 1000,
                        tokens=limit,
                        policy=body.get("routing_policy", "adaptive"),
                        request_id=body.get("request_id"),
                    )
                    return self.respond(200, {"value": v, "trace": t})
                self.respond(200, engine.message(body))
            except (ValueError, TypeError) as exc:
                self.respond(400, {"error": str(exc)})
            except ModelError as exc:
                self.respond(503, {"error": exc.code, "trace": exc.trace})

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Meetwise campus scheduling agent")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    router = InferenceAgent.from_env(mock_backend)
    app = Coordinator(router)
    try:
        if args.demo:
            r = app.message(
                {
                    "text": "I need a meeting for four with Prof. Li on December 1. Video is required."
                }
            )
            print(json.dumps(r))
            sid = r["session_id"]
            r = app.message(
                {"session_id": sid, "text": "From 2 to 3 pm for 60 minutes."}
            )
            print(json.dumps(r))
            if r.get("offers"):
                print(
                    json.dumps(
                        app.message(
                            {
                                "session_id": sid,
                                "offer_id": r["offers"][0]["offer_id"],
                                "accepted": True,
                            }
                        )
                    )
                )
        else:
            with ThreadingHTTPServer(
                ("127.0.0.1", args.port), build_handler(app)
            ) as server:
                print(
                    f"Meetwise ({router.mode}) at http://127.0.0.1:{args.port}",
                    flush=True,
                )
                server.serve_forever()
    finally:
        router.close()
