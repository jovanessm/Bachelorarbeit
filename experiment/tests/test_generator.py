"""Step 2: open-loop generator."""

import asyncio

import numpy as np

from testbed.echo_server import handle
from testbed.generator import SendLog, per_second_rows, poisson_schedule, run_generator


def test_schedule_is_seeded_sorted_and_has_the_right_rate():
    a = poisson_schedule(400, 60, seed=1)
    assert np.array_equal(a, poisson_schedule(400, 60, seed=1))
    assert not np.array_equal(a, poisson_schedule(400, 60, seed=2))
    assert np.all(np.diff(a) > 0) and a[0] > 0 and a[-1] < 60
    assert abs(len(a) / 60 - 400) / 400 < 0.03  # Poisson noise over 60 s is ~0.7%


def test_per_second_rows():
    log = SendLog(
        scheduled=np.array([0.1, 0.5, 0.9, 1.2]),
        sent=np.array([0.101, 0.502, 1.004, 1.201]),  # third send slips into second 1
        received=np.array([0.2, 0.6, 1.1]),  # last response never arrives
    )
    r0, r1 = per_second_rows(log, 2)
    assert (r0["intended_rate"], r0["actual_rate"], r0["in_flight"]) == (3, 2, 0)
    assert (r1["intended_rate"], r1["actual_rate"], r1["in_flight"]) == (1, 2, 1)
    assert r0["send_lag_max_ms"] == 104.0  # 1.004 - 0.9, attributed to its scheduled second
    assert r1["send_lag_max_ms"] == 1.0


def test_generator_against_echo_server():
    async def scenario():
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        schedule = poisson_schedule(200, 1.0, seed=3)
        async with server:
            log = await run_generator("127.0.0.1", port, schedule, wait_after_s=0.3)
        return schedule, log

    schedule, log = asyncio.run(scenario())
    assert np.all(np.isfinite(log.sent))  # every scheduled request was sent
    assert len(log.received) == len(schedule)  # and answered
    assert np.all(log.sent >= log.scheduled)  # never sent early
