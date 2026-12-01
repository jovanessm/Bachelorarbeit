"""Step 2 check: can the generator keep its Poisson schedule?

Starts the echo server as a separate process, runs the generator and checks:
per second, actual sends within ±2% of scheduled sends, and p99 send lag < 5 ms.

    uv run python -m testbed.check_generator --rate 400 --duration 60
"""

import argparse
import asyncio
import socket
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from common.logs import write_table
from testbed.generator import per_second_rows, poisson_schedule, run_generator

MAX_RATE_DEVIATION = 0.02  # plan/11 step 2
MAX_P99_LAG_MS = 5.0


def wait_for_port(host: str, port: int, timeout_s: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            socket.create_connection((host, port), timeout=0.2).close()
            return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"echo server did not start on {host}:{port}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rate", type=float, default=400)
    parser.add_argument("--duration", type=float, default=60)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--connections", type=int, default=4)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9000)
    args = parser.parse_args()

    server = subprocess.Popen(
        [sys.executable, "-m", "testbed.echo_server", "--host", args.host, "--port", str(args.port)]
    )
    try:
        wait_for_port(args.host, args.port)
        schedule = poisson_schedule(args.rate, args.duration, args.seed)
        log = asyncio.run(run_generator(  # retries off: this checks the send schedule only
            args.host, args.port, schedule, np.random.default_rng(args.seed), duration_s=args.duration,
            timeout_s=1.0, backoff_ms=(100, 200, 400), retries=False, grace_s=1.0,
            connections=args.connections,
        ))
    finally:
        server.terminate()
        server.wait()

    rows = per_second_rows(log, int(np.ceil(args.duration)))
    out = Path("data/checks") / f"generator_rate{args.rate:g}_d{args.duration:g}_s{args.seed:02d}"
    out.mkdir(parents=True, exist_ok=True)
    write_table(out, "client_per_second", rows)

    originals = sorted((r for r in log.attempts if r["attempt"] == 0), key=lambda r: r["request_id"])
    sent = np.array([r["send_ts"] for r in originals])
    answered = sum(1 for r in originals if r["outcome"] == "ok")
    lag_ms = (sent - log.scheduled) * 1000
    deviations = [abs(r["actual_rate"] - r["intended_rate"]) / r["intended_rate"] for r in rows]
    worst = max(deviations)
    p50, p99, lag_max = np.percentile(lag_ms, 50), np.percentile(lag_ms, 99), lag_ms.max()
    rate_ok = worst <= MAX_RATE_DEVIATION
    lag_ok = p99 < MAX_P99_LAG_MS

    print(f"scheduled {len(log.scheduled)}, sent {len(sent)}, answered ok in time {answered}")
    print(f"per-second deviation actual vs. scheduled: worst {worst:.2%} "
          f"(limit {MAX_RATE_DEVIATION:.0%}) {'OK' if rate_ok else 'FAIL'}")
    print(f"send lag p50 {p50:.3f} ms, p99 {p99:.3f} ms (limit {MAX_P99_LAG_MS} ms), "
          f"max {lag_max:.3f} ms {'OK' if lag_ok else 'FAIL'}")
    print(f"per-second log: {out}/client_per_second.csv")
    passed = rate_ok and lag_ok and answered == len(log.scheduled)
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
