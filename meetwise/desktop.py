"""Loopback launchpad. Isolated worker processes keep model profiles independent."""

import argparse
import json
import multiprocessing
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from urllib.request import build_opener, ProxyHandler

from .load_demo import HostCPU, LoadDemo

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "meetwise/static"
PORT = int(os.getenv("MEETWISE_DESKTOP_PORT", "8770"))
ORIGIN = f"http://127.0.0.1:{PORT}"
STATE = Path.home() / ".meetwise"
IDENTITY = "meetwise-desktop-1"
HTTP = build_opener(ProxyHandler({}))


def demo_key():
    return os.getenv("DEEPSEEK_API_KEY", "").strip()


def run_workspace(mode, key, pipe):
    from .web import build_handler
    from .conversation import Coordinator
    from .inference import InferenceAgent
    from .language import mock_backend

    for var in ("MEETWISE_CLOUD_URL", "MEETWISE_CLOUD_KEY", "MEETWISE_CLOUD_MODEL"):
        os.environ.pop(var, None)
    os.environ.update(
        MEETWISE_MODE=mode,
        MEETWISE_DESKTOP_HOME=ORIGIN,
        MEETWISE_DB=str(STATE / (mode + "-bookings.sqlite3")),
        MEETWISE_TEXT_PROVIDER="deepseek" if mode == "deepseek" else "local",
        MEETWISE_MEDIA_PROVIDER="deepseek" if mode == "deepseek" else "local",
    )
    if mode == "deepseek":
        os.environ["DEEPSEEK_API_KEY"] = key
    router = InferenceAgent.from_env(mock_backend)
    try:
        with ThreadingHTTPServer(
            ("127.0.0.1", 0), build_handler(Coordinator(router))
        ) as server:
            pipe.send(server.server_port)
            pipe.close()
            server.serve_forever()
    finally:
        router.close()


class Hub:
    def __init__(self):
        self.workers = {}
        self.key = None
        self.lock = threading.Lock()
        self.demo = LoadDemo()
        self.cpu = HostCPU()
        self.cpu.sample()

    def workspace(self, mode):
        if mode not in ("deepseek", "local"):
            raise ValueError("请选择运行模式")
        with self.lock:
            key = demo_key() if mode == "deepseek" else ""
            if mode == "deepseek" and not key:
                raise ValueError("演示服务尚未配置，请设置 DEEPSEEK_API_KEY 环境变量")
            replace = mode == "deepseek" and key != self.key
            existing = self.workers.get(mode)
            if existing and existing[0].is_alive():
                if not replace:
                    return existing[1]
                existing[0].terminate()
                existing[0].join(3)
            ctx = multiprocessing.get_context("spawn")
            rx, tx = ctx.Pipe(duplex=False)
            proc = ctx.Process(
                target=run_workspace,
                args=(mode, key, tx),
                daemon=True,
            )
            proc.start()
            tx.close()
            try:
                if not rx.poll(12):
                    raise ValueError("启动超时，请重试")
                port = rx.recv()
            except (EOFError, ValueError):
                proc.terminate()
                proc.join(3)
                raise ValueError("预约服务启动失败，请检查启动日志")
            finally:
                rx.close()
            if mode == "deepseek":
                self.key = key
            self.workers[mode] = (proc, port)
            return port

    def close(self):
        for proc, _ in self.workers.values():
            if proc.is_alive():
                proc.terminate()
            proc.join(2)


def handler(hub):
    class Handler(BaseHTTPRequestHandler):
        def send_data(self, data, mime="application/json", code=200):
            raw = (
                data
                if isinstance(data, bytes)
                else json.dumps(data, ensure_ascii=False).encode()
            )
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def log_request(self, code="-", size="-"):
            if self.command == "GET" and self.path in {"/api/load", "/api/desktop"} and code == 200:
                return
            super().log_request(code, size)

        def allowed(self):
            return self.headers.get("Host") in (
                f"127.0.0.1:{PORT}",
                f"localhost:{PORT}",
            )

        def do_GET(self):
            if not self.allowed():
                return self.send_error(403)
            route = urlparse(self.path).path
            files = {
                "/": ("choose.html", "text/html"),
                "/monitor": ("load.html", "text/html"),
                "/activity": ("activity.html", "text/html"),
                "/desktop.css": ("desktop.css", "text/css"),
                "/desktop.js": ("desktop.js", "application/javascript"),
            }
            if route in files:
                name, mime = files[route]
                return self.send_data((STATIC / name).read_bytes(), mime)
            if route == "/api/desktop":
                return self.send_data(dict(service=IDENTITY))
            if route == "/api/spec-replay":
                record = json.loads((ROOT / "evidence/planner/spec_replay.json").read_text())
                return self.send_data({k: record[k] for k in ("requests", "identical", "summary", "mode")})
            if route == "/api/load":
                result = hub.demo.state()
                result["cpu"] = hub.cpu.sample()
                return self.send_data(result)
            self.send_error(404)

        def do_POST(self):
            origin = self.headers.get("Origin")
            if (
                not self.allowed()
                or (origin and origin != "http://" + self.headers["Host"])
                or self.headers.get_content_type() != "application/json"
            ):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 1 <= size <= 2048:
                    raise ValueError("请求大小错误")
                obj = json.loads(self.rfile.read(size))
                if not isinstance(obj, dict):
                    raise ValueError("请求格式错误")
                if self.path == "/api/workspace":
                    port = hub.workspace(obj.get("mode"))
                    return self.send_data(dict(url=f"http://127.0.0.1:{port}/"))
                if self.path == "/api/load" and obj.get("action") in (
                    "start",
                    "pause",
                    "restart",
                ):
                    return self.send_data(hub.demo.state(obj["action"]))
                return self.send_error(404)
            except ValueError as exc:
                return self.send_data(dict(error=str(exc)), code=400)

    return Handler


def ready():
    try:
        with HTTP.open(ORIGIN + "/api/desktop", timeout=0.5) as r:
            return json.load(r).get("service") == IDENTITY
    except (OSError, ValueError):
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("page", choices=["serve", "home", "monitor"])
    args = parser.parse_args()
    STATE.mkdir(mode=0o700, exist_ok=True)
    if args.page == "serve":
        hub = Hub()

        def stop(*_):
            raise SystemExit()

        signal.signal(signal.SIGTERM, stop)
        try:
            with ThreadingHTTPServer(("127.0.0.1", PORT), handler(hub)) as server:
                server.serve_forever()
        finally:
            hub.close()
    else:
        import fcntl

        with (STATE / "desktop.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not ready():
                log = STATE / "desktop.log"
                with log.open("ab") as output:
                    child = subprocess.Popen(
                        [sys.executable, "-B", "-m", "meetwise.desktop", "serve"],
                        cwd=ROOT,
                        stdout=output,
                        stderr=output,
                        stdin=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                for _ in range(100):
                    if ready():
                        break
                    if child.poll() is not None:
                        break
                    time.sleep(0.1)
                if not ready():
                    raise SystemExit(f"启动失败，请检查端口 {PORT} 或 {log}")
        url = ORIGIN + ("/monitor" if args.page == "monitor" else "/")
        subprocess.run(["open", url], check=True)
        print("已打开 " + url)


if __name__ == "__main__":
    main()
