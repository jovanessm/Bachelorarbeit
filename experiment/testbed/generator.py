"""Open-loop load generator (the client).

Sends original requests on a Poisson schedule over a few persistent,
multiplexed connections and never waits for responses before sending the next
one. Each attempt has its own deadline (send time + T); with retries on, a failed
attempt (timeout or error) is retried with full-jitter backoff. The step 2 and
step 3 checks use it with retries off. Step 9: optional retry budget (RetryBudget).
"""

import asyncio
import bisect
import time
from dataclasses import dataclass, field
from fractions import Fraction

import numpy as np

from common.protocol import Request, decode_response, encode


def poisson_schedule(rate: float, duration_s: float, seed: int | np.random.SeedSequence) -> np.ndarray:
    """Send times (seconds from start) with exponential gaps of mean 1/rate."""
    rng = np.random.default_rng(seed)
    gaps = rng.exponential(1 / rate, size=int(rate * duration_s * 1.5) + 100)
    times = np.cumsum(gaps)
    while times[-1] < duration_s:  # extremely unlikely, but never cut the schedule short
        more = np.cumsum(rng.exponential(1 / rate, size=int(rate) + 100)) + times[-1]
        times = np.concatenate([times, more])
    return times[times < duration_s]


def client_streams(seed: int) -> tuple[np.random.SeedSequence, np.random.SeedSequence]:
    """Separate seeded streams for arrivals and jitter, both from the scenario seed."""
    arrivals, jitter = np.random.SeedSequence(seed).spawn(2)
    return arrivals, jitter


class RetryBudget:
    """Token bucket (plan/02, step 9): +ratio per original sent, a retry needs and takes 1 token,
    never above capacity, starts full. Exact fractions (0.2 = 1/5), so the ≥ 1 check has no rounding error."""

    def __init__(self, ratio: float, capacity: float):
        self.ratio = Fraction(str(ratio))
        self.capacity = Fraction(str(capacity))
        self.tokens = self.capacity

    def original_sent(self) -> None:
        self.tokens = min(self.capacity, self.tokens + self.ratio)

    def take_for_retry(self) -> bool:
        """True and one token taken if a retry is allowed; False (nothing taken) if denied."""
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False


@dataclass
class ClientLog:
    scheduled: np.ndarray  # planned send time per original request (s from start); index = request id
    attempts: list[dict] = field(default_factory=list)  # one dict per attempt, times in s from start
    retries_decided: list[float] = field(default_factory=list)  # time of each granted retry decision
    retries_denied: list[float] = field(default_factory=list)  # time of each retry denied by the budget
    budget_levels: list[tuple[float, Fraction]] | None = None  # (time, token level after a change); None: no budget


