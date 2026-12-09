"""Agent C observes application operations and isolates failing dependencies."""

import os
import shutil
import subprocess
import threading
import time
from collections import Counter, deque
from contextlib import contextmanager
from urllib.request import urlopen


from .admission import InferenceQueue


class Operations:
    def __init__(self):
        self.lock = threading.RLock()
        self.model_queues = {
            backend: InferenceQueue(slots=int(os.getenv("MEETWISE_INTENT_SLOTS", "5")),
                                    policy=os.getenv("MEETWISE_INTENT_POLICY", "aged_shortest"))
            for backend in ("model-api", "local-vllm")
        }
        self.active = Counter()
        self.backend_active = Counter()
        self.limits = {}
        self.fast = Counter()
        self.peak_active = 0
        self.failures = Counter()
        self.open_until = {}
        self.probing = set()
        self.users = {}
        self.events = deque(maxlen=200)
        self.history = deque(maxlen=120)
        self.last_sample = 0
        self.last_cpu = time.process_time()
        self.last_wall = time.monotonic()
        self.device = {}

    def visit(self, user):
        with self.lock:
            self.users[user] = time.time()

    @contextmanager
    def intent_call(self, backend, input_size):
        queue = self.model_queues.get(backend)
        if queue is None:
            with self.call("A · 意图与日历", backend):
                yield 0.0
            return
        with queue.admit(input_size) as (reason, wait_ms):
            self.record("C · " + reason, backend, f"输入 {input_size} 字节 · 排队", round(wait_ms, 2))
            with self.call("A · 意图与日历", backend, scheduled=True):
                yield wait_ms

    @contextmanager
    def call(self, operation, backend, scheduled=False):
        start = time.monotonic()
        protected = backend in {
            "vision-api",
            "model-api",
            "asr-api",
            "local-vllm",
            "local-asr",
            "local-ocr",
        }
        with self.lock:
            if protected:
                ceiling = self.limits.setdefault(
                    backend, self.model_queues[backend].slots if scheduled else
                    (2 if backend in {"local-asr", "local-ocr"} else 12)
                )
                if not scheduled and self.backend_active[backend] >= ceiling:
                    self.record(operation, backend, "capacity_busy", 0)
                    raise ValueError("该服务已达到当前并发上限，请稍后重试")
                until = self.open_until.get(backend)
                if until and (until > start or backend in self.probing):
                    self.record(operation, backend, "circuit_open", 0)
                    raise ValueError(f"{backend} 正在恢复，请稍后重试")
                if until:
                    self.probing.add(backend)
            self.active[operation] += 1
            self.backend_active[backend] += 1
            self.peak_active = max(self.peak_active, sum(self.active.values()))
        outcome = "ok"
        try:
            yield
        except Exception as exc:
            outcome = type(exc).__name__
            raise
        finally:
            with self.lock:
                self.active[operation] -= 1
                self.backend_active[backend] -= 1
                self.record(
                    operation,
                    backend,
                    outcome,
                    round(1000 * (time.monotonic() - start)),
                )
                if protected:
                    self.probing.discard(backend)
                    duration = time.monotonic() - start
                    old = self.limits[backend]
                    maximum = 2 if backend in {"local-asr", "local-ocr"} else 12
                    if scheduled:
                        self.limits[backend] = self.model_queues[backend].slots
                    elif outcome != "ok" or duration > 8:
                        self.limits[backend] = max(1, old // 2)
                        self.fast[backend] = 0
                    elif duration < 2:
                        self.fast[backend] += 1
                        if self.fast[backend] >= 4:
                            self.limits[backend] = min(maximum, old + 1)
                            self.fast[backend] = 0
                    if old != self.limits[backend]:
                        self.record(
                            "C · 并发上限 "
                            + str(old)
                            + " → "
                            + str(self.limits[backend]),
                            backend,
                            "adjusted",
                            0,
                        )
                    if outcome == "ok":
                        self.failures[backend] = 0
                        if self.open_until.pop(backend, None):
                            self.record("C · 恢复接入", backend, "ok", 0)
                    else:
                        self.failures[backend] += 1
                        if self.failures[backend] >= 2:
                            self.open_until[backend] = time.monotonic() + 15
                            self.record(
                                "C · 连续故障，暂停 15 秒后探测", backend, "isolated", 0
                            )

    def record(self, operation, backend, outcome, ms):
        with self.lock:
            self.events.append(
                dict(
                    at=time.time(),
                    operation=operation,
                    backend=backend,
                    outcome=outcome,
                    ms=ms,
                )
            )

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            sample = now - self.last_sample >= 4
            if sample:
                self.last_sample = now
        if sample:
            cpu = time.process_time()
            device = {
                "process_cpu": round(
                    100 * (cpu - self.last_cpu) / max(0.001, now - self.last_wall),
                    1,
                ),
                "load1": round(os.getloadavg()[0], 2)
                if hasattr(os, "getloadavg")
                else None,
            }
            self.last_cpu, self.last_wall = cpu, now
            if shutil.which("nvidia-smi"):
                try:
                    line = subprocess.check_output(
                        [
                            "nvidia-smi",
                            "--query-gpu=utilization.gpu,memory.used,memory.total",
                            "--format=csv,noheader,nounits",
                        ],
                        timeout=1,
                        text=True,
                    ).splitlines()[0]
                    (
                        device["gpu"],
                        device["vram"],
                        device["vram_total"],
                    ) = map(int, line.split(","))
                except (
                    ValueError,
                    OSError,
                    subprocess.SubprocessError,
                    IndexError,
                ):
                    pass
            url = os.getenv("MEETWISE_METRICS_URL")
            if url:
                try:
                    with urlopen(url, timeout=0.6) as r:
                        lines = r.read(1000000).decode().splitlines()
                    for key, metric in [
                        ("waiting", "vllm:num_requests_waiting"),
                        ("running", "vllm:num_requests_running"),
                    ]:
                        vals = [
                            float(x.split()[-1])
                            for x in lines
                            if x.split("{")[0] == metric or x.startswith(metric + " ")
                        ]
                        if vals:
                            device[key] = sum(vals)
                except (ValueError, OSError):
                    pass
            with self.lock:
                self.device = device
                self.history.append(
                    dict(
                        at=time.time(), active=sum(self.active.values()), **self.device
                    )
                )
        with self.lock:
            return dict(
                device=self.device.copy(),
                limits=self.limits.copy(),
                peak=self.peak_active,
                active=sum(self.active.values()),
                users=sum(time.time() - t < 300 for t in self.users.values()),
                events=list(self.events)[::-1],
                history=list(self.history),
                circuits={
                    k: max(0, round(v - now)) for k, v in self.open_until.items()
                },
            )

    def drill(self):
        # Use an isolated controller to exercise real failure and recovery logic.
        trial = Operations()
        for _ in range(3):
            try:
                with trial.call("探测", "local-vllm"):
                    raise TimeoutError()
            except (TimeoutError, ValueError):
                pass
        trial.open_until["local-vllm"] = time.monotonic() - 0.01
        with trial.call("恢复探测", "local-vllm"):
            pass
        with self.lock:
            for e in trial.events:
                self.record(
                    "演练 · " + e["operation"], e["backend"], e["outcome"], e["ms"]
                )
        return list(trial.events)


def diagnose(ops, router):
    """Probe a fixed endpoint, inspect observations and optionally ask Qwen to select evidence."""
    import json
    from .inference import PROMPTS

    metrics = ops.snapshot()
    facts = []
    if router.mode == "local":
        try:
            url = (
                os.getenv("MEETWISE_LOCAL_URL", "http://127.0.0.1:8190/v1").rstrip("/")
                + "/models"
            )
            with (
                ops.call("C · 模型健康探测", "local-vllm"),
                urlopen(url, timeout=2) as r,
            ):
                if not json.load(r).get("data"):
                    raise ValueError("empty model list")
            facts.append("本地模型列表探测成功")
        except Exception:
            facts.append("本地模型探测失败，请检查进程或转发端口")
    else:
        facts.append("本机运行日历规则。GPU 推理端点尚未启用")
    for name in ["tesseract", "ffmpeg", "whisper-cli"]:
        facts.append(name + (" 可执行" if shutil.which(name) else " 未安装"))
    if metrics["circuits"]:
        facts.append("服务正在隔离或等待恢复探测：" + ", ".join(metrics["circuits"]))
    if metrics["device"].get("waiting", 0) > 0:
        facts.append("vLLM 有请求排队，可推迟非必要解释请求")
    selected = None
    if router.mode == "local" and facts[0] == "本地模型列表探测成功":
        PROMPTS["ops_diagnosis"] = (
            'Select the most important observed health evidence index. Return {"index":0}. Do not invent incidents or shell commands.'
        )

        def check(out):
            index = out.get("index")
            if type(index) is not int or not 0 <= index < len(facts):
                raise ValueError("invalid evidence")
            return index

        try:
            with ops.call("C · 诊断证据选择", "local-vllm"):
                selected, _ = router.call(
                    "ops_diagnosis", {"observations": facts}, check, tokens=64
                )
        except Exception:
            facts.append("模型诊断未完成，保留探测结果")
    ops.record("C · 运行健康检查", "probe", "completed", 0)
    return dict(facts=facts, priority=selected)
