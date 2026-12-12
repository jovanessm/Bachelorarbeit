"""Run many scenarios, resumable after a crash (plan/11 step 12).

    cd experiment
    taskset -c 3 uv run python -m runner.run_batch tb  <name> scenarios/tb/ --seed 1   # testbed, inside tmux
    uv run python -m runner.run_batch sim <name> scenarios/sim_trigger/ scenarios/sim_healthy/

Resume after a crash or kill: run the same command again.

Files in data/batches/<name>/:
- order.csv: position, scenario, run_id, shuffle_seed. Written once; the order of the batch.
- progress.csv: one line per finished try: run_id, scenario, status, flags, finished_at, git_commit.
  status: ok (counts), flagged / failed (repeated later), given_up (third try not ok, not repeated).

Testbed (tb): strictly sequential, one runner.run_one process per run, order shuffled with --seed.
A flagged or failed run goes to the end of the queue as _rerun<n> (at most 2 reruns). A run folder that
exists without a progress line (killed run) is renamed <run_id>_failed and counts as a failed try.
A new batch refuses to start if run folders with its run_ids already exist (e.g. pilot runs).
After the main runs, one extended run per cell (configuration × scenario): the lowest seed among the
counted runs classed not_extended; baseline cells first, then scenario B, then the rest.
The batch refuses to start unless every CPU governor is "performance" (not checked with --spawn).

Simulator (sim): parallel on all cores, file order, no flags; run.py extends non-recovering runs itself;
the batch writes each trigger run's summary to data/<run_id>/per_run.csv, as run_one does.
"""

import argparse
import csv
import json
import subprocess
import sys
from datetime import datetime, timezone
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from common.scenario import load_scenario, make_run_id
from runner.run_one import DATA, failed_dir, git_commit, run_ids

MAX_RERUNS = 2
ORDER_FIELDS = ("position", "scenario", "run_id", "shuffle_seed")
PROGRESS_FIELDS = ("run_id", "scenario", "status", "flags", "finished_at", "git_commit")
GOVERNORS = Path("/sys/devices/system/cpu")


# ---- files ------------------------------------------------------------------------------------

def scenario_files(paths: list[Path]) -> list[str]:
    """All scenario YAML files given directly or inside the given folders, sorted."""
    files = set()
    for path in paths:
        files.update(str(p) for p in (path.rglob("*.yaml") if path.is_dir() else [path]))
    return sorted(files)


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def write_order(batch: Path, files: list[str], env: str, seed: int | None) -> list[str]:
    """order.csv on first start; on resume the stored order, which must hold the same files."""
    path = batch / "order.csv"
    stored = read_csv(path)
    if stored:
        order = [row["scenario"] for row in stored]
        if sorted(order) != files:
            raise SystemExit(f"{path}: the batch was started with other scenario files")
        return order
    order = list(files) if seed is None else [files[i] for i in np.random.default_rng(seed).permutation(len(files))]
    batch.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=ORDER_FIELDS)
        writer.writeheader()
        for position, scenario in enumerate(order, 1):
            writer.writerow({"position": position, "scenario": scenario, "shuffle_seed": "" if seed is None else seed,
                             "run_id": make_run_id(env, load_scenario(Path(scenario)).scenario_id)})
    return order


def folders_in_the_way(order: list[str], env: str) -> list[str]:
    """Existing run folders a new batch would write to (e.g. pilot runs with the same ids)."""
    names = []
    for scenario in order:
        run_id = make_run_id(env, load_scenario(Path(scenario)).scenario_id)
        variants = [run_id, f"{run_id}_ext"]
        if env == "tb":
            variants += [f"{run_id}_rerun{n}" for n in range(1, MAX_RERUNS + 1)]
            variants += [f"{run_id}_ext_rerun{n}" for n in range(1, MAX_RERUNS + 1)]
            variants += [f"{run_id}_rerun{n}_ext" for n in range(1, MAX_RERUNS + 1)]
        names += [name for name in variants if (DATA / name).exists()]
    return names


def append_progress(batch: Path, row: dict) -> None:
    path = batch / "progress.csv"
    new = not path.exists()
    with open(path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PROGRESS_FIELDS)
        if new:
            writer.writeheader()
        writer.writerow(row)
        f.flush()