async def run_generator(
    host: str,
    port: int,
    schedule: np.ndarray,
    jitter: np.random.Generator,
    *,
    duration_s: float,
    timeout_s: float,
    backoff_ms: tuple[int, ...],
    retries: bool,
    grace_s: float,
    connections: int = 4,
    start_at: float | None = None,
    budget: RetryBudget | None = None,
) -> ClientLog:
    """Open-loop client: originals on the Poisson schedule, each attempt with its own deadline.

    An attempt fails on a timeout (no ok/error before send time + T; a later response
    is ignored) or an error response. After a failure, attempt k waits a random time in
    [0, backoff_ms[k]] (full jitter) and is retried, at most len(backoff_ms) times.
    Originals stop at duration_s; scheduled retries may still go out during the grace
    period; attempts still open at the end are recorded as timeouts. With start_at
    (wall clock), time 0 is that shared run start instead of now + 0.1 s. With a budget,
    each original sent adds a token and a retry is only scheduled if it gets one at the
    moment it is decided; a denied retry ends the request (plan/11 step 9).
    """
    loop = asyncio.get_running_loop()
    streams = [await asyncio.open_connection(host, port) for _ in range(connections)]
    writers = [writer for _, writer in streams]
    log = ClientLog(np.asarray(schedule))
    if budget is not None:
        log.budget_levels = [(0.0, budget.tokens)]
    open_attempts: dict[tuple[int, int], tuple[dict, asyncio.TimerHandle]] = {}
    sends = 0
    closed = False
    if start_at is None:
        start = loop.time() + 0.1  # short head start so the first send is not already late
    else:
        start = loop.time() + (start_at - time.time())  # same moment as the servers' t = 0

    def now() -> float:
        return loop.time() - start

    def send(request_id: int, attempt: int) -> None:
        nonlocal sends
        if closed:  # run over: a retry scheduled for after the grace period is not sent
            return
        t = now()
        row = {"request_id": request_id, "attempt": attempt, "send_ts": t, "deadline_ts": t + timeout_s,
               "end_ts": None, "outcome": None, "latency_ms": None}
        log.attempts.append(row)
        if attempt == 0 and budget is not None:
            budget.original_sent()
            log.budget_levels.append((t, budget.tokens))
        send_ts = time.time()  # wall clock in the message: shared by all processes on the host
        writers[sends % connections].write(encode(Request(request_id, attempt, send_ts, send_ts + timeout_s)))
        sends += 1
        timer = loop.call_later(timeout_s, finish, request_id, attempt, "timeout")
        open_attempts[(request_id, attempt)] = (row, timer)

    def finish(request_id: int, attempt: int, outcome: str) -> None:
        entry = open_attempts.pop((request_id, attempt), None)
        if entry is None:  # already finished: a response after the timeout is ignored
            return
        row, timer = entry
        timer.cancel()
        t = now()
        if outcome == "timeout" or t >= row["deadline_ts"]:
            row["outcome"], row["end_ts"], row["latency_ms"] = "timeout", row["deadline_ts"], timeout_s * 1000
        else:
            row["outcome"], row["end_ts"], row["latency_ms"] = outcome, t, (t - row["send_ts"]) * 1000
        if row["outcome"] != "ok" and retries and attempt < len(backoff_ms) and not closed:
            if budget is not None:
                if not budget.take_for_retry():
                    log.retries_denied.append(t)  # denied: the request ends with this attempt's outcome
                    return
                log.budget_levels.append((t, budget.tokens))
            log.retries_decided.append(t)
            wait_s = jitter.uniform(0, backoff_ms[attempt]) / 1000
            loop.call_later(wait_s, send, request_id, attempt + 1)

    async def read_responses(reader: asyncio.StreamReader) -> None:
        async for line in reader:
            response = decode_response(line)
            finish(response.id, response.attempt, response.status)

    readers = [asyncio.create_task(read_responses(reader)) for reader, _ in streams]

    for request_id, offset in enumerate(log.scheduled):
        delay = start + offset - loop.time()
        if delay > 0:
            await asyncio.sleep(delay)
        send(request_id, 0)

    await asyncio.sleep(max(0.0, start + duration_s + grace_s - loop.time()))
    closed = True
    for request_id, attempt in list(open_attempts):  # still open at the end: recorded as timeout
        finish(request_id, attempt, "timeout")
    for writer in writers:
        writer.close()
    for task in readers:
        task.cancel()
    await asyncio.gather(*readers, return_exceptions=True)
    return log


def attempt_rows(log: ClientLog, run_id: str) -> list[dict]:
    """Rows for client_attempts.csv, ordered by request and attempt."""
    rows = sorted(log.attempts, key=lambda r: (r["request_id"], r["attempt"]))
    return [{
        "run_id": run_id,
        "request_id": r["request_id"],
        "attempt": r["attempt"],
        "send_ts": round(r["send_ts"], 6),
        "deadline_ts": round(r["deadline_ts"], 6),
        "end_ts": round(r["end_ts"], 6),
        "outcome": r["outcome"],
        "latency_ms": round(r["latency_ms"], 3),
    } for r in rows]


def budget_level_at(times: list[float], levels: list[Fraction], t: float) -> float:
    """Token level at time t: the last change strictly before t, 3 decimals."""
    return round(float(levels[bisect.bisect_left(times, t) - 1]), 3)


def per_second_rows(log: ClientLog, seconds: int) -> list[dict]:
    """Rows for client_per_second.csv; budget_tokens = level at the end of each second."""
    attempt = np.array([r["attempt"] for r in log.attempts])
    sent = np.array([r["send_ts"] for r in log.attempts])
    ended = np.array([r["end_ts"] for r in log.attempts])
    decided = np.array(log.retries_decided)
    denied = np.array(log.retries_denied)
    if log.budget_levels is not None:
        level_times = [time_ for time_, _ in log.budget_levels]
        levels = [level for _, level in log.budget_levels]
    first_sent = np.full(len(log.scheduled), np.nan)
    first_sent[[r["request_id"] for r in log.attempts if r["attempt"] == 0]] = sent[attempt == 0]
    lag_ms = (first_sent - log.scheduled) * 1000
    rows = []
    for t in range(seconds):
        def within(x):
            return (x >= t) & (x < t + 1)
        planned = within(log.scheduled)
        originals = int((within(sent) & (attempt == 0)).sum())
        lags = lag_ms[planned]
        rows.append({
            "t": t,
            "intended_rate": int(planned.sum()),
            "actual_rate": originals,
            "attempts_original": originals,
            "attempts_retry": int((within(sent) & (attempt > 0)).sum()),
            "retries_scheduled": int(within(decided).sum()),
            "retries_denied_budget": int(within(denied).sum()),
            "budget_tokens": "" if log.budget_levels is None else budget_level_at(level_times, levels, t + 1),
            "in_flight": int(((sent < t + 1) & (ended >= t + 1)).sum()),
            "send_lag_p99_ms": round(float(np.percentile(lags, 99)), 3) if len(lags) else "",
            "send_lag_max_ms": round(float(lags.max()), 3) if len(lags) else "",
        })
    return rows
