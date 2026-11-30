"""Open-loop load generator.

Step 2: sends original requests on a Poisson schedule over a few persistent,
multiplexed connections and never waits for responses. Timeouts, retries and
the retry budget are added in step 4.
"""

import asyncio
import time
from dataclasses import dataclass

import numpy as np

from common.protocol import Request, decode_response, encode


def poisson_schedule(rate: float, duration_s: float, seed: int) -> np.ndarray:
    """Send times (seconds from start) with exponential gaps of mean 1/rate."""
    rng = np.random.default_rng(seed)
    gaps = rng.exponential(1 / rate, size=int(rate * duration_s * 1.5) + 100)
    times = np.cumsum(gaps)
    while times[-1] < duration_s:  # extremely unlikely, but never cut the schedule short
        more = np.cumsum(rng.exponential(1 / rate, size=int(rate) + 100)) + times[-1]
        times = np.concatenate([times, more])
    return times[times < duration_s]


@dataclass
class SendLog:
    scheduled: np.ndarray  # planned send time per request (s from start)
    sent: np.ndarray  # actual send time per request (s from start)
    received: np.ndarray  # time of each response (s from start)


async def run_generator(
    host: str,
    port: int,
    schedule: np.ndarray,
    connections: int = 4,
    timeout_s: float = 1.0,
    wait_after_s: float = 1.0,
) -> SendLog:
    """Send one request per scheduled time; overdue sends go out immediately (catch up)."""
    loop = asyncio.get_running_loop()
    streams = [await asyncio.open_connection(host, port) for _ in range(connections)]
    writers = [writer for _, writer in streams]
    sent = np.full(len(schedule), np.nan)
    received: list[float] = []
    start = loop.time() + 0.1  # short head start so the first send is not already late

    async def read_responses(reader: asyncio.StreamReader) -> None:
        async for line in reader:
            decode_response(line)
            received.append(loop.time() - start)

    readers = [asyncio.create_task(read_responses(reader)) for reader, _ in streams]

    for i, offset in enumerate(schedule):
        delay = start + offset - loop.time()
        if delay > 0:
            await asyncio.sleep(delay)
        send_ts = time.time()  # wall clock: shared by all processes on the host
        writers[i % connections].write(encode(Request(i, 0, send_ts, send_ts + timeout_s)))
        sent[i] = loop.time() - start

    await asyncio.sleep(wait_after_s)  # let the last responses arrive
    for writer in writers:
        writer.close()
    for task in readers:
        task.cancel()
    await asyncio.gather(*readers, return_exceptions=True)
    return SendLog(np.asarray(schedule), sent, np.array(received))


def per_second_rows(log: SendLog, duration_s: float) -> list[dict]:
    """Rows for client_per_second.csv. Step 2 has no retries and no budget yet."""
    lag_ms = (log.sent - log.scheduled) * 1000
    rows = []
    for t in range(int(np.ceil(duration_s))):
        planned = (log.scheduled >= t) & (log.scheduled < t + 1)
        sent_now = int(((log.sent >= t) & (log.sent < t + 1)).sum())
        sent_by = int((log.sent < t + 1).sum())
        received_by = int((log.received < t + 1).sum())
        lags = lag_ms[planned]
        rows.append({
            "t": t,
            "intended_rate": int(planned.sum()),
            "actual_rate": sent_now,
            "attempts_original": sent_now,
            "attempts_retry": 0,
            "retries_scheduled": 0,
            "retries_denied_budget": 0,
            "budget_tokens": "",
            "in_flight": sent_by - received_by,
            "send_lag_p99_ms": round(float(np.percentile(lags, 99)), 3) if len(lags) else "",
            "send_lag_max_ms": round(float(lags.max()), 3) if len(lags) else "",
        })
    return rows
