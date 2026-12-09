"""Non-preemptive admission for Agent A's shared text-inference endpoint."""

import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass


AGING_SECONDS = 8


@dataclass(eq=False)
class Ticket:
    arrival: float
    size: int


def select_ticket(waiting, now, max_age):
    """Queue order breaks all ties. Aging protects long inputs during a burst."""
    oldest = waiting[0]
    if now - oldest.arrival >= max_age:
        return oldest, "久等优先"
    selected = min(waiting, key=lambda job: job.size)
    return selected, "短输入优先" if selected is not oldest else "按序接入"


class InferenceQueue:
    def __init__(self, slots=5, max_waiting=100, max_age=AGING_SECONDS, policy="aged_shortest"):
        if policy not in {"aged_shortest", "fifo"} or slots < 1:
            raise ValueError("无效推理接入策略或槽位数")
        self.policy = policy
        self.slots = slots
        self.max_waiting = max_waiting
        self.max_age = max_age
        self.condition = threading.Condition()
        self.waiting = []
        self.active = 0

    @contextmanager
    def admit(self, size, timeout=45):
        ticket = Ticket(time.monotonic(), size)
        deadline = ticket.arrival + timeout
        with self.condition:
            if len(self.waiting) >= self.max_waiting:
                raise ValueError("推理队列已满，请稍后重试")
            self.waiting.append(ticket)
            self.condition.notify_all()
            try:
                while True:
                    now = time.monotonic()
                    if now >= deadline:
                        raise ValueError("等待推理超时，请重试")
                    if self.active < self.slots:
                        selected, reason = (self.waiting[0], "按序接入")
                        if self.policy == "aged_shortest":
                            selected, reason = select_ticket(self.waiting, now, self.max_age)
                        if selected is ticket:
                            self.active += 1
                            break
                    self.condition.wait(deadline - now)
            finally:
                self.waiting.remove(ticket)
                self.condition.notify_all()
        try:
            yield reason, (now - ticket.arrival) * 1000
        finally:
            with self.condition:
                self.active -= 1
                self.condition.notify_all()
