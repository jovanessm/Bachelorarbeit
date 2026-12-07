"""Discrete-event engine: a heap of timed events and a simulated clock (no wall-clock time)."""

import heapq
from collections.abc import Callable

SAMPLE = 0  # per-second samplers run before other events at the same time
NORMAL = 1


class Engine:
    def __init__(self) -> None:
        self.now = 0.0
        self._events: list = []
        self._count = 0  # insertion order breaks remaining ties

    def at(self, time: float, action: Callable, *args, priority: int = NORMAL) -> None:
        """Schedule action(*args) at the given simulated time."""
        if time < self.now:
            raise ValueError(f"event at {time} lies before now = {self.now}")
        heapq.heappush(self._events, (time, priority, self._count, action, args))
        self._count += 1

    def run(self, until: float) -> None:
        """Process every event with time < until in time order, then set the clock to until."""
        while self._events and self._events[0][0] < until:
            time, _, _, action, args = heapq.heappop(self._events)
            self.now = time
            action(*args)
        self.now = until
