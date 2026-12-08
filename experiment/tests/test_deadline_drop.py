"""Step 10: deadline drop in the testbed backend (plan/11, decided 2026-12-07)."""

import asyncio
import time

from common.protocol import Request, decode_response, encode
from testbed.backend import Backend, should_drop


def test_rule_at_the_boundary():
    # exactly representable times, so "exactly at the deadline" is exact: 0.5 + 0.25 = 0.75
    assert should_drop(0.5, 0.25, 0.75) is True  # exactly at the deadline: drop (rule is ≥)
    assert should_drop(0.5, 0.25, 0.749) is True  # 1 ms before: cannot finish, drop
    assert should_drop(0.5, 0.25, 0.751) is False  # 1 ms after: still in time, process


def test_rule_with_the_nominal_service_time():
    now = 1000.0
    assert should_drop(now, 0.04, now + 0.039) is True  # 39 ms left < 40 ms service time
    assert should_drop(now, 0.04, now + 0.041) is False  # 41 ms left: process


async def run_backend(deadline_drop: bool, requests: list[Request], wait_s: float = 0.4):
    backend = Backend(service_ms=10, error_rate=0.0, deadline_drop=deadline_drop, nominal_service_ms=10)
    workers = [asyncio.create_task(backend.worker()) for _ in range(backend.workers)]
    server = await asyncio.start_server(backend.handle_client, "127.0.0.1", 0)
    reader, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
    for request in requests:
        writer.write(encode(request))
    answered = []

    async def collect():
        async for line in reader:
            answered.append(decode_response(line).id)

    task = asyncio.create_task(collect())
    await asyncio.sleep(wait_s)
    row = backend.sample()
    task.cancel()
    writer.close()
    server.close()
    for w in workers:
        w.cancel()
    return answered, row


def mixed_requests() -> list[Request]:
    """20 hopeless requests (deadline already passed) followed by 20 with plenty of time."""
    now = time.time()
    stale = [Request(i, 0, now - 2, now - 1) for i in range(20)]
    fresh = [Request(20 + i, 0, now, now + 5) for i in range(20)]
    return stale + fresh


def test_hopeless_requests_are_dropped_without_response_or_cost():
    answered, row = asyncio.run(run_backend(True, mixed_requests()))
    assert sorted(answered) == list(range(20, 40))  # only the fresh ones get a response
    assert row["dropped_deadline"] == 20 and row["completed"] == 20  # a drop is not a completion
    assert row["arrivals"] == 40 and row["in_system"] == 0  # N went down by one per drop
    assert row["completed_after_deadline"] == 0 and row["expired_work_s"] == 0  # no service time spent on them


def test_not_applied_without_deadline_drop():
    answered, row = asyncio.run(run_backend(False, mixed_requests()))
    assert sorted(answered) == list(range(40))  # stale work is processed as in the baseline
    assert row["dropped_deadline"] == 0 and row["completed"] == 40 and row["completed_after_deadline"] == 20


def test_large_stale_backlog_is_cleared_quickly():
    now = time.time()
    stale = [Request(i, 0, now - 2, now - 1) for i in range(5000)]
    answered, row = asyncio.run(run_backend(True, stale, wait_s=0.5))
    assert row["dropped_deadline"] == 5000 and row["in_system"] == 0 and answered == []
