"""Deterministic virtual workload. One tick represents one second of model service."""

from collections import deque
from random import Random
from dataclasses import dataclass, replace
from math import ceil
from .admission import AGING_SECONDS, Ticket, select_ticket
import time
import threading

# Synthetic sizes in bytes and work units; output length introduces estimation error.
TASKS = [
    ("自习室预约", 540, 3),
    ("讨论室预约", 760, 4),
    ("设备与时间要求", 1500, 8),
    ("考试截图转文字后的排期", 4400, 18),
    ("长会议纪要排期", 6800, 24),
]


@dataclass(eq=False)
class DemoJob(Ticket):
    id: int
    task: str
    left: int


def p95(values):
    return sorted(values)[ceil(len(values) * 0.95) - 1] if values else None


class Queue:
    def __init__(self, adaptive):
        self.adaptive = adaptive
        self.waiting, self.active = [], []
        self.width, self.budget = 5, 16
        self.total_time = self.completed = 0
        self.short_wait, self.long_wait = [], []

    def tick(self, arrivals, tick):
        self.waiting.extend(replace(job) for job in arrivals)
        actions = []
        while self.waiting and len(self.active) < self.width:
            job = self.waiting[0]
            if self.adaptive:
                job, reason = select_ticket(self.waiting, tick, AGING_SECONDS)
                if len(self.waiting) > 1:
                    actions.append(dict(time=tick, reason=reason, task=job.task,
                                        id=job.id, size=job.size, wait=tick-job.arrival))
            self.waiting.remove(job)
            self.active.append(job)
            waits = self.short_wait if job.size <= 1000 else self.long_wait
            waits.append(tick - job.arrival)
        remaining = self.budget
        for _ in range(3):
            for job in self.active:
                if remaining and job.left:
                    remaining -= 1
                    job.left -= 1
        done = []
        for job in self.active:
            if not job.left:
                latency = tick - job.arrival + 1
                self.total_time += latency
                self.completed += 1
                done.append(dict(id=job.id, task=job.task, latency=latency))
        self.active = [job for job in self.active if job.left]
        return actions, done, round(100 * (self.budget - remaining) / self.budget)

    def metrics(self):
        return dict(waiting=len(self.waiting), running=len(self.active),
                    completed=self.completed,
                    short_avg=round(sum(self.short_wait)/len(self.short_wait), 2) if self.short_wait else None,
                    short_p95=p95(self.short_wait),
                    long_p95=p95(self.long_wait),
                    avg=round(self.total_time / self.completed, 2) if self.completed else None,
                    width=self.width, budget=self.budget)


class LoadDemo:
    def __init__(self):
        self.lock = threading.RLock()
        self.reset()

    def reset(self):
        self.agent, self.fixed = Queue(True), Queue(False)
        self.random = Random(5032)
        self.phase = "idle"
        self.tick = self.offered = self.gpu = 0
        self.events = deque(maxlen=80)
        self.actions = []
        self.chart = []
        self.anchor = 0

    def step(self):
        t = self.tick + 1
        count = 1 if t <= 6 else (4 if t <= 17 else (1 if t <= 27 else 0))
        arrivals = []
        for _ in range(count):
            task, size, work = self.random.choice(TASKS)
            self.offered += 1
            job = DemoJob(t, size, self.offered, task, work + self.random.randint(0, 4))
            arrivals.append(job)
            self.events.append(dict(time=t, id=job.id, task=task, state="进入队列"))
        change, done, self.gpu = self.agent.tick(arrivals, t)
        self.fixed.tick(arrivals, t)
        for j in done:
            self.events.append(
                dict(
                    time=t,
                    id=j["id"],
                    task=j["task"],
                    state=f"完成 · {j['latency']} 秒",
                )
            )
        if change:
            self.actions.extend(change)
        self.tick = t
        self.chart.append(dict(t=t, gpu=self.gpu, queue=len(self.agent.waiting)))
        if t >= 27 and self.fixed.completed == self.agent.completed == self.offered:
            self.phase = "done"

    def state(self, action=None):
        with self.lock:
            now = time.monotonic()
            while self.phase == "running" and self.tick < int(now - self.anchor):
                self.step()
            if action == "restart" or (
                action == "start" and self.phase in ("done", "idle")
            ):
                self.reset()
                self.phase = "running"
                self.anchor = now - 1
                self.step()
            elif action == "start" and self.phase == "paused":
                self.phase = "running"
                self.anchor = now - self.tick
            elif action == "pause" and self.phase == "running":
                self.phase = "paused"
            return dict(
                phase=self.phase,
                t=self.tick,
                offered=self.offered,
                gpu=self.gpu,
                agent=self.agent.metrics(),
                fixed=self.fixed.metrics(),
                events=list(reversed(self.events)),
                actions=self.actions[-5:][::-1],
                chart=self.chart.copy(),
            )


class HostCPU:
    """Sample host-wide busy time between successive OS tick counters."""

    def __init__(self):
        self.lock = threading.Lock()
        self.previous = None
        self.percent = None
        self.last = -1

    @staticmethod
    def counters():
        import sys

        if sys.platform == "darwin":
            import ctypes as c

            lib = c.CDLL("/usr/lib/libSystem.B.dylib")
            ticks = (c.c_uint * 4)()
            count = c.c_uint(4)
            if lib.host_statistics(lib.mach_host_self(), 3, ticks, c.byref(count)) != 0:
                return None
            return sum(ticks), ticks[2]
        if sys.platform.startswith("linux"):
            from pathlib import Path

            ticks = list(
                map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9])
            )
            return sum(ticks), ticks[3] + ticks[4]
        return None

    def sample(self):
        with self.lock:
            now = time.monotonic()
            if now - self.last < 0.8:
                return self.percent
            self.last = now
            current = self.counters()
            if current and self.previous:
                total = current[0] - self.previous[0]
                if total > 0:
                    self.percent = round(
                        max(
                            0,
                            min(
                                100, 100 * (1 - (current[1] - self.previous[1]) / total)
                            ),
                        ),
                        1,
                    )
            self.previous = current
            return self.percent
