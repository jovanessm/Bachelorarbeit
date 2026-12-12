"""Step 6: shared run start and run_one helpers."""

import asyncio
import time

import numpy as np
import pandas as pd

from common.protocol import Response, decode_request, encode
from common.scenario import Scenario
from runner.run_one import drain_time, failed_dir, server_env
from testbed.control import PerSecondLog
from testbed.generator import run_generator

SCENARIO = Scenario(scenario_id="baseline_trigger_rho80_d20_s01", kind="trigger", config="baseline",
                    seed=1, rho=0.8, slowdown_s=20)


# The checks below do not depend on how fast the machine is: the operating system may run a task
# late, but never early. So they test "never before the shared start" and "every component counts
# from the same zero", not "within x ms of the planned moment" (that failed now and then on busy machines).
EARLY_S = 0.001  # clock reading granularity; nothing may happen earlier than this before its moment
MAX_LATE_S = 0.25  # sanity bound only: catches a wrong start (e.g. starting at once), not slowness


def test_per_second_log_starts_at_the_shared_moment():
    calls = []

    async def scenario():
        log = PerSecondLog(lambda: calls.append(time.time()) or {})
        at = time.time() + 0.3
        log.start(at=at)
        await asyncio.sleep(1.6)
        log.stop()
        return at

    at = asyncio.run(scenario())
    t0, end_of_row0 = calls[0], calls[1]  # first (discarded) sample = t0; second ends row t = 0
    assert at - EARLY_S <= t0 < at + MAX_LATE_S  # waits for the shared start, does not start at once
    assert end_of_row0 >= t0 + 1 - EARLY_S  # a row is never shorter than one second


def test_generator_counts_from_the_shared_start():
    sent_wall = {}

    async def handle(reader, writer):
        async for line in reader:
            request = decode_request(line)
            sent_wall[request.id] = request.send_ts  # wall-clock send time in the message
            writer.write(encode(Response(request.id, request.attempt, "ok")))
        writer.close()

    schedule = np.array([0.1, 0.2])

    async def scenario():
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        at = time.time() + 0.4
        async with server:
            log = await run_generator("127.0.0.1", port, schedule, np.random.default_rng(0),
                                      duration_s=0.3, timeout_s=1.0, backoff_ms=(100, 200, 400), retries=False,
                                      grace_s=0.2, start_at=at)
        return at, log

    at, log = asyncio.run(scenario())
    for row in log.attempts:
        planned_wall = at + schedule[row["request_id"]]
        wall = sent_wall[row["request_id"]]
        assert wall >= planned_wall - EARLY_S  # never sent before its moment
        assert wall < planned_wall + MAX_LATE_S  # counted from the shared start, not from "now"
        # the logged time is wall-clock time minus the shared start (both read right after each other)
        assert abs(row["send_ts"] - (wall - at)) < 0.005


def test_drain_time_from_backend_log():
    # row t = state at time t + 1. N = 600 − 20·(t − 30) is below 100 first in row 56 = time 57;
    # the slowdown ends at 50, so the queue was below μT 7 s after it
    backend = pd.DataFrame({"t": range(100), "in_system": [5] * 30 + [600 - 20 * i for i in range(30)] + [5] * 40})
    assert drain_time(backend, 50, 100) == 7
    assert drain_time(pd.DataFrame({"t": range(100), "in_system": [500] * 100}), 50, 100) is None
    # already below μT at the moment the slowdown ends (row 49 = time 50): 0 s
    assert drain_time(pd.DataFrame({"t": range(100), "in_system": [5] * 100}), 50, 100) == 0


def test_server_env_from_scenario():
    assert server_env(SCENARIO) == {"WORKERS": "4", "SERVICE_MS": "40", "ERROR_RATE": "0.01", "SEED": "1",
                                    "DEADLINE_DROP": "0", "NOMINAL_SERVICE_MS": "40"}
    for config, on in (("deadline_drop", "1"), ("budget_deadline_drop", "1"), ("budget", "0"), ("no_retry", "0")):
        s = SCENARIO.model_copy(update={"config": config})
        assert server_env(s)["DEADLINE_DROP"] == on


def test_failed_dir_never_overwrites(tmp_path):
    run_dir = tmp_path / "tb_x"
    assert failed_dir(run_dir).name == "tb_x_failed"
    (tmp_path / "tb_x_failed").mkdir()
    assert failed_dir(run_dir).name == "tb_x_failed2"


def test_idle_probes_measure_each_request_and_count_a_missing_answer_as_t(monkeypatch):
    """Step 12: idle latency. A fake gateway answers after ~20 ms, the 3rd probe never, and the
    late answer to it arrives during the 4th probe (must not be taken as the 4th's answer)."""
    import runner.run_one as ro
    from common.protocol import Response, decode_request, encode

    async def scenario():
        async def handle(reader, writer):
            n = 0
            async for line in reader:
                n += 1
                request = decode_request(line)
                if n == 3:
                    continue  # no answer within T
                await asyncio.sleep(0.02)
                if n == 4:
                    writer.write(encode(Response(id=-3, attempt=0, status="ok")))  # late answer to probe 3
                writer.write(encode(Response(id=request.id, attempt=0, status="ok")))
            writer.close()  # the server only finishes closing once every connection is closed
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        monkeypatch.setattr(ro, "GATEWAY", server.sockets[0].getsockname()[1])
        async with server:
            return await ro.idle_probes(0.2)

    latencies = asyncio.run(scenario())
    assert len(latencies) == 20
    assert latencies[2] == 200.0  # T = 0.2 s
    assert all(15 <= x < 150 for i, x in enumerate(latencies) if i != 2)