def progress_row(run_id: str, scenario: str, status: str, flags: str, commit: str) -> dict:
    return {"run_id": run_id, "scenario": scenario, "status": status, "flags": flags,
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_commit": commit}


# ---- testbed queue ----------------------------------------------------------------------------

def is_extended(run_id: str) -> bool:
    return "_ext" in run_id


def tries(progress: list[dict], scenario: str, extended: bool) -> list[dict]:
    return [row for row in progress if row["scenario"] == scenario and is_extended(row["run_id"]) == extended]


def finished(job_tries: list[dict]) -> bool:
    return any(row["status"] in ("ok", "given_up") for row in job_tries)


def next_job(jobs: list[tuple[str, bool]], progress: list[dict]) -> tuple[str, bool, int] | None:
    """Next (scenario, extended, rerun): untried jobs in their order first, then jobs whose last try
    was flagged or failed, in the order of those tries (= end of the queue). None if all are finished."""
    waiting = []
    for scenario, extended in jobs:
        job_tries = tries(progress, scenario, extended)
        if not job_tries:
            return scenario, extended, 0
        if not finished(job_tries):
            waiting.append((progress.index(job_tries[-1]), scenario, extended, len(job_tries)))
    if not waiting:
        return None
    _, scenario, extended, rerun = min(waiting)
    return scenario, extended, rerun


def counted_run(job_tries: list[dict]) -> str | None:
    """run_id of the try that counts: the ok one (there is at most one per job)."""
    ok = [row["run_id"] for row in job_tries if row["status"] == "ok"]
    return ok[-1] if ok else None


def rerun_of(run_id: str) -> int:
    """n of a normal run's _rerun<n> suffix (0 without)."""
    head, sep, n = run_id.rpartition("_rerun")
    return int(n) if sep else 0


def extended_jobs(order: list[str], progress: list[dict], outcome_of) -> list[str]:
    """Scenarios that get an extended run, in priority order (plan/09, 11 step 12).

    Per cell (configuration, load, duration) of the trigger runs: the scenario that already has
    an extended try, else the lowest seed among the counted runs classed not_extended.
    Order: baseline cells, then cells of scenario B (folder B), then the rest; each by order.csv."""
    cells: dict[tuple, list[tuple[int, str]]] = {}
    for scenario in order:
        sc = load_scenario(Path(scenario))
        if sc.kind == "trigger":
            cells.setdefault((sc.config, sc.rho, sc.slowdown_s), []).append((sc.seed, scenario))
    chosen = []
    for (config, _, _), members in cells.items():
        started = [s for _, s in members if tries(progress, s, True)]
        if started:
            chosen.append(started[0])
            continue
        stuck = sorted((seed, s) for seed, s in members
                       if (run_id := counted_run(tries(progress, s, False))) and outcome_of(run_id) == "not_extended")
        if stuck:
            chosen.append(stuck[0][1])

    def priority(scenario: str) -> tuple[int, int]:
        config = load_scenario(Path(scenario)).config
        group = 0 if config == "baseline" else 1 if Path(scenario).parent.name == "B" else 2
        return group, order.index(scenario)

    return sorted(chosen, key=priority)


def outcome_from_folder(run_id: str) -> str:
    rows = read_csv(DATA / run_id / "per_run.csv")
    return rows[0]["outcome"] if rows else ""


def governor_problem() -> str | None:
    files = sorted(GOVERNORS.glob("cpu[0-9]*/cpufreq/scaling_governor"))
    if not files:
        return "cannot read the CPU governor"
    others = sorted({f.read_text().strip() for f in files} - {"performance"})
    if others:
        return f"CPU governor is {', '.join(others)}, not performance"
    return None


def run_testbed_job(scenario: str, extended: bool, rerun: int, base_rerun: int, spawn: bool) -> tuple[str, str, str]:
    """One run_one process; returns (run_id, status, flags)."""
    sc = load_scenario(Path(scenario))
    _, run_id = run_ids(sc.scenario_id, extended, rerun, base_rerun)
    run_dir = DATA / run_id
    if run_dir.exists():  # left by a killed batch: keep the data, count it as a failed try
        run_dir.rename(failed_dir(run_dir))
        return run_id, "failed", "interrupted"
    command = [sys.executable, "-m", "runner.run_one", scenario, "--rerun", str(rerun)]
    if extended:
        command += ["--extended", "--base-rerun", str(base_rerun)]
    if spawn:
        command.append("--spawn")
    process = subprocess.Popen(command)
    try:
        code = process.wait()
    except KeyboardInterrupt:  # Ctrl-C reaches run_one too: it keeps the data as _failed; wait for that
        process.wait()
        return run_id, "interrupted", "interrupted (Ctrl-C)"
    if code != 0:
        return run_id, "failed", "error (see output)"
    flags = json.loads((run_dir / "flags.json").read_text())["flags"]
    return run_id, ("flagged" if flags else "ok"), "; ".join(flags)


def run_testbed(batch: Path, order: list[str], spawn: bool) -> None:
    commit = git_commit()
    main_jobs = [(s, False) for s in order]
    while True:
        progress = read_csv(batch / "progress.csv")
        job = next_job(main_jobs, progress)
        if job is None:
            ext = [(s, True) for s in extended_jobs(order, progress, outcome_from_folder)]
            job = next_job(ext, progress)
            if job is None:
                break
        scenario, extended, rerun = job
        base_rerun = rerun_of(counted_run(tries(progress, scenario, False))) if extended else 0
        run_id, status, flags = run_testbed_job(scenario, extended, rerun, base_rerun, spawn)
        stop = status == "interrupted"
        if stop:
            status = "failed"
        if status != "ok" and rerun == MAX_RERUNS:
            status = "given_up"
        append_progress(batch, progress_row(run_id, scenario, status, flags, commit))
        progress = read_csv(batch / "progress.csv")
        done = sum(finished(tries(progress, s, False)) for s in order)
        print(f"[{done}/{len(order)}] {run_id} {status}" + (f" ({flags})" if flags else ""), flush=True)
        if stop:
            raise SystemExit("batch stopped (Ctrl-C); resume with the same command")
    report(read_csv(batch / "progress.csv"))


def report(progress: list[dict]) -> None:
    counts = {status: sum(row["status"] == status for row in progress)
              for status in ("ok", "flagged", "failed", "given_up")}
    print("batch finished: " + ", ".join(f"{n} {status}" for status, n in counts.items()))
    for row in progress:
        if row["status"] == "given_up":
            print(f"given up: {row['run_id']} ({row['flags']})")


# ---- simulator --------------------------------------------------------------------------------

def run_sim_job(scenario: str) -> tuple[str, str, str, str]:
    from analysis.per_run import write_per_run  # imported in the worker process
    from simulator.run import run_scenario
    sc = load_scenario(Path(scenario))
    run_id = make_run_id("sim", sc.scenario_id)
    try:
        summary = run_scenario(sc, DATA)  # None for healthy-state runs (analysed in step 13)
        if summary is not None:  # same per_run.csv as a testbed run
            write_per_run([summary], DATA / run_id / "per_run.csv")
        return scenario, run_id, "ok", ""
    except Exception as error:  # reported in progress.csv; the batch goes on
        return scenario, run_id, "failed", f"{type(error).__name__}: {error}"


def run_simulator(batch: Path, order: list[str]) -> None:
    commit = git_commit()
    progress = read_csv(batch / "progress.csv")
    done = {row["scenario"] for row in progress}
    todo = [s for s in order if s not in done]
    for scenario in todo:  # folders of a killed batch: keep, rename, simulate again
        run_id = make_run_id("sim", load_scenario(Path(scenario)).scenario_id)
        for leftover in (DATA / run_id, DATA / f"{run_id}_ext"):
            if leftover.exists():
                leftover.rename(failed_dir(leftover))
    with Pool() as pool:
        for n, (scenario, run_id, status, flags) in enumerate(pool.imap_unordered(run_sim_job, todo), len(done) + 1):
            append_progress(batch, progress_row(run_id, scenario, status, flags, commit))
            print(f"[{n}/{len(order)}] {run_id} {status}" + (f" ({flags})" if flags else ""), flush=True)
    report(read_csv(batch / "progress.csv"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("env", choices=("tb", "sim"))
    parser.add_argument("name", help="batch name: data/batches/<name>/")
    parser.add_argument("scenarios", nargs="+", type=Path, help="scenario files or folders")
    parser.add_argument("--seed", type=int, help="shuffle seed (testbed, required for a new batch)")
    parser.add_argument("--spawn", action="store_true", help="testbed: plain processes (development)")
    args = parser.parse_args()
    batch = DATA / "batches" / args.name
    files = scenario_files(args.scenarios)
    if args.env == "tb" and args.seed is None and not (batch / "order.csv").exists():
        raise SystemExit("a new testbed batch needs --seed (the shuffle seed)")
    if args.env == "tb" and args.spawn:
        print("--spawn: CPU governor not checked (development only)")
    elif args.env == "tb" and (problem := governor_problem()):
        raise SystemExit(f"{problem}: run `sudo cpupower frequency-set -g performance` first")
    if not (batch / "order.csv").exists():  # new batch: never take over folders it did not create
        in_the_way = folders_in_the_way(files, args.env)
        if in_the_way:
            raise SystemExit(f"{len(in_the_way)} run folders with this batch's run_ids already exist in "
                             f"{DATA}/ (move them away first): " + ", ".join(in_the_way[:10])
                             + (" …" if len(in_the_way) > 10 else ""))
    order = write_order(batch, files, args.env, args.seed if args.env == "tb" else None)
    if args.env == "tb":
        run_testbed(batch, order, args.spawn)
    else:
        run_simulator(batch, order)


if __name__ == "__main__":
    main()
