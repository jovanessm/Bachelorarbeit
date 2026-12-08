"""Backend: one FIFO queue, a fixed number of workers, service time via asyncio.sleep.

Capacity = workers / service time (4 / 40 ms = 100 req/s). Stale work is kept:
requests whose client has already given up are still processed, unless deadline
drop is on (step 10): then a worker drops a request it takes if it cannot finish
in time (now + nominal S ≥ deadline), at no cost and without a response. Configured by
environment variables (one container per run).
"""

import asyncio
import os
import random
import time
from pathlib import Path

from common.logs import write_table
from common.protocol import Response, decode_request, encode
from testbed.control import PerSecondLog, serve_control


def should_drop(now: float, nominal_s: float, deadline_ts: float) -> bool:
    """Deadline drop rule (plan/04): drop if the request cannot finish before its deadline."""
    return now + nominal_s >= deadline_ts


class Backend:
    def __init__(self, workers: int = 4, service_ms: float = 40, error_rate: float = 0.01, seed: int = 0,
                 deadline_drop: bool = False, nominal_service_ms: float = 40):
        self.workers = workers
        self.service_s = service_ms / 1000
        self.deadline_drop = deadline_drop
        self.nominal_s = nominal_service_ms / 1000
        self.error_rate = error_rate
        self.rng = random.Random(seed)
        self.queue: asyncio.Queue = asyncio.Queue()
        self.factor = 1.0  # slowdown factor k while the trigger is on
        self.busy = 0
        self._reset_counters()
        self.log = PerSecondLog(self.sample)

    def _reset_counters(self) -> None:
        self.arrivals = 0
        self.completed = 0
        self.completed_after_deadline = 0
        self.dropped_deadline = 0
        self.expired_work_s = 0.0

    async def handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        async for line in reader:
            self.arrivals += 1
            self.queue.put_nowait((decode_request(line), writer))

    async def worker(self) -> None:
        while True:
            request, writer = await self.queue.get()
            if self.deadline_drop and should_drop(time.time(), self.nominal_s, request.deadline_ts):
                self.dropped_deadline += 1  # no service time, no response, no error draw
                await asyncio.sleep(0)  # let other tasks run while a large backlog is dropped
                continue
            self.busy += 1
            service_s = self.service_s * self.factor
            await asyncio.sleep(service_s)
            status = "error" if self.rng.random() < self.error_rate else "ok"
            self.completed += 1
            if time.time() >= request.deadline_ts:  # at or after the deadline: the client counts it as timeout
                self.completed_after_deadline += 1
                self.expired_work_s += service_s
            self.busy -= 1
            if not writer.is_closing():
                writer.write(encode(Response(request.id, request.attempt, status)))

    def slowdown(self, factor: float, duration_s: float) -> None:
        self.factor = factor
        asyncio.get_running_loop().call_later(duration_s, self._end_slowdown)

    def _end_slowdown(self) -> None:
        self.factor = 1.0

    def sample(self) -> dict:
        row = {
            "queue_length": self.queue.qsize(),
            "in_system": self.queue.qsize() + self.busy,
            "arrivals": self.arrivals,
            "completed": self.completed,
            "completed_after_deadline": self.completed_after_deadline,
            "dropped_deadline": self.dropped_deadline,
            "busy_workers": self.busy,
            "expired_work_s": round(self.expired_work_s, 6),
            "trigger_on": int(self.factor != 1.0),
        }
        self._reset_counters()
        return row

    def stop_and_write(self, data_dir: Path, run_id: str) -> str:
        self.log.stop()
        run_dir = data_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        return str(write_table(run_dir, "backend_per_second", self.log.rows))

    async def serve(self, host: str, port: int, control_port: int, data_dir: Path) -> None:
        for _ in range(self.workers):
            asyncio.create_task(self.worker())
        server = await asyncio.start_server(self.handle_client, host, port, backlog=1024)
        control = await serve_control(host, control_port, {
            "start": self.log.start,
            "slowdown": self.slowdown,
            "stop": lambda run_id: self.stop_and_write(data_dir, run_id),
        })
        async with server, control:
            await asyncio.gather(server.serve_forever(), control.serve_forever())


if __name__ == "__main__":
    env = os.environ.get
    backend = Backend(
        workers=int(env("WORKERS", "4")),
        service_ms=float(env("SERVICE_MS", "40")),
        error_rate=float(env("ERROR_RATE", "0.01")),
        seed=int(env("SEED", "0")),
        deadline_drop=env("DEADLINE_DROP", "0") == "1",
        nominal_service_ms=float(env("NOMINAL_SERVICE_MS", "40")),
    )
    asyncio.run(backend.serve(
        env("HOST", "127.0.0.1"), int(env("PORT", "9100")), int(env("CONTROL_PORT", "9101")),
        Path(env("DATA_DIR", "data")),
    ))
