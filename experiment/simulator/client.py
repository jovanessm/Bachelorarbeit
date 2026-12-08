"""Simulated load generator (plan/02, step 4 rules): open-loop Poisson originals, timeout T per
attempt, retries on timeout and error (R = 3) with exponential backoff and full jitter, starting
at the moment of failure, fresh deadline per retry; one row per attempt. With the retry budget
(step 9), a retry needs a token from the bucket."""

from fractions import Fraction

import numpy as np

from common.protocol import Request
from common.scenario import Scenario
from simulator.engine import Engine

COUNTERS = ("intended_rate", "actual_rate", "attempts_original", "attempts_retry", "retries_scheduled",
            "retries_denied_budget")


class RetryBudget:
    """Token bucket (plan/02, step 9): starts full with C tokens, +b per original sent (never above C),
    a retry takes 1 token if at least 1 is there. Exact fractions from the text form (0.2 -> 1/5)."""

    def __init__(self, ratio: float, capacity: float) -> None:
        self.ratio = Fraction(str(ratio))
        self.capacity = Fraction(str(capacity))
        self.tokens = self.capacity

    def add_original(self) -> None:
        self.tokens = min(self.capacity, self.tokens + self.ratio)

    def take_retry(self) -> bool:
        if self.tokens < 1:
            return False
        self.tokens -= 1
        return True


class Client:
    def __init__(self, engine: Engine, scenario: Scenario, run_id: str, arrivals: np.random.Generator,
                 jitter: np.random.Generator, rate: float, window_end: float, seconds: int) -> None:
        self.engine = engine
        self.scenario = scenario
        self.run_id = run_id
        self.arrivals = arrivals
        self.jitter = jitter
        self.rate = rate
        self.window_end = window_end
        self.retries = scenario.config != "no_retry"
        self.budget = None
        if scenario.config in ("budget", "budget_deadline_drop"):
            self.budget = RetryBudget(scenario.budget_ratio, scenario.budget_capacity)
        self.send_to = None  # set by the run: gateway.receive(request)
        self.next_id = 0
        self.attempts: list[dict] = []  # client_attempts rows, in send order
        self.open: dict[tuple[int, int], dict] = {}  # attempts sent, outcome not yet known
        self.counts = {name: [0] * seconds for name in COUNTERS}
        self.rows: list[dict] = []

    def schedule_originals(self) -> None:
        """Poisson schedule of originals from t = 0 up to the end of the window (open loop)."""
        time = self.arrivals.exponential(1 / self.rate)
        while time < self.window_end:
            self.counts["intended_rate"][int(time)] += 1
            self.engine.at(time, self.send_original)
            time += self.arrivals.exponential(1 / self.rate)

    def send_original(self) -> None:
        self.counts["actual_rate"][int(self.engine.now)] += 1
        if self.budget is not None:
            self.budget.add_original()
        request_id = self.next_id
        self.next_id += 1
        self._send(request_id, 0)

    def _send(self, request_id: int, attempt: int) -> None:
        now = self.engine.now
        deadline = now + self.scenario.timeout_s
        self.counts["attempts_original" if attempt == 0 else "attempts_retry"][int(now)] += 1
        row = {"run_id": self.run_id, "request_id": request_id, "attempt": attempt, "send_ts": now,
               "deadline_ts": deadline, "end_ts": None, "outcome": None, "latency_ms": None}
        self.attempts.append(row)
        self.open[(request_id, attempt)] = row
        self.engine.at(deadline, self._timeout, (request_id, attempt))
        self.send_to(Request(id=request_id, attempt=attempt, send_ts=now, deadline_ts=deadline))

    def on_response(self, request: Request, status: str) -> None:
        key = (request.id, request.attempt)
        row = self.open.get(key)
        if row is None or self.engine.now >= row["deadline_ts"]:
            return  # too late: the attempt counts as timeout at its deadline
        del self.open[key]
        row.update(end_ts=self.engine.now, outcome=status,
                   latency_ms=(self.engine.now - row["send_ts"]) * 1000)
        if status == "error":
            self._retry(row)

    def _timeout(self, key: tuple[int, int]) -> None:
        row = self.open.pop(key, None)
        if row is None:
            return
        self._mark_timeout(row)
        self._retry(row)

    def _mark_timeout(self, row: dict) -> None:
        row.update(end_ts=row["deadline_ts"], outcome="timeout", latency_ms=self.scenario.timeout_s * 1000)

    def _retry(self, row: dict) -> None:
        """Retry the failed attempt after a random wait in [0, backoff] from now. With the budget, the
        token is taken now; a denied retry ends the request (its last outcome stays)."""
        attempt = row["attempt"]
        if not self.retries or attempt == self.scenario.max_retries:
            return
        if self.budget is not None and not self.budget.take_retry():
            self.counts["retries_denied_budget"][int(self.engine.now)] += 1
            return
        self.counts["retries_scheduled"][int(self.engine.now)] += 1
        wait = self.jitter.uniform(0, self.scenario.backoff_ms[attempt] / 1000)
        self.engine.at(self.engine.now + wait, self._send, row["request_id"], attempt + 1)

    def finish(self) -> None:
        """Run end: attempts still open are written as timeout."""
        for row in self.open.values():
            self._mark_timeout(row)
        self.open.clear()

    def sample(self, t: int) -> None:
        """Row for second t; in_flight is the state at the end of the second. No send lag in the simulator."""
        lag = 0.0 if self.counts["intended_rate"][t] > 0 else ""
        tokens = "" if self.budget is None else round(float(self.budget.tokens), 3)
        self.rows.append({"t": t, **{name: self.counts[name][t] for name in COUNTERS},
                          "budget_tokens": tokens, "in_flight": len(self.open),
                          "send_lag_p99_ms": lag, "send_lag_max_ms": lag})
