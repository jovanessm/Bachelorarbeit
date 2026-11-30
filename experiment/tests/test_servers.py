"""Step 3: backend, gateway and control helpers (in-process, short service times)."""

import asyncio
import time

from common.protocol import Request, decode_response, encode
from testbed.backend import Backend
from testbed.control import PerSecondLog, send_control, serve_control
from testbed.gateway import Gateway


async def start_backend(**kwargs):
    backend = Backend(**kwargs)
    workers = [asyncio.create_task(backend.worker()) for _ in range(backend.workers)]
    server = await asyncio.start_server(backend.handle_client, "127.0.0.1", 0)
    return backend, server, workers, server.sockets[0].getsockname()[1]


async def send_requests(port, n, timeout_s=1.0, deadline_offset_s=None, wait_s=0.5):
    """Send n requests on one connection and collect the responses for wait_s."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    now = time.time()
    deadline = now + (timeout_s if deadline_offset_s is None else deadline_offset_s)
    for i in range(n):
        writer.write(encode(Request(i, 0, now, deadline)))
    responses = []

    async def collect():
        async for line in reader:
            responses.append(decode_response(line))

    task = asyncio.create_task(collect())
    await asyncio.sleep(wait_s)
    task.cancel()
    writer.close()
    return responses


def test_backend_processes_requests_with_errors_and_wasted_work():
    async def scenario():
        backend, server, workers, port = await start_backend(service_ms=10, error_rate=0.5, seed=1)
        responses = await send_requests(port, 40, timeout_s=0.05, wait_s=0.4)
        row = backend.sample()
        server.close()
        for w in workers:
            w.cancel()
        return responses, row

    responses, row = asyncio.run(scenario())
    assert len(responses) == 40 and row["completed"] == 40 and row["arrivals"] == 40
    errors = sum(r.status == "error" for r in responses)
    assert 10 <= errors <= 30  # seeded, about half
    # 4 workers x 10 ms: 40 requests take ~100 ms, so the later ones finish after the 50 ms deadline
    assert row["completed_after_deadline"] > 0
    assert abs(row["expired_work_s"] - 0.01 * row["completed_after_deadline"]) < 1e-6


def test_backend_slowdown_turns_on_and_off():
    async def scenario():
        backend = Backend()
        backend.slowdown(2, 0.05)
        during = (backend.factor, backend.sample()["trigger_on"])
        await asyncio.sleep(0.1)
        return during, (backend.factor, backend.sample()["trigger_on"])

    during, after = asyncio.run(scenario())
    assert during == (2, 1) and after == (1.0, 0)


def test_gateway_forwards_drops_expired_and_discards_late_answers():
    async def scenario():
        backend, bserver, workers, bport = await start_backend(service_ms=100, error_rate=0)
        gateway = Gateway("127.0.0.1", bport)
        await gateway.connect_backend()
        gserver = await asyncio.start_server(gateway.handle_client, "127.0.0.1", 0)
        gport = gserver.sockets[0].getsockname()[1]

        ok = await send_requests(gport, 4, timeout_s=1.0, wait_s=0.3)  # in time
        ok_counts = gateway.sample()
        late = await send_requests(gport, 4, timeout_s=0.03, wait_s=0.3)  # deadline before backend answers
        late_counts = gateway.sample()
        expired = await send_requests(gport, 3, deadline_offset_s=-1, wait_s=0.1)  # already expired
        expired_counts = gateway.sample()
        bserver.close()
        gserver.close()
        for w in workers:
            w.cancel()
        return ok, ok_counts, late, late_counts, expired, expired_counts, backend

    ok, ok_counts, late, late_counts, expired, expired_counts, backend = asyncio.run(scenario())
    assert len(ok) == 4 and ok_counts["forwarded_original"] == 4
    assert late == [] and late_counts["late_responses_discarded"] == 4 and late_counts["in_flight"] == 0
    assert expired == [] and expired_counts["dropped_expired_original"] == 3
    assert expired_counts["forwarded_original"] == 0


def test_control_and_per_second_log():
    async def scenario():
        calls = []
        server = await serve_control("127.0.0.1", 0, {"ping": lambda x: calls.append(x) or x * 2})
        port = server.sockets[0].getsockname()[1]
        result = await send_control("127.0.0.1", port, "ping", x=21)
        counter = iter(range(100))
        log = PerSecondLog(lambda: {"n": next(counter)})
        log.start()
        await asyncio.sleep(2.2)
        log.stop()
        server.close()
        return result, calls, log.rows

    result, calls, rows = asyncio.run(scenario())
    assert result == 42 and calls == [21]
    assert [r["t"] for r in rows] == [0, 1]
