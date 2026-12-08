"""Run one testbed scenario (plan/11 step 6; step 12 adds batches, random order and flagging).

1. Fresh servers: Docker containers (default) or plain processes (--spawn, development only).
2. One shared wall-clock start for generator, gateway and backend (t = 0 in all logs).
3. Warm-up, slowdown trigger at trigger_at_s, observation, grace period.
4. Collect all CSV tables and metadata.json in data/<run_id>/, stop the servers.
5. Print the step 5 verdict and day-1 checks, save run.png.

    cd experiment
    taskset -c 3 uv run python -m runner.run_one scenarios/spike/baseline_trigger_rho80_d20_s01.yaml
    taskset -c 3 uv run python -m runner.run_one scenarios/spike/baseline_trigger_rho80_d20_s01.yaml --extended

--extended reruns the scenario with a 10 min observation window (run_id + _ext) and
then reclassifies the normal run with that result.
"""

import argparse
import asyncio
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from analysis.model import predict
from analysis.per_run import load_table, plot_run, summarize_run, write_per_run
from common.calibration import calibration_version, capacity, load_calibration
from common.logs import write_metadata, write_table
from common.scenario import Scenario, load_scenario, make_run_id
from testbed.control import send_control
from testbed.generator import (
    RetryBudget, attempt_rows, client_streams, per_second_rows, poisson_schedule, run_generator,
)

EXTENDED_OBSERVE_S = 600
START_DELAY_S = 2.0  # shared start lies this far ahead, so every component is ready
HOST, GATEWAY, GATEWAY_CONTROL, BACKEND_CONTROL = "127.0.0.1", 9000, 9001, 9101
COMPOSE = ["docker", "compose", "-f", "testbed/docker-compose.yml"]
DATA = Path("data")


def server_env(scenario: Scenario) -> dict[str, str]:
    """Backend settings from the scenario (read by testbed/backend.py and the compose file)."""
    return {"WORKERS": str(scenario.workers), "SERVICE_MS": str(scenario.service_ms),
            "ERROR_RATE": str(scenario.error_rate), "SEED": str(scenario.seed),
            "DEADLINE_DROP": "1" if scenario.config in ("deadline_drop", "budget_deadline_drop") else "0",
            "NOMINAL_SERVICE_MS": str(scenario.nominal_service_ms)}


def start_servers(scenario: Scenario, spawn: bool) -> list[subprocess.Popen]:
    env = {**os.environ, **server_env(scenario)}
    if spawn:
        return [subprocess.Popen([sys.executable, "-m", f"testbed.{name}"], env=env) for name in ("backend", "gateway")]
    subprocess.run(COMPOSE + ["up", "-d", "--build", "--force-recreate"], env=env, check=True)
    return []


def stop_servers(procs: list[subprocess.Popen], spawn: bool) -> None:
    if spawn:
        for p in procs:
            p.terminate()
            p.wait()
    else:
        subprocess.run(COMPOSE + ["down"], check=True)


async def control(port: int, cmd: str, **args) -> object:
    """Send a control command; retry while the server is still starting (connection refused or reset)."""
    deadline = time.monotonic() + 15
    while True:
        try:
            return await send_control(HOST, port, cmd, **args)
        except (OSError, ValueError):  # ValueError: empty reply from a port that is not listening yet
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(0.2)


async def run(scenario: Scenario, run_id: str, mu: float):
    """One run with a shared start; the servers write their tables into data/<run_id>/ on stop."""
    duration_s = scenario.trigger_at_s + scenario.slowdown_s + scenario.observe_s
    arrivals, jitter = client_streams(scenario.seed)
    schedule = poisson_schedule(scenario.rho * mu, duration_s, arrivals)

    for port in (BACKEND_CONTROL, GATEWAY_CONTROL):  # wait until both servers answer
        await control(port, "start")
    start_at = time.time() + START_DELAY_S  # then (re)start both logs at one shared moment
    await control(BACKEND_CONTROL, "start", at=start_at)
    await control(GATEWAY_CONTROL, "start", at=start_at)

    async def trigger() -> None:
        await asyncio.sleep(max(0.0, start_at + scenario.trigger_at_s - time.time()))
        await send_control(HOST, BACKEND_CONTROL, "slowdown",
                           factor=scenario.slowdown_factor, duration_s=scenario.slowdown_s)

    trigger_task = asyncio.create_task(trigger())
    log = await run_generator(
        HOST, GATEWAY, schedule, np.random.default_rng(jitter),
        duration_s=duration_s, timeout_s=scenario.timeout_s, backoff_ms=scenario.backoff_ms,
        retries=scenario.config != "no_retry", grace_s=scenario.grace_s, start_at=start_at,
        budget=(RetryBudget(scenario.budget_ratio, scenario.budget_capacity)
                if scenario.config in ("budget", "budget_deadline_drop") else None),
    )
    await trigger_task
    await control(GATEWAY_CONTROL, "stop", run_id=run_id)
    await control(BACKEND_CONTROL, "stop", run_id=run_id)
    return log, start_at, duration_s


def measured_capacity(scenario: Scenario) -> float:
    """μ for this run: calibrated (results/calibration.json) or the design value without a file."""
    return capacity(scenario, load_calibration())


def git_commit() -> str:
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout.strip()
    return commit + ("+dirty" if dirty else "")


def drain_time(backend, slowdown_end: int, threshold: float) -> int | None:
    """Seconds from the end of the slowdown until backend N first is below μT (None: never).

    Row t holds the state at the end of second t, i.e. at time t + 1 (snapshot rule, decided
    2026-12-08): start at the row for the slowdown's end (t = slowdown_end − 1) and report t + 1 − end.
    """
    after = backend[backend["t"] >= slowdown_end - 1].sort_values("t")
    below = after[after["in_system"] < threshold]
    return None if below.empty else int(below["t"].iloc[0]) + 1 - slowdown_end


