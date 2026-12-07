"""Simulated gateway (plan/02): forwards attempts, drops already-expired ones, stops waiting
at the attempt deadline (no timeout response), discards and counts late backend responses."""

from common.protocol import Request
from simulator.engine import Engine

COUNTERS = ("received_original", "received_retry", "forwarded_original", "forwarded_retry",
            "dropped_expired_original", "dropped_expired_retry", "late_responses_discarded")


class Gateway:
    def __init__(self, engine: Engine, seconds: int) -> None:
        self.engine = engine
        self.forward = None  # set by the run: backend.arrive(request)
        self.respond = None  # set by the run: client.on_response(request, status)
        self.waiting: dict[tuple[int, int], Request] = {}
        self.counts = {name: [0] * seconds for name in COUNTERS}
        self.rows: list[dict] = []

    def receive(self, request: Request) -> None:
        second = int(self.engine.now)
        kind = "original" if request.attempt == 0 else "retry"
        self.counts[f"received_{kind}"][second] += 1
        if self.engine.now >= request.deadline_ts:
            self.counts[f"dropped_expired_{kind}"][second] += 1
            return
        self.counts[f"forwarded_{kind}"][second] += 1
        key = (request.id, request.attempt)
        self.waiting[key] = request
        self.engine.at(request.deadline_ts, self._stop_waiting, key)
        self.forward(request)

    def _stop_waiting(self, key: tuple[int, int]) -> None:
        self.waiting.pop(key, None)

    def on_backend_response(self, request: Request, status: str) -> None:
        waited_for = self.waiting.pop((request.id, request.attempt), None)
        if waited_for is None or self.engine.now >= request.deadline_ts:
            self.counts["late_responses_discarded"][int(self.engine.now)] += 1
            return
        self.respond(request, status)

    def sample(self, t: int) -> None:
        """Row for second t; in_flight is the state at the end of the second."""
        self.rows.append({"t": t, **{name: self.counts[name][t] for name in COUNTERS},
                          "in_flight": len(self.waiting)})
