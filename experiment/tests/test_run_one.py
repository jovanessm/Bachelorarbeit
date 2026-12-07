"""Step 6: shared run start and run_one helpers."""

import asyncio
import time

import numpy as np
import pandas as pd

from common.protocol import Response, decode_request, encode
from common.scenario import Scenario
from runner.run_one import drain_time, failed_dir, model_drain_time, server_env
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


def test_model_drain_time():
    # B = (80 − 50) · 20 = 600, (600 − 100) / (100 − 80) = 25 s (plan/04)
    assert model_drain_time(SCENARIO, 100) == 25.0
    short = SCENARIO.model_copy(update={"slowdown_s": 2})  # B = 60 < μT: no stale backlog to drain
    assert model_drain_time(short, 100) is None


def test_drain_time_from_backend_log():
    backend = pd.DataFrame({"t": range(100), "in_system": [5] * 30 + [600 - 20 * i for i in range(30)] + [5] * 40})
    # slowdown ends at 50: N = 600 − 20·(t − 30) is below 100 first at t = 56
    assert drain_time(backend, 50, 100) == 6
    assert drain_time(pd.DataFrame({"t": range(100), "in_system": [500] * 100}), 50, 100) is None


def test_server_env_from_scenario():
    assert server_env(SCENARIO) == {"WORKERS": "4", "SERVICE_MS": "40", "ERROR_RATE": "0.01", "SEED": "1"}


def test_failed_dir_never_overwrites(tmp_path):
    run_dir = tmp_path / "tb_x"
    assert failed_dir(run_dir).name == "tb_x_failed"
    (tmp_path / "tb_x_failed").mkdir()
    assert failed_dir(run_dir).name == "tb_x_failed2"