def report(run_dir: Path, scenario: Scenario, summary: dict, mu: float) -> None:
    """Verdict and day-1 checks (plan/11 step 6)."""
    backend = load_table(run_dir, "backend_per_second")
    gateway = load_table(run_dir, "gateway_per_second")
    client = load_table(run_dir, "client_per_second")
    slowdown_end = int(scenario.trigger_at_s + scenario.slowdown_s)
    threshold = mu * scenario.timeout_s
    drained = drain_time(backend, slowdown_end, threshold)
    model = predict(scenario, mu)  # the model's prediction for this run's configuration (plan/04)
    model_drain = "-" if model["drain_s"] == "" else f"{model['drain_s']:.1f} s"
    lag = client["send_lag_p99_ms"]
    print(f"outcome {summary['outcome']} | recovered {summary['recovered']} | ttr_s {'-' if summary['ttr_s'] == '' else summary['ttr_s']} | "
          f"amplification {summary['amplification']} | pre-trigger goodput {summary['pre_trigger_goodput']}/s")
    print(f"last 30 s: forwarded {summary['forwarded_last30']}/s (mu {mu:g}), N trend {summary['n_trend_last30']}/s, "
          f"N min {summary['n_min_last30']} (mu*T {threshold:g})")
    print(f"drain time (N < mu*T after slowdown): {'never' if drained is None else f'{drained} s'} | "
          f"model for {scenario.config} (mu {mu:g}): stuck {model['stuck']}, drain {model_drain}")
    print(f"day-1: max N {backend['in_system'].max()}, max gateway in-flight {gateway['in_flight'].max()}, "
          f"completed after deadline {backend['completed_after_deadline'].sum()}, "
          f"dropped by deadline drop {backend['dropped_deadline'].sum()}, "
          f"expired work {backend['expired_work_s'].sum():.1f} s, late responses discarded "
          f"{gateway['late_responses_discarded'].sum()}, worst per-second send lag p99 {lag.max():.2f} ms")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", type=Path)
    parser.add_argument("--extended", action="store_true", help="10 min observation, run_id + _ext")
    parser.add_argument("--spawn", action="store_true", help="plain processes instead of Docker (development)")
    args = parser.parse_args()

    scenario = load_scenario(args.scenario)
    if scenario.kind != "trigger":
        raise SystemExit("trigger scenarios only (healthy-state runs: step 12)")
    base_id = make_run_id("tb", scenario.scenario_id)
    run_id = base_id + ("_ext" if args.extended else "")
    if args.extended:
        scenario = scenario.model_copy(update={"observe_s": EXTENDED_OBSERVE_S})
    run_dir = DATA / run_id
    if run_dir.exists():
        raise SystemExit(f"{run_dir} already exists: not overwriting data")
    run_dir.mkdir(parents=True)  # created by this user, so Docker (root) and the client write into the same folder
    try:
        execute(args, scenario, run_id, run_dir, base_id)
    except BaseException:  # also Ctrl-C: keep the data, but free the run_id for a rerun
        failed = failed_dir(run_dir)
        run_dir.rename(failed)
        print(f"run failed: files moved to {failed}/ (not judged); rerun the same command", file=sys.stderr)
        raise
    return 0


def failed_dir(run_dir: Path) -> Path:
    """<run_id>_failed, or _failed2, _failed3 … if that already exists."""
    candidate, n = run_dir.with_name(run_dir.name + "_failed"), 1
    while candidate.exists():
        n += 1
        candidate = run_dir.with_name(f"{run_dir.name}_failed{n}")
    return candidate


def execute(args, scenario: Scenario, run_id: str, run_dir: Path, base_id: str) -> None:
    """Run, collect, judge. Any error here marks the run as failed (see main)."""
    mu = measured_capacity(scenario)  # load, analysis and model all use the same μ (plan/11 step 11)
    procs = start_servers(scenario, args.spawn)
    try:
        log, start_at, duration_s = asyncio.run(run(scenario, run_id, mu))
    finally:
        stop_servers(procs, args.spawn)

    write_table(run_dir, "client_attempts", attempt_rows(log, run_id))
    write_table(run_dir, "client_per_second", per_second_rows(log, int(np.ceil(duration_s + scenario.grace_s))))
    write_metadata(run_dir, {
        "run_id": run_id, "scenario": scenario.model_dump(mode="json"), "config": scenario.config,
        "seed": scenario.seed, "machine": socket.gethostname(), "calibration_version": calibration_version(),
        "git_commit": git_commit(), "started_at": datetime.fromtimestamp(start_at, timezone.utc).isoformat(),
    })

    summary = summarize_run(run_dir, run_id, scenario, mu)
    write_per_run([summary], run_dir / "per_run.csv")
    plot_run(run_dir, scenario, summary, mu)
    print(f"== {run_id}")
    report(run_dir, scenario, summary, mu)

    base_dir = DATA / base_id
    if args.extended and (base_dir / "per_run.csv").exists():  # reclassify the normal run with this result
        base_scenario = load_scenario(args.scenario)
        final = summarize_run(base_dir, base_id, base_scenario, mu, extended_recovered=summary["recovered"])
        write_per_run([final], base_dir / "per_run.csv")
        print(f"== {base_id} with extended result: {final['outcome']}")
    print(f"files: {run_dir}/")


if __name__ == "__main__":
    sys.exit(main())
