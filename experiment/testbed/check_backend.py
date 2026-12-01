"""Step 3 check: does the backend have the designed capacity, and does the backlog
grow as the model predicts during a slowdown?

1. Ramp: load steps from 50 to 120 req/s; completed/s must level off at about
   μ = workers / service time (100 req/s): mean of the overloaded steps within ±5%.
2. Slowdown: 80 req/s, then service time ×k for D seconds; the number of
   requests in the backend must grow at about λ − μ/k, ±15%, with μ the
   capacity measured in step 1 (model predictions use measured μ, plan/01).

Generator with retries off. Uses running servers
(e.g. docker compose up) or, with --spawn, starts them as plain processes.

    uv run python -m testbed.check_backend --spawn
"""

import argparse
import asyncio
import subprocess
import sys
from pathlib import Path

import numpy as np

from common.logs import read_table
from testbed.check_generator import wait_for_port
from testbed.control import send_control
from testbed.generator import poisson_schedule, run_generator

HOST = "127.0.0.1"
GATEWAY, GATEWAY_CONTROL, BACKEND_CONTROL = 9000, 9001, 9101
DATA = Path("data")


def spawn_servers() -> list[subprocess.Popen]:
    backend = subprocess.Popen([sys.executable, "-m", "testbed.backend"])
    wait_for_port(HOST, BACKEND_CONTROL)
    gateway = subprocess.Popen([sys.executable, "-m", "testbed.gateway"])
    wait_for_port(HOST, GATEWAY_CONTROL)
    return [backend, gateway]


def step_schedule(rates: list[float], step_s: float, seed: int) -> np.ndarray:
    """Poisson schedule whose rate changes every step_s seconds."""
    parts = [poisson_schedule(r, step_s, seed + i) + i * step_s for i, r in enumerate(rates)]
    return np.concatenate(parts)


async def run_phase(run_id: str, schedule: np.ndarray, slowdown=None) -> list[dict]:
    """One phase: start logs, send the schedule, optionally trigger a slowdown, collect backend log."""
    await send_control(HOST, BACKEND_CONTROL, "start")
    await send_control(HOST, GATEWAY_CONTROL, "start")
    if slowdown:
        at_s, factor, duration_s = slowdown

        async def trigger():
            await asyncio.sleep(at_s)
            await send_control(HOST, BACKEND_CONTROL, "slowdown", factor=factor, duration_s=duration_s)

        asyncio.create_task(trigger())
    await run_generator(  # plain load: retries off; stop 0.5 s after the last send, as before
        HOST, GATEWAY, schedule, np.random.default_rng(0), duration_s=float(schedule[-1]),
        timeout_s=1.0, backoff_ms=(100, 200, 400), retries=False, grace_s=0.5,
    )
    await send_control(HOST, GATEWAY_CONTROL, "stop", run_id=run_id)
    await send_control(HOST, BACKEND_CONTROL, "stop", run_id=run_id)
    return read_table(DATA / run_id, "backend_per_second")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spawn", action="store_true", help="start backend and gateway as processes")
    parser.add_argument("--step-s", type=float, default=15, help="seconds per ramp step")
    parser.add_argument("--rates", type=float, nargs="+", default=[50, 60, 70, 80, 90, 100, 110, 120])
    parser.add_argument("--rate", type=float, default=80, help="load during the slowdown check")
    parser.add_argument("--warmup-s", type=float, default=10)
    parser.add_argument("--slowdown-s", type=float, default=20)
    parser.add_argument("--factor", type=float, default=2)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    mu = 4 / 0.040  # design capacity (workers / service time)

    # Phase 1: ramp (fresh servers, so no backlog is left from earlier runs)
    procs = spawn_servers() if args.spawn else []
    try:
        ramp = asyncio.run(run_phase("checks/backend_ramp", step_schedule(args.rates, args.step_s, args.seed)))
    finally:
        for p in procs:
            p.terminate()
            p.wait()
    completed = np.array([int(r["completed"]) for r in ramp])
    print("ramp: offered rate → completed/s (mean over the second half of each step)")
    overloaded = []
    for i, rate in enumerate(args.rates):
        lo, hi = int(i * args.step_s + args.step_s / 2), int((i + 1) * args.step_s)
        mean = completed[lo:hi].mean()
        print(f"  {rate:5.0f} → {mean:6.1f}")
        if rate > mu:
            overloaded.append(mean)
    capacity = float(np.mean(overloaded))
    capacity_ok = abs(capacity - mu) / mu <= 0.05
    print(f"capacity ≈ {capacity:.1f} req/s (design {mu:.0f}, ±5%) {'OK' if capacity_ok else 'FAIL'}")

    # Phase 2: slowdown at constant load
    procs = spawn_servers() if args.spawn else []
    total_s = args.warmup_s + args.slowdown_s + 5
    try:
        slow = asyncio.run(run_phase(
            "checks/backend_slowdown",
            poisson_schedule(args.rate, total_s, args.seed),
            slowdown=(args.warmup_s, args.factor, args.slowdown_s),
        ))
    finally:
        for p in procs:
            p.terminate()
            p.wait()
    n = np.array([int(r["in_system"]) for r in slow])
    on = np.array([int(r["trigger_on"]) for r in slow])
    seconds = np.flatnonzero(on)[1:]  # skip the first, partial slowdown second
    slope = np.polyfit(seconds, n[seconds], 1)[0]
    expected = args.rate - capacity / args.factor  # measured μ, not the design value
    slope_ok = abs(slope - expected) / expected <= 0.15
    print(f"backlog growth during slowdown: {slope:.1f} req/s (model λ − μ/k = {expected:.1f} with measured μ, ±15%) "
          f"{'OK' if slope_ok else 'FAIL'}")
    print(f"logs: {DATA}/checks/backend_ramp, {DATA}/checks/backend_slowdown")
    passed = capacity_ok and slope_ok
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
