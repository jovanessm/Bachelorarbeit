"""Gateway: forwards attempts to the backend.

- Drops attempts that are already expired on arrival (no response).
- Waits for a backend answer at most until the attempt deadline, then forgets
  the attempt (no timeout response: only the client decides timeouts).
- Late backend answers are discarded and counted.
"""

import asyncio
import os
import time
from collections import Counter
from pathlib import Path

from common.logs import write_table
from common.protocol import decode_request, decode_response
from testbed.control import PerSecondLog, serve_control


class Gateway:
    def __init__(self, backend_host: str, backend_port: int, connections: int = 4):
        self.backend_host = backend_host
        self.backend_port = backend_port
        self.connections = connections
        self.backend_writers: list[asyncio.StreamWriter] = []
        self.next_connection = 0
        self.pending: dict[tuple[int, int], asyncio.StreamWriter] = {}  # (id, attempt) → client
        self.counts: Counter = Counter()
        self.log = PerSecondLog(self.sample)

    async def connect_backend(self, retry_s: float = 10.0) -> None:
        """Open the persistent connections to the backend (retries while it starts)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + retry_s
        while True:
            try:
                streams = [await asyncio.open_connection(self.backend_host, self.backend_port)
                           for _ in range(self.connections)]
                break
            except OSError:
                if loop.time() > deadline:
                    raise
                await asyncio.sleep(0.2)
        self.backend_writers = [writer for _, writer in streams]
        for reader, _ in streams:
            asyncio.create_task(self.read_backend(reader))

    async def handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        loop = asyncio.get_running_loop()
        async for line in reader:
            request = decode_request(line)
            kind = "retry" if request.attempt > 0 else "original"
            self.counts[f"received_{kind}"] += 1
            remaining_s = request.deadline_ts - time.time()
            if remaining_s <= 0:
                self.counts[f"dropped_expired_{kind}"] += 1
                continue
            key = (request.id, request.attempt)
            self.pending[key] = writer
            loop.call_later(remaining_s, self.pending.pop, key, None)  # stop waiting at the deadline
            self.backend_writers[self.next_connection % self.connections].write(line)
            self.next_connection += 1
            self.counts[f"forwarded_{kind}"] += 1

    async def read_backend(self, reader: asyncio.StreamReader) -> None:
        async for line in reader:
            response = decode_response(line)
            client = self.pending.pop((response.id, response.attempt), None)
            if client is None:
                self.counts["late_responses_discarded"] += 1
            elif not client.is_closing():
                client.write(line)

    def sample(self) -> dict:
        row = {name: self.counts[name] for name in (
            "received_original", "received_retry", "forwarded_original", "forwarded_retry",
            "dropped_expired_original", "dropped_expired_retry", "late_responses_discarded",
        )}
        row["in_flight"] = len(self.pending)
        self.counts.clear()
        return row

    def stop_and_write(self, data_dir: Path, run_id: str) -> str:
        self.log.stop()
        run_dir = data_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        return str(write_table(run_dir, "gateway_per_second", self.log.rows))

    async def serve(self, host: str, port: int, control_port: int, data_dir: Path) -> None:
        await self.connect_backend()
        server = await asyncio.start_server(self.handle_client, host, port, backlog=1024)
        control = await serve_control(host, control_port, {
            "start": self.log.start,
            "stop": lambda run_id: self.stop_and_write(data_dir, run_id),
        })
        async with server, control:
            await asyncio.gather(server.serve_forever(), control.serve_forever())


if __name__ == "__main__":
    env = os.environ.get
    gateway = Gateway(env("BACKEND_HOST", "127.0.0.1"), int(env("BACKEND_PORT", "9100")))
    asyncio.run(gateway.serve(
        env("HOST", "127.0.0.1"), int(env("PORT", "9000")), int(env("CONTROL_PORT", "9001")),
        Path(env("DATA_DIR", "data")),
    ))
