"""Calibration on the testbed machine (plan/11 step 11, decided 2026-12-08) → results/calibration.json.

Order (≈ 5 min):
1. Generator check: 400 attempts/s for 60 s against the echo server (as step 2).
2. Ramp 80% → 150% of design capacity, 10% steps of 10 s, no retries, no trigger, 1% errors, logging on,
   service times measured in the backend (MEASURE_SERVICE=1); OS limits read in the backend container.
   μ = mean completions per second over the saturated seconds (queue non-empty at the end of the
   previous and of that second, steps ≥ 110%).
3. Saturated steps (120–150%) twice in fresh containers, per-second logging on and off; logging
   overhead = (off − on) ÷ off of the backend's total completions over the same window.
4. Checks; the file is written only if all pass (otherwise data/calibration_failed.json).

    cd experiment
    taskset -c 3 uv run python -m runner.calibrate
    taskset -c 3 uv run python -m runner.calibrate --out data/calibration_repeat.json   # repeat: compares μ (±2%)
"""

import argparse
import asyncio
import os
import resource
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.per_run import load_table
from common.calibration import CALIBRATION_FILE, Calibration, load_calibration, save_calibration
from common.scenario import Scenario, make_scenario_id
from runner.run_one import BACKEND_CONTROL, DATA, GATEWAY, GATEWAY_CONTROL, HOST, control, git_commit
from runner.run_one import start_servers, stop_servers
from testbed.check_backend import step_schedule
from testbed.check_generator import wait_for_port
from testbed.generator import ClientLog, per_second_rows, poisson_schedule, run_generator

RAMP = (0.8, 0.9, 1.0, 1.1, 1.2, 1.3, 1.4, 1.5)  # × design capacity
SATURATED_FROM = 1.1  # only steps at or above 110% count for μ
OVERHEAD_STEPS = (1.2, 1.3, 1.4, 1.5)
OVERHEAD_WINDOW_S = (5, 40)  # completions counted in this part of the saturated run
STEP_S = 10
GENERATOR_RATE, GENERATOR_S = 400, 60
MAX_MU_DEVIATION = 0.05  # done-when (plan/11 step 11)
MAX_RATE_DEVIATION_PCT, MAX_LAG_P99_MS = 2.0, 5.0  # step 2 limits
MAX_REPEAT_DEVIATION = 0.02  # a second calibration: μ within ±2% of the first
ECHO_CPU = "2"  # echo server off the generator's CPU 3 (free: no containers run during the generator check)


def calibration_scenario() -> Scenario:
    """Frozen backend settings (workers, service time, 1% errors) for the servers' environment."""
    return Scenario(scenario_id=make_scenario_id("no_retry", "healthy", 0.8, None, 0), kind="healthy",
                    config="no_retry", seed=0, rho=0.8)


# ---------------------------------------------------------------- calculations (unit-tested)

