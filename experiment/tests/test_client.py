"""Step 4: client with timeouts and retries (plan/11, decided 2026-12-01)."""

import asyncio
from collections import defaultdict

import numpy as np
import pytest

from common.protocol import Response, decode_request, encode
from testbed.generator import (
    ClientLog, attempt_rows, client_streams, per_second_rows, poisson_schedule, run_generator,
)

T = 0.05  # short timeout so the tests run fast; the logic is the same as with T = 1 s
BACKOFF_MS = (100, 200, 400)
SLACK_S = 0.02  # event-loop scheduling delay allowed when checking the backoff upper bound


def fake_server(behaviour: str):
    """ok / error: answer at once; silent: never answer; late: answer ok after 2 × T."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        loop = asyncio.get_running_loop()
        async for line in reader:
            request = decode_request(line)
            if behaviour == "silent":
                continue
            status = "error" if behaviour == "error" else "ok"
            reply = encode(Response(request.id, request.attempt, status))
            if behaviour == "late":
                loop.call_later(2 * T, lambda reply=reply: writer.is_closing() or writer.write(reply))
            else:
                writer.write(reply)
        writer.close()  # client closed its side: close ours, so the server can shut down

    return handle


def run(behaviour: str, retries: bool = True, n: int = 5, seed: int = 0) -> ClientLog:
    async def scenario():
        server = await asyncio.start_server(fake_server(behaviour), "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        schedule = 0.01 + 0.01 * np.arange(n)
        async with server:
            return await run_generator(
                "127.0.0.1", port, schedule, np.random.default_rng(seed),
                duration_s=0.1, timeout_s=T, backoff_ms=BACKOFF_MS, retries=retries, grace_s=1.2,
            )

    return asyncio.run(scenario())


def by_request(log: ClientLog) -> dict[int, list[dict]]:
    chains = defaultdict(list)
    for row in sorted(log.attempts, key=lambda r: (r["request_id"], r["attempt"])):
        chains[row["request_id"]].append(row)
    return chains


def test_ok_needs_one_attempt():
    log = run("ok")
    assert len(log.attempts) == 5
    assert all(r["outcome"] == "ok" and r["attempt"] == 0 for r in log.attempts)
    assert log.retries_decided == []


@pytest.mark.parametrize("behaviour, outcome", [("error", "error"), ("silent", "timeout"), ("late", "timeout")])
def test_failures_are_retried_exactly_R_times(behaviour, outcome):
    chains = by_request(run(behaviour))
    assert len(chains) == 5
    for chain in chains.values():
        assert [r["attempt"] for r in chain] == [0, 1, 2, 3]  # never more than 4 attempts
        assert all(r["outcome"] == outcome for r in chain)


def test_timeouts_get_a_fresh_deadline_per_retry():
    for chain in by_request(run("silent")).values():
        for r in chain:
            assert r["deadline_ts"] == pytest.approx(r["send_ts"] + T)
            assert r["end_ts"] == r["deadline_ts"]
            assert r["latency_ms"] == pytest.approx(T * 1000)
        deadlines = [r["deadline_ts"] for r in chain]
        assert deadlines == sorted(deadlines) and len(set(deadlines)) == 4


def test_late_response_is_ignored():
    log = run("late")
    assert all(r["outcome"] == "timeout" for r in log.attempts)


@pytest.mark.parametrize("behaviour", ["error", "silent"])
def test_backoff_waits_are_within_full_jitter_range(behaviour):
    """Retry k + 1 is sent between 0 and backoff_ms[k] after attempt k failed."""
    for chain in by_request(run(behaviour)).values():
        for prev, nxt in zip(chain, chain[1:]):
            wait_s = nxt["send_ts"] - prev["end_ts"]
            assert -0.002 <= wait_s <= BACKOFF_MS[prev["attempt"]] / 1000 + SLACK_S


def test_no_retries_in_no_retry():
    log = run("error", retries=False)
    assert len(log.attempts) == 5
    assert all(r["attempt"] == 0 and r["outcome"] == "error" for r in log.attempts)
    assert log.retries_decided == []


def test_streams_are_seeded_and_separate():
    a1, j1 = client_streams(7)
    a2, j2 = client_streams(7)
    assert np.array_equal(poisson_schedule(100, 5, a1), poisson_schedule(100, 5, a2))
    assert np.random.default_rng(j1).uniform() == np.random.default_rng(j2).uniform()
    a3, _ = client_streams(8)
    assert not np.array_equal(poisson_schedule(100, 5, client_streams(7)[0]), poisson_schedule(100, 5, a3))
    assert np.random.default_rng(a1).uniform() != np.random.default_rng(j1).uniform()


def test_per_second_rows_with_retries():
    log = ClientLog(
        scheduled=np.array([0.1, 0.5]),
        attempts=[
            {"request_id": 0, "attempt": 0, "send_ts": 0.101, "deadline_ts": 1.101, "end_ts": 1.101,
             "outcome": "timeout", "latency_ms": 1000.0},
            {"request_id": 0, "attempt": 1, "send_ts": 1.15, "deadline_ts": 2.15, "end_ts": 1.2,
             "outcome": "ok", "latency_ms": 50.0},
            {"request_id": 1, "attempt": 0, "send_ts": 0.503, "deadline_ts": 1.503, "end_ts": 0.55,
             "outcome": "error", "latency_ms": 47.0},
            {"request_id": 1, "attempt": 1, "send_ts": 0.6, "deadline_ts": 1.6, "end_ts": 0.64,
             "outcome": "ok", "latency_ms": 40.0},
        ],
        retries_decided=[0.55, 1.101],
    )
    r0, r1 = per_second_rows(log, 2)
    assert (r0["intended_rate"], r0["actual_rate"], r0["attempts_original"], r0["attempts_retry"]) == (2, 2, 2, 1)
    assert (r0["retries_scheduled"], r0["in_flight"]) == (1, 1)  # request 0's first attempt still open at t = 1
    assert (r1["intended_rate"], r1["attempts_original"], r1["attempts_retry"]) == (0, 0, 1)
    assert (r1["retries_scheduled"], r1["in_flight"]) == (1, 0)
    assert r0["send_lag_max_ms"] == pytest.approx(3.0)


def test_attempt_rows_are_ordered_and_complete():
    rows = attempt_rows(run("error", n=2), "tb_test")
    assert [(r["request_id"], r["attempt"]) for r in rows] == [(i, a) for i in range(2) for a in range(4)]
    assert all(r["run_id"] == "tb_test" and r["outcome"] == "error" for r in rows)
