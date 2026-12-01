"""Step 2: open-loop sending on the Poisson schedule (retries off)."""

import asyncio

import numpy as np

from testbed.echo_server import handle
from testbed.generator import poisson_schedule, run_generator


def test_schedule_is_seeded_sorted_and_has_the_right_rate():
    a = poisson_schedule(400, 60, seed=1)
    assert np.array_equal(a, poisson_schedule(400, 60, seed=1))
    assert not np.array_equal(a, poisson_schedule(400, 60, seed=2))
    assert np.all(np.diff(a) > 0) and a[0] > 0 and a[-1] < 60
    assert abs(len(a) / 60 - 400) / 400 < 0.03  # Poisson noise over 60 s is ~0.7%


def test_generator_against_echo_server():
    async def scenario():
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        schedule = poisson_schedule(200, 1.0, seed=3)
        async with server:
            log = await run_generator(
                "127.0.0.1", port, schedule, np.random.default_rng(0), duration_s=1.0,
                timeout_s=1.0, backoff_ms=(100, 200, 400), retries=False, grace_s=0.3,
            )
        return schedule, log

    schedule, log = asyncio.run(scenario())
    originals = sorted(log.attempts, key=lambda r: r["request_id"])
    assert [r["request_id"] for r in originals] == list(range(len(schedule)))  # every one sent once
    assert all(r["attempt"] == 0 and r["outcome"] == "ok" for r in originals)  # and answered
    sent = np.array([r["send_ts"] for r in originals])
    assert np.all(sent >= schedule)  # never sent early
