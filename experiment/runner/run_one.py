"""Run one testbed scenario (plan/11 steps 6 and 12; batches: runner/run_batch.py).

1. Fresh servers: Docker containers (default) or plain processes (--spawn, development only).
2. Idle latency: 20 probe requests through gateway and backend, before the run starts.
3. One shared wall-clock start for generator, gateway, backend and host metrics (t = 0 in all logs).
4. Trigger runs: warm-up, slowdown at trigger_at_s, observation, grace period.
   Healthy runs: warm-up and measurement, no trigger, grace period.
5. Collect all CSV tables (host_per_second included) and metadata.json in data/<run_id>/, stop the servers.
6. Flag check (runner/checks.py) → flags.json. Trigger runs: step 5 verdict and day-1 checks, run.png.

    cd experiment
    taskset -c 3 uv run python -m runner.run_one scenarios/spike/baseline_trigger_rho80_d20_s01.yaml
    taskset -c 3 uv run python -m runner.run_one scenarios/spike/baseline_trigger_rho80_d20_s01.yaml --extended

--extended reruns the scenario with a 10 min observation window (run_id + _ext) and
then reclassifies the normal run with that result (only if the extended run is not flagged).
--rerun n gives the run_id suffix _rerun<n> (a repeated flagged or failed run);
with --extended, --base-rerun k names the run it extends (<run_id>_rerun<k>_ext).
"""

import argparse
import asyncio
import json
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
from common.protocol import Request, decode_response, encode
from common.scenario import Scenario, load_scenario, make_run_id
from runner.checks import PROBES, HostSampler, run_flags
from testbed.control import PerSecondLog, send_control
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


def window_end(scenario: Scenario) -> float:
    """End of the window in which originals are sent (the grace period follows)."""
    if scenario.kind == "trigger":
        return scenario.trigger_at_s + scenario.slowdown_s + scenario.observe_s
    return scenario.warmup_s + scenario.measure_s


async def idle_probes(timeout_s: float) -> list[float]:
    """Latency (ms) of PROBES requests sent one after another through gateway and backend while
    nothing else runs; a probe without an answer within T counts as T. Negative ids keep them
    apart from the run's requests; the servers' logs start later and discard these counts."""
    reader, writer = await asyncio.open_connection(HOST, GATEWAY)
    latencies = []
    for i in range(PROBES):
        sent = time.time()
        request = Request(id=-(i + 1), attempt=0, send_ts=sent, deadline_ts=sent + timeout_s)
        writer.write(encode(request))
        await writer.drain()
        try:
            async with asyncio.timeout(timeout_s):
                while decode_response(await reader.readline()).id != request.id:
                    pass  # a late answer to an earlier probe
            latencies.append((time.time() - sent) * 1000)
        except TimeoutError:
            latencies.append(timeout_s * 1000)
    writer.close()
    await writer.wait_closed()
    return latencies


async def run(scenario: Scenario, run_id: str, mu: float):
    """One run with a shared start; the servers write their tables into data/<run_id>/ on stop."""
    duration_s = window_end(scenario)
    seconds = int(np.ceil(duration_s + scenario.grace_s))
    arrivals, jitter = client_streams(scenario.seed)
    schedule = poisson_schedule(scenario.rho * mu, duration_s, arrivals)

    for port in (BACKEND_CONTROL, GATEWAY_CONTROL):  # wait until both servers answer
        await control(port, "start")
    idle_ms = await idle_probes(scenario.timeout_s)
    start_at = time.time() + START_DELAY_S  # then (re)start all logs at one shared moment
    await control(BACKEND_CONTROL, "start", at=start_at)
    await control(GATEWAY_CONTROL, "start", at=start_at)
    sampler = HostSampler()
    host_log = PerSecondLog(sampler.sample) if sampler.available else None
    if host_log:
        host_log.start(at=start_at)

    async def trigger() -> None:
        await asyncio.sleep(max(0.0, start_at + scenario.trigger_at_s - time.time()))
        await send_control(HOST, BACKEND_CONTROL, "slowdown",
                           factor=scenario.slowdown_factor, duration_s=scenario.slowdown_s)

    trigger_task = asyncio.create_task(trigger()) if scenario.kind == "trigger" else None
    log = await run_generator(
        HOST, GATEWAY, schedule, np.random.default_rng(jitter),
        duration_s=duration_s, timeout_s=scenario.timeout_s, backoff_ms=scenario.backoff_ms,
        retries=scenario.config != "no_retry", grace_s=scenario.grace_s, start_at=start_at,
        budget=(RetryBudget(scenario.budget_ratio, scenario.budget_capacity)
                if scenario.config in ("budget", "budget_deadline_drop") else None),
    )
    if trigger_task:
        await trigger_task
    host_rows = []
    if host_log:  # wait for the row of the last second, then stop
        while len(host_log.rows) < seconds and time.time() < start_at + seconds + 2:
            await asyncio.sleep(0.05)
        host_log.stop()
        host_rows = host_log.rows[:seconds]
    await control(GATEWAY_CONTROL, "stop", run_id=run_id)
    await control(BACKEND_CONTROL, "stop", run_id=run_id)
    return log, start_at, duration_s, idle_ms, host_rows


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
    parser.add_argument("--rerun", type=int, default=0, help="run_id suffix _rerun<n>")
    parser.add_argument("--base-rerun", type=int, default=0, help="with --extended: the run it extends")
    args = parser.parse_args()

    scenario = load_scenario(args.scenario)
    if args.extended and scenario.kind != "trigger":
        raise SystemExit("--extended is for trigger runs only")
    base_id, run_id = run_ids(scenario.scenario_id, args.extended, args.rerun, args.base_rerun)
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


