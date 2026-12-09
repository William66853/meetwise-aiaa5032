"""Exercise the real JSON HTTP entry point and its configured inference provider."""

import argparse
import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

from meetwise.conversation import Coordinator
from meetwise.inference import InferenceAgent
from meetwise.language import mock_backend
from meetwise.web import build_handler


def check(path):
    agent = InferenceAgent.from_env(mock_backend)
    server = ThreadingHTTPServer(("127.0.0.1", 0), build_handler(Coordinator(agent)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        payload = {
            "text": "Schedule a 30-minute meeting with Chen tomorrow from 09:00 to 10:00 for four people.",
            "explain": False,
        }
        req = Request(
            f"http://127.0.0.1:{server.server_port}/api/chat",
            json.dumps(payload).encode(),
            {"Content-Type": "application/json"},
        )
        with urlopen(req, timeout=100) as response:
            result = json.load(response)
        path.write_text(json.dumps(result, indent=2) + "\n")
        assert result["status"] == "feasible" and any(
            r.get("backend") == agent.mode for r in result["trace"]
        )
        assert result["scheduling"]["candidates"]
    finally:
        server.shutdown()
        server.server_close()
        agent.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    check(p.parse_args().out)
