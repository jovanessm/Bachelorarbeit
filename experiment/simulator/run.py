"""Simulate one scenario: same scenario YAML in, same tables and metadata.json out (plan/02, step 7).

    uv run python -m simulator.run <scenario.yaml> [<scenario.yaml> ...] [--out DIR]

Writes data/sim_<scenario_id>/. A trigger run that does not recover within the observation window
gets an extended run (observe_s = 600, suffix _ext); its `recovered` goes into the classifier.
"""

import argparse
import socket
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from analysis.per_run import plot_run, summarize_run
from common.calibration import calibration_version, capacity, load_calibration
from common.logs import write_metadata, write_table
from common.scenario import Scenario, load_scenario, make_run_id
from simulator.backend import Backend
from simulator.client import Client
from simulator.engine import SAMPLE, Engine
from simulator.gateway import Gateway

EXTENDED_OBSERVE_S = 600
CONFIGS = ("baseline", "no_retry", "budget", "deadline_drop", "budget_deadline_drop")
DATA = Path(__file__).resolve().parent.parent / "data"


def timeline(scenario: Scenario) -> tuple[float, float]:
    """End of the window in which originals are sent, and end of the run (window + grace)."""
    if scenario.kind == "trigger":
        window_end = scenario.trigger_at_s + scenario.slowdown_s + scenario.observe_s
    else:
        window_end = scenario.warmup_s + scenario.measure_s
    return window_end, window_end + scenario.grace_s


def simulate(scenario: Scenario, run_id: str, mu: float | None = None) -> dict[str, list[dict]]:
    """Run the simulation with capacity mu (None: design capacity); returns the rows of every table.
    Arrival rate λ = ρ·μ, service time S_eff = workers ÷ μ (step 11); nominal S stays from the scenario."""
    if mu is None:
        mu = capacity(scenario, None)
    if scenario.config not in CONFIGS:
        raise ValueError(f"config {scenario.config!r} is not implemented in the simulator yet")
    window_end, end = timeline(scenario)
    if end != int(end):
        raise ValueError("timeline must be in whole seconds")
    seconds = int(end)
    arrivals, jitter, errors = (np.random.default_rng(s) for s in np.random.SeedSequence(scenario.seed).spawn(3))

    engine = Engine()
    client = Client(engine, scenario, run_id, arrivals, jitter, scenario.rho * mu, window_end, seconds)
    gateway = Gateway(engine, seconds)
    backend = Backend(engine, scenario, errors, seconds, service_s=scenario.workers / mu)
    client.send_to = gateway.receive
    gateway.forward = backend.arrive
    gateway.respond = client.on_response
    backend.respond = gateway.on_backend_response

    def sample(t: int) -> None:
        client.sample(t)
        gateway.sample(t)
        backend.sample(t)

    for t in range(seconds - 1):
        engine.at(t + 1, sample, t, priority=SAMPLE)
    client.schedule_originals()
    engine.run(until=end)
    sample(seconds - 1)  # state at the end of the run
    client.finish()
    return {"client_attempts": client.attempts, "client_per_second": client.rows,
            "gateway_per_second": gateway.rows, "backend_per_second": backend.rows}


def git_commit() -> str:
    """HEAD, plus "+dirty" if tracked files have uncommitted changes."""
    def git(*args: str) -> str:
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True,
                              cwd=Path(__file__).parent).stdout.strip()
    try:
        changed = git("status", "--porcelain", "--untracked-files=no")
        return git("rev-parse", "HEAD") + ("+dirty" if changed else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def write_run(run_dir: Path, tables: dict[str, list[dict]], metadata: dict) -> None:
    run_dir.mkdir(parents=True, exist_ok=False)  # never overwrite an existing run
    for table, rows in tables.items():
        write_table(run_dir, table, rows)
    write_metadata(run_dir, metadata)


def simulate_and_write(scenario: Scenario, run_id: str, out: Path, started_at: str, mu: float,
                       version: str) -> Path:
    metadata = {"run_id": run_id, "scenario": scenario.model_dump(mode="json"), "config": scenario.config,
                "seed": scenario.seed, "machine": socket.gethostname(),
                "calibration_version": version, "git_commit": git_commit(), "started_at": started_at}
    run_dir = out / run_id
    write_run(run_dir, simulate(scenario, run_id, mu), metadata)
    return run_dir


def run_scenario(scenario: Scenario, out: Path) -> dict | None:
    """Simulate, extend if not recovered, classify and plot; returns the per-run summary (trigger runs)."""
    started_at = datetime.now(UTC).isoformat(timespec="seconds")  # bookkeeping only
    mu = capacity(scenario, load_calibration())  # measured μ, or the design value without calibration
    version = calibration_version()
    run_id = make_run_id("sim", scenario.scenario_id)
    run_dir = simulate_and_write(scenario, run_id, out, started_at, mu, version)
    if scenario.kind != "trigger":
        print(f"{run_id}: written, mu = {mu} (healthy-state runs are analysed in step 13)")
        return None
    summary = summarize_run(run_dir, run_id, scenario, mu)
    if not summary["recovered"]:
        extended = scenario.model_copy(update={"observe_s": EXTENDED_OBSERVE_S})
        ext_id = run_id + "_ext"
        ext_dir = simulate_and_write(extended, ext_id, out, started_at, mu, version)
        ext_summary = summarize_run(ext_dir, ext_id, extended, mu)
        plot_run(ext_dir, extended, ext_summary, mu)
        print(f"{ext_id}: recovered={ext_summary['recovered']} ttr_s={ext_summary['ttr_s'] if ext_summary['ttr_s'] != '' else '-'}")
        summary = summarize_run(run_dir, run_id, scenario, mu, ext_summary["recovered"])
    plot_run(run_dir, scenario, summary, mu)
    print(f"{run_id}: {summary['outcome']} ttr_s={summary['ttr_s'] if summary['ttr_s'] != '' else '-'} "
          f"amplification={summary['amplification']} forwarded_last30={summary['forwarded_last30']} "
          f"n_trend_last30={summary['n_trend_last30']} n_min_last30={summary['n_min_last30']}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scenarios", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, default=DATA)
    args = parser.parse_args()
    for path in args.scenarios:
        run_scenario(load_scenario(path), args.out)


if __name__ == "__main__":
    main()
