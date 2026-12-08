"""Simulated backend (plan/02): FIFO queue, c workers, fixed service time (×k when the
service starts during the slowdown), 1% errors after the normal service time, stale work kept.
With deadline drop (step 10), a worker drops a request it cannot finish in time."""

from collections import deque

import numpy as np

from common.protocol import Request
from common.scenario import Scenario
from simulator.engine import Engine

DEADLINE_DROP_CONFIGS = ("deadline_drop", "budget_deadline_drop")


def cannot_finish_in_time(now: float, nominal_service_s: float, deadline_ts: float) -> bool:
    """Deadline drop rule (plan/04): drop if now + S_nominal >= attempt deadline."""
    return now + nominal_service_s >= deadline_ts


class Backend:
    def __init__(self, engine: Engine, scenario: Scenario, errors: np.random.Generator, seconds: int,
                 service_s: float) -> None:
        self.engine = engine
        self.scenario = scenario
        self.errors = errors
        self.respond = None  # set by the run: gateway.on_backend_response(request, status)
        self.queue: deque[Request] = deque()
        self.busy = 0
        self.service_s = service_s  # S_eff = c ÷ μ (step 11); ×k during the slowdown
        self.deadline_drop = scenario.config in DEADLINE_DROP_CONFIGS
        self.nominal_service_s = scenario.nominal_service_ms / 1000
        self.slowdown = None
        if scenario.kind == "trigger":
            self.slowdown = (scenario.trigger_at_s, scenario.trigger_at_s + scenario.slowdown_s)
        self.arrivals = [0] * seconds
        self.completed = [0] * seconds
        self.completed_after_deadline = [0] * seconds
        self.dropped_deadline = [0] * seconds
        self.expired_work_s = [0.0] * seconds
        self.rows: list[dict] = []

    def slowdown_active(self, time: float) -> bool:
        return self.slowdown is not None and self.slowdown[0] <= time < self.slowdown[1]

    def slowdown_before(self, time: float) -> bool:
        """Slowdown active just before `time` (snapshots take the state before events at that instant)."""
        return self.slowdown is not None and self.slowdown[0] < time <= self.slowdown[1]

    def arrive(self, request: Request) -> None:
        self.arrivals[int(self.engine.now)] += 1
        self.queue.append(request)
        self._start_work()

    def _start_work(self) -> None:
        """Free workers take requests in arrival order. A dropped request costs no time and gets
        no response (the client times out); the worker takes the next one at once."""
        while self.busy < self.scenario.workers and self.queue:
            request = self.queue.popleft()
            if self.deadline_drop and cannot_finish_in_time(self.engine.now, self.nominal_service_s,
                                                            request.deadline_ts):
                self.dropped_deadline[int(self.engine.now)] += 1
                continue
            self.busy += 1
            factor = self.scenario.slowdown_factor if self.slowdown_active(self.engine.now) else 1
            service_s = self.service_s * factor
            status = "error" if self.errors.random() < self.scenario.error_rate else "ok"
            self.engine.at(self.engine.now + service_s, self._finish, request, service_s, status)

    def _finish(self, request: Request, service_s: float, status: str) -> None:
        second = int(self.engine.now)
        self.busy -= 1
        self.completed[second] += 1
        if self.engine.now >= request.deadline_ts:  # finished too late: wasted work
            self.completed_after_deadline[second] += 1
            self.expired_work_s[second] += service_s
        self.respond(request, status)
        self._start_work()

    def sample(self, t: int) -> None:
        """Row for second t; queue, N, busy workers and trigger are the state at the end of the second."""
        self.rows.append({
            "t": t, "queue_length": len(self.queue), "in_system": len(self.queue) + self.busy,
            "arrivals": self.arrivals[t], "completed": self.completed[t],
            "completed_after_deadline": self.completed_after_deadline[t],
            "dropped_deadline": self.dropped_deadline[t],
            "busy_workers": self.busy, "expired_work_s": round(self.expired_work_s[t], 6),
            "trigger_on": int(self.slowdown_before(t + 1)),
        })
