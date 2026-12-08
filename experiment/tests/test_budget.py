"""Step 9: retry budget in the testbed client (plan/11, decided 2026-12-07)."""

import asyncio
import bisect
from fractions import Fraction

import numpy as np
import pytest

from common.protocol import Response, decode_request, encode
from testbed.generator import ClientLog, RetryBudget, per_second_rows, run_generator

T = 0.05
BACKOFF_MS = (100, 200, 400)


def test_bucket_starts_full_and_never_exceeds_capacity():
    budget = RetryBudget(0.2, 10)
    assert budget.tokens == 10
    budget.original_sent()
    assert budget.tokens == 10


def test_bucket_steps_are_exact_fifths():
    budget = RetryBudget(0.2, 10)
    budget.tokens = Fraction(0)
    for _ in range(5):
        assert budget.take_for_retry() is False  # below 1: denied, nothing taken
        budget.original_sent()
    assert budget.tokens == 1  # exactly 1, not 0.9999999999999999
    assert budget.take_for_retry() is True and budget.tokens == 0


def test_retry_takes_one_token_only_when_available():
    budget = RetryBudget(0.2, 10)
    budget.tokens = Fraction(3, 2)
    assert budget.take_for_retry() is True and budget.tokens == Fraction(1, 2)
    assert budget.take_for_retry() is False and budget.tokens == Fraction(1, 2)


def run_failing(n: int, budget: RetryBudget | None) -> ClientLog:
    """n originals against a server that answers every attempt with an error."""

    async def handle(reader, writer):
        async for line in reader:
            request = decode_request(line)
            writer.write(encode(Response(request.id, request.attempt, "error")))
        writer.close()

    async def scenario():
        server = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            return await run_generator(
                "127.0.0.1", port, 0.01 + 0.01 * np.arange(n), np.random.default_rng(0),
                duration_s=0.01 * n + 0.02, timeout_s=T, backoff_ms=BACKOFF_MS, retries=True, grace_s=1.2,
                budget=budget,
            )

    return asyncio.run(scenario())


def test_long_run_retries_are_bounded_by_the_budget():
    n = 50  # every attempt fails: demand 3 retries per original, far above the budget
    log = run_failing(n, RetryBudget(0.2, 10))
    retries = sum(1 for r in log.attempts if r["attempt"] > 0)
    assert retries <= 10 + 0.2 * n  # the budget's guarantee: never more than C + bN
    # the budget is fully used: every denial happened while the bucket held less than 1 token
    # (independent of machine speed, unlike a lower bound on the count)
    times = [time_ for time_, _ in log.budget_levels]
    for denied_at in log.retries_denied:
        level = log.budget_levels[bisect.bisect_right(times, denied_at) - 1][1]
        assert level < 1
    assert retries == len(log.retries_decided)  # granted retries are the scheduled ones
    full_chains = len({r["request_id"] for r in log.attempts if r["attempt"] == 3})
    assert len(log.retries_denied) == n - full_chains  # a denial ends its request: one per request cut short


def test_denied_request_stops_with_its_last_outcome():
    log = run_failing(50, RetryBudget(0.2, 10))
    by_request = {}
    for r in sorted(log.attempts, key=lambda r: (r["request_id"], r["attempt"])):
        by_request.setdefault(r["request_id"], []).append(r)
    short = [chain for chain in by_request.values() if len(chain) < 4]
    assert short  # some requests were cut off by the budget
    for chain in short:
        assert [r["attempt"] for r in chain] == list(range(len(chain)))  # no gaps, nothing after the denial
        assert chain[-1]["outcome"] == "error"  # last outcome kept, no new outcome type


def test_without_budget_nothing_changes():
    log = run_failing(10, None)
    assert len(log.attempts) == 40 and log.retries_denied == [] and log.budget_levels is None
    row = per_second_rows(log, 2)[0]
    assert (row["retries_denied_budget"], row["budget_tokens"]) == (0, "")


def test_per_second_budget_columns():
    log = ClientLog(scheduled=np.array([0.1]), budget_levels=[(0.0, Fraction(10)), (0.5, Fraction(9)),
                                                              (1.0, Fraction(46, 5)), (1.7, Fraction(41, 5))],
                    retries_decided=[0.5, 1.7], retries_denied=[1.2, 1.9, 2.5])
    r0, r1, r2 = per_second_rows(log, 3)
    assert (r0["budget_tokens"], r1["budget_tokens"], r2["budget_tokens"]) == (9.0, 8.2, 8.2)  # end of second
    assert (r0["retries_scheduled"], r1["retries_scheduled"]) == (1, 1)
    assert (r0["retries_denied_budget"], r1["retries_denied_budget"], r2["retries_denied_budget"]) == (0, 2, 1)
    # a change exactly at t + 1 belongs to the next second
    assert r0["budget_tokens"] == 9.0
