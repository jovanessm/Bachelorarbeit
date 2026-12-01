"""Step 4 check: a healthy run with retries behaves as expected.

Healthy scenario at 60% load (60 req/s with design capacity 100; measured μ
follows with calibration, step 11), 30 s warm-up + 120 s, baseline client
(R = 3, backoff 100/200/400 ms, full jitter, T = 1 s), 1% random errors in the
backend. With no overload nothing should time out, and the only retries come
from the errors, so amplification ≈ 1.0101 (decided 2026-12-01):

- amplification (all attempts ÷ all originals) within 1.01 ± 0.003
- 0 timeouts
- every scheduled original sent

Uses running servers (e.g. docker compose up) or, with --spawn, starts them as
plain processes.

    uv run python -m testbed.check_client --spawn
"""

import argparse
import asyncio
import sys
from pathlib import Path

import numpy as np

from common.logs import write_table
from common.scenario import Scenario, make_run_id, make_scenario_id
from testbed.check_backend import GATEWAY, HOST, spawn_servers
from testbed.generator import (
    attempt_rows, client_streams, per_second_rows, poisson_schedule, run_generator,
)

MU_DESIGN = 100  # req/s, used until calibration (plan/02)
EXPECTED_AMPLIFICATION = 1.01
TOLERANCE = 0.003  # ≈ 3 standard deviations at ~9,000 originals (decided 2026-12-01)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spawn", action="store_true", help="start backend and gateway as processes")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()

    rho = 0.6
    scenario = Scenario(
        scenario_id=make_scenario_id("baseline", "healthy", rho, None, args.seed),
        kind="healthy", config="baseline", seed=args.seed, rho=rho,
    )
    duration_s = scenario.warmup_s + scenario.measure_s
    arrivals, jitter = client_streams(scenario.seed)
    schedule = poisson_schedule(scenario.rho * MU_DESIGN, duration_s, arrivals)

    procs = spawn_servers() if args.spawn else []
    try:
        log = asyncio.run(run_generator(
            HOST, GATEWAY, schedule, np.random.default_rng(jitter),
            duration_s=duration_s, timeout_s=scenario.timeout_s, backoff_ms=scenario.backoff_ms,
            retries=scenario.config != "no_retry", grace_s=scenario.grace_s,
        ))
    finally:
        for p in procs:
            p.terminate()
            p.wait()

    run_id = make_run_id("tb", scenario.scenario_id)
    out = Path("data/checks") / run_id
    out.mkdir(parents=True, exist_ok=True)
    rows = attempt_rows(log, run_id)
    write_table(out, "client_attempts", rows)
    write_table(out, "client_per_second", per_second_rows(log, int(np.ceil(duration_s + scenario.grace_s))))

    originals = len(schedule)
    sent_originals = sum(1 for r in rows if r["attempt"] == 0)
    outcomes = {o: sum(1 for r in rows if r["outcome"] == o) for o in ("ok", "error", "timeout")}
    amplification = len(rows) / originals
    amp_ok = abs(amplification - EXPECTED_AMPLIFICATION) <= TOLERANCE
    timeouts_ok = outcomes["timeout"] == 0
    sent_ok = sent_originals == originals

    print(f"originals scheduled {originals}, sent {sent_originals} {'OK' if sent_ok else 'FAIL'}")
    print(f"attempts {len(rows)}: ok {outcomes['ok']}, error {outcomes['error']}, timeout {outcomes['timeout']}")
    print(f"amplification {amplification:.4f} (expected {EXPECTED_AMPLIFICATION} ± {TOLERANCE}) "
          f"{'OK' if amp_ok else 'FAIL'}")
    print(f"timeouts {outcomes['timeout']} (expected 0) {'OK' if timeouts_ok else 'FAIL'}")
    print(f"logs: {out}")
    passed = amp_ok and timeouts_ok and sent_ok
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