def mu_from_ramp(backend: pd.DataFrame, rates: list[float], step_s: int, design: float) -> tuple[float, int]:
    """Mean completions/s over saturated seconds: steps ≥ 110% of design, queue non-empty at the end
    of the previous and of that second (a free worker never waited for work). Returns (μ, seconds used)."""
    rows = backend.set_index("t").sort_index()
    used = []
    for t in rows.index:
        step = int(t // step_s)
        if step >= len(rates) or rates[step] < SATURATED_FROM * design or t - 1 not in rows.index:
            continue
        if rows.at[t - 1, "queue_length"] > 0 and rows.at[t, "queue_length"] > 0:
            used.append(rows.at[t, "completed"])
    if not used:
        raise ValueError("no saturated seconds in the ramp")
    return float(np.mean(used)), len(used)


def overhead_pct(completions_on: int, completions_off: int) -> float:
    """Logging overhead: how many fewer completions with logging on, in % of logging off."""
    return (completions_off - completions_on) / completions_off * 100


def generator_stats(log: ClientLog, duration_s: float) -> tuple[float, float]:
    """Worst per-second deviation of actual from intended sends (%), p99 send lag of originals (ms)."""
    rows = per_second_rows(log, int(np.ceil(duration_s)))
    deviation = max(abs(r["actual_rate"] - r["intended_rate"]) / r["intended_rate"] for r in rows if r["intended_rate"])
    originals = sorted((r for r in log.attempts if r["attempt"] == 0), key=lambda r: r["request_id"])
    lag_ms = (np.array([r["send_ts"] for r in originals]) - log.scheduled[: len(originals)]) * 1000
    return deviation * 100, float(np.percentile(lag_ms, 99))


def parse_limits(text: str) -> tuple[int, int]:
    """Output of `cat /proc/sys/net/core/somaxconn; ulimit -n` → (somaxconn, nofile)."""
    somaxconn, nofile = (int(line) for line in text.split())
    return somaxconn, nofile


def failed_checks(calibration: Calibration, design: float, timeout_s: float) -> list[str]:
    """Done-when checks for one calibration (plan/11 step 11); empty list = all pass."""
    failures = []
    if abs(calibration.mu - design) / design > MAX_MU_DEVIATION:
        failures.append(f"mu {calibration.mu:.1f} not within ±5% of design {design:g}")
    if calibration.generator_max_deviation_pct > MAX_RATE_DEVIATION_PCT:
        failures.append(f"generator deviation {calibration.generator_max_deviation_pct:.2f}% > 2%")
    if calibration.generator_send_lag_p99_ms >= MAX_LAG_P99_MS:
        failures.append(f"generator send lag p99 {calibration.generator_send_lag_p99_ms:.2f} ms >= 5 ms")
    mu_t = calibration.mu * timeout_s
    for name in ("somaxconn", "nofile"):
        if getattr(calibration, name) <= mu_t:
            failures.append(f"{name} {getattr(calibration, name)} not above mu*T {mu_t:.0f}")
    return failures


def repeat_matches(first: Calibration, second: Calibration) -> bool:
    """Repeatability (plan/11 step 11): the second μ within ±2% of the first."""
    return abs(second.mu - first.mu) / first.mu <= MAX_REPEAT_DEVIATION


# ---------------------------------------------------------------- measurements (testbed)

def generator_check(spawn_port: int = GATEWAY) -> tuple[float, float]:
    """Step 2 check at 400 attempts/s against the echo server (no containers running)."""
    command = [sys.executable, "-m", "testbed.echo_server", "--host", HOST, "--port", str(spawn_port)]
    if shutil.which("taskset"):  # Linux: not on the generator's CPU (calibrate itself runs under taskset -c 3)
        command = ["taskset", "-c", ECHO_CPU, *command]
    server = subprocess.Popen(command)
    try:
        wait_for_port(HOST, spawn_port)
        schedule = poisson_schedule(GENERATOR_RATE, GENERATOR_S, 1)
        log = asyncio.run(run_generator(
            HOST, spawn_port, schedule, np.random.default_rng(0), duration_s=GENERATOR_S, timeout_s=1.0,
            backoff_ms=(100, 200, 400), retries=False, grace_s=1.0))
    finally:
        server.terminate()
        server.wait()
    return generator_stats(log, GENERATOR_S)


def read_limits(spawn: bool) -> tuple[int, int]:
    if spawn:  # development: the host's own limits
        return int(Path("/proc/sys/net/core/somaxconn").read_text()), resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    out = subprocess.run(["docker", "exec", "testbed-backend-1", "sh", "-c",
                          "cat /proc/sys/net/core/somaxconn; ulimit -n"], capture_output=True, text=True, check=True)
    return parse_limits(out.stdout)


async def wait_ready(port: int) -> None:
    """Wait until a server's control port answers (it starts listening only after the data port)."""
    try:
        await control(port, "ping")  # not a command: the answer is an error, but it proves the server listens
    except RuntimeError:
        pass


async def phase(run_id: str, schedule: np.ndarray, logging: bool, measure: bool) -> dict:
    """One load phase with a shared start; no retries. Returns totals at the window edges and, if asked,
    the service-time percentiles; with logging the servers write their tables into data/<run_id>/."""
    for port in (BACKEND_CONTROL, GATEWAY_CONTROL):
        await wait_ready(port)
    start_at = time.time() + 2.0
    if logging:
        await control(BACKEND_CONTROL, "start", at=start_at)
        await control(GATEWAY_CONTROL, "start", at=start_at)
    totals = {}

    async def read_totals(at_s: float, key: str) -> None:
        await asyncio.sleep(max(0.0, start_at + at_s - time.time()))
        totals[key] = (await control(BACKEND_CONTROL, "totals"))["completed"]

    readers = [asyncio.create_task(read_totals(OVERHEAD_WINDOW_S[0], "start")),
               asyncio.create_task(read_totals(OVERHEAD_WINDOW_S[1], "end"))]
    await run_generator(HOST, GATEWAY, schedule, np.random.default_rng(0), duration_s=float(schedule[-1]),
                        timeout_s=1.0, backoff_ms=(100, 200, 400), retries=False, grace_s=0.5, start_at=start_at)
    await asyncio.gather(*readers)
    result = {"window_completions": totals["end"] - totals["start"]}
    if measure:
        result["service"] = await control(BACKEND_CONTROL, "service_times")
    if logging:
        await control(GATEWAY_CONTROL, "stop", run_id=run_id)
        await control(BACKEND_CONTROL, "stop", run_id=run_id)
    return result


def run_phase(run_id: str, rates: list[float], logging: bool, measure: bool, spawn: bool,
              read_os_limits: bool = False) -> tuple[dict, tuple[int, int] | None]:
    """Fresh servers for each phase (no backlog carried over)."""
    os.environ["MEASURE_SERVICE"] = "1" if measure else "0"
    procs = start_servers(calibration_scenario(), spawn)
    try:
        limits = None
        if read_os_limits:
            asyncio.run(wait_ready(BACKEND_CONTROL))
            limits = read_limits(spawn)
        return asyncio.run(phase(run_id, step_schedule(rates, STEP_S, 1), logging, measure)), limits
    finally:
        stop_servers(procs, spawn)
        os.environ.pop("MEASURE_SERVICE", None)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=CALIBRATION_FILE)
    parser.add_argument("--spawn", action="store_true", help="plain processes instead of Docker (development)")
    args = parser.parse_args()
    scenario = calibration_scenario()
    design = scenario.workers / (scenario.service_ms / 1000)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    raw = f"calibration/{stamp}"

    print("generator check (400/s, 60 s) ...")
    deviation_pct, lag_p99 = generator_check()
    print(f"  worst deviation {deviation_pct:.2f}%, send lag p99 {lag_p99:.2f} ms")

    print("ramp 80% -> 150% (logging on, service times measured) ...")
    ramp_rates = [r * design for r in RAMP]
    ramp, limits = run_phase(f"{raw}/ramp", ramp_rates, logging=True, measure=True, spawn=args.spawn,
                             read_os_limits=True)
    mu, seconds_used = mu_from_ramp(load_table(DATA / raw / "ramp", "backend_per_second"), ramp_rates, STEP_S, design)
    print(f"  mu {mu:.2f} req/s from {seconds_used} saturated seconds; service time p50 "
          f"{ramp['service']['p50']:.2f} ms, p99 {ramp['service']['p99']:.2f} ms (n = {ramp['service']['n']})")
    print(f"  limits: somaxconn {limits[0]}, nofile {limits[1]}")

    print("saturated steps, logging on and off ...")
    overhead_rates = [r * design for r in OVERHEAD_STEPS]
    on, _ = run_phase(f"{raw}/logging_on", overhead_rates, logging=True, measure=False, spawn=args.spawn)
    off, _ = run_phase(f"{raw}/logging_off", overhead_rates, logging=False, measure=False, spawn=args.spawn)
    overhead = overhead_pct(on["window_completions"], off["window_completions"])
    print(f"  completions {on['window_completions']} (on) vs {off['window_completions']} (off): overhead {overhead:.2f}%")

    calibration = Calibration(
        mu=round(mu, 3), service_ms_p50=round(ramp["service"]["p50"], 3), service_ms_p99=round(ramp["service"]["p99"], 3),
        logging_overhead_pct=round(overhead, 3), generator_max_deviation_pct=round(deviation_pct, 3),
        generator_send_lag_p99_ms=round(lag_p99, 3), somaxconn=limits[0], nofile=limits[1],
        machine=socket.gethostname(), git_commit=git_commit(),
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    failures = failed_checks(calibration, design, scenario.timeout_s)
    if failures:
        target = DATA / "calibration_failed.json"
        save_calibration(calibration, target)
        print("FAIL:\n  " + "\n  ".join(failures) + f"\nwritten to {target} (not used by runs)")
        return 1
    save_calibration(calibration, args.out)
    print(f"PASS: written to {args.out} (raw data in {DATA / raw}/)")
    first = load_calibration() if args.out.resolve() != CALIBRATION_FILE.resolve() else None
    if first is not None:  # a repeat run: compare with the calibration in results/
        ok = repeat_matches(first, calibration)
        print(f"repeatability: mu {calibration.mu:.2f} vs {first.mu:.2f} in {CALIBRATION_FILE.name} "
              f"({(calibration.mu - first.mu) / first.mu:+.2%}, limit ±2%) {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
