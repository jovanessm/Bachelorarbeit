"""Shared helpers for the testbed servers: control port and per-second logging.

Control commands are JSON lines, e.g. {"cmd": "start"} or
{"cmd": "slowdown", "factor": 2, "duration_s": 20}. Each gets a JSON reply.
"""

import asyncio
import json
import time
from collections.abc import Callable


class PerSecondLog:
    """After start(), calls sample() once per second; rows get t = 0, 1, 2, …

    sample() returns the row for the second that just ended (counters since the
    previous call, snapshots at the end of the second).
    """

    def __init__(self, sample: Callable[[], dict]):
        self.sample = sample
        self.rows: list[dict] = []
        self._task: asyncio.Task | None = None

    def start(self, at: float | None = None) -> None:
        """Start sampling now, or at wall-clock time `at` (the shared start of a run)."""
        self.stop()
        self.rows = []
        self._task = asyncio.create_task(self._run(at))

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None

    async def _run(self, at: float | None) -> None:
        loop = asyncio.get_running_loop()
        if at is not None:
            await asyncio.sleep(max(0.0, at - time.time()))
        t0 = loop.time()
        self.sample()  # discard counts from before the start
        t = 0
        while True:
            t += 1
            await asyncio.sleep(max(0.0, t0 + t - loop.time()))
            self.rows.append({"t": t - 1, **self.sample()})


async def serve_control(host: str, port: int, handlers: dict[str, Callable[..., object]]):
    """Start the control server; handlers get the command's other fields as arguments."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        async for line in reader:
            command = json.loads(line)
            name = command.pop("cmd")
            try:
                result = handlers[name](**command)
                reply = {"ok": True, "result": result}
            except Exception as error:  # report back instead of crashing the server
                reply = {"ok": False, "error": f"{type(error).__name__}: {error}"}
            writer.write((json.dumps(reply) + "\n").encode())
        writer.close()

    return await asyncio.start_server(handle, host, port)


async def send_control(host: str, port: int, cmd: str, **args) -> object:
    """Send one control command and return its result; raises if it failed."""
    reader, writer = await asyncio.open_connection(host, port)
    writer.write((json.dumps({"cmd": cmd, **args}) + "\n").encode())
    reply = json.loads(await reader.readline())
    writer.close()
    if not reply["ok"]:
        raise RuntimeError(reply["error"])
    return reply["result"]