def run_ids(scenario_id: str, extended: bool, rerun: int, base_rerun: int) -> tuple[str, str]:
    """(id of the normal run, id of this run): tb_<id>[_rerun<k>] and, extended, + _ext[_rerun<n>]."""
    if not extended:
        run_id = make_run_id("tb", scenario_id, rerun)
        return run_id, run_id
    base_id = make_run_id("tb", scenario_id, base_rerun)
    return base_id, base_id + "_ext" + (f"_rerun{rerun}" if rerun else "")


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
        log, start_at, duration_s, idle_ms, host_rows = asyncio.run(run(scenario, run_id, mu))
    finally:
        stop_servers(procs, args.spawn)

    client_rows = per_second_rows(log, int(np.ceil(duration_s + scenario.grace_s)))
    write_table(run_dir, "client_attempts", attempt_rows(log, run_id))
    write_table(run_dir, "client_per_second", client_rows)
    write_table(run_dir, "host_per_second", host_rows)
    write_metadata(run_dir, {
        "run_id": run_id, "scenario": scenario.model_dump(mode="json"), "config": scenario.config,
        "seed": scenario.seed, "machine": socket.gethostname(), "calibration_version": calibration_version(),
        "git_commit": git_commit(), "started_at": datetime.fromtimestamp(start_at, timezone.utc).isoformat(),
    })

    check = run_flags([row["cpu_percent"] for row in host_rows],
                      [float("nan") if row["send_lag_p99_ms"] == "" else row["send_lag_p99_ms"] for row in client_rows],
                      idle_ms)
    (run_dir / "flags.json").write_text(json.dumps(check, indent=2) + "\n")
    print(f"== {run_id}")
    print(f"flags: {'; '.join(check['flags']) or 'none'} | host CPU max "
          f"{'-' if check['host_cpu_max'] is None else check['host_cpu_max']}% | seconds with send-lag p99 > 5 ms "
          f"{check['lag_seconds_over_limit']} | idle latency median {check['idle_latency_median_ms']} ms")
    if scenario.kind != "trigger":  # healthy-state runs are analysed in step 13
        print(f"files: {run_dir}/")
        return

    summary = summarize_run(run_dir, run_id, scenario, mu)
    write_per_run([summary], run_dir / "per_run.csv")
    plot_run(run_dir, scenario, summary, mu)
    report(run_dir, scenario, summary, mu)

    base_dir = DATA / base_id
    if args.extended and check["flags"]:
        print(f"extended run flagged: {base_id} not reclassified")
    elif args.extended and (base_dir / "per_run.csv").exists():  # reclassify the normal run with this result
        base_scenario = load_scenario(args.scenario)
        final = summarize_run(base_dir, base_id, base_scenario, mu, extended_recovered=summary["recovered"])
        write_per_run([final], base_dir / "per_run.csv")
        print(f"== {base_id} with extended result: {final['outcome']}")
    print(f"files: {run_dir}/")


if __name__ == "__main__":
    sys.exit(main())
