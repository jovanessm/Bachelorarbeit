"""Per-run and per-cell tables of a batch (plan/11 step 13a, decided 2026-12-12).

    cd experiment
    uv run python -m analysis.per_cell sim grid      # → results/sim_per_run.csv, results/sim_per_cell.csv

Counted runs = the batch's progress.csv lines with status ok (trigger runs only; healthy runs: H4).
Per run: the run's per_run.csv row (with the extended result) plus three values from the raw tables:
- n_end_slowdown: backend N at the end of the slowdown (row t = slowdown end − 1, snapshot rule)
- wasted_work: Σ expired_work_s from the trigger to the end of the observation window ÷ (c × (D + 120 s)),
  the share of worker capacity spent on requests whose deadline had passed
- attempts_last30: mean client attempts/s (original + retry) over the last 30 s of the observation window
Per cell (configuration × load × duration): counts per outcome class, share recovered within 120 s,
time to recovery quantiles by the Kaplan–Meier convention (empty = censored), medians of the rest.
"""

import argparse
import csv
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.per_run import LAST_S, OUTCOMES, PER_RUN_FIELDS, load_table, series
from common.logs import read_metadata
from common.scenario import Scenario

DATA = Path("data")
RESULTS = Path("results")
EXTRA_FIELDS = ("n_end_slowdown", "wasted_work", "attempts_last30")
CELL = ["config", "rho", "slowdown_s"]


def km_quantile(ttrs: list[float | None], q: float) -> float | None:
    """q-quantile of the time to recovery with non-recoveries (None) slower than any recovery:
    the ⌈q·n⌉-th smallest recovery time, or None (censored) if fewer runs recovered."""
    k = math.ceil(q * len(ttrs))
    recovered = sorted(t for t in ttrs if t is not None)
    return recovered[k - 1] if k <= len(recovered) else None


def extra_values(run_dir: Path, scenario: Scenario) -> dict:
    """The three per-run values that per_run.csv does not have."""
    trigger = int(scenario.trigger_at_s)
    slowdown_end = int(scenario.trigger_at_s + scenario.slowdown_s)
    observe_end = int(slowdown_end + scenario.observe_s)
    backend = load_table(run_dir, "backend_per_second")
    client = load_table(run_dir, "client_per_second")
    n_end = series(backend, "in_system", slowdown_end - 1, slowdown_end)[0]
    expired = series(backend, "expired_work_s", trigger, observe_end).sum()
    last = (observe_end - LAST_S, observe_end)
    attempts = series(client, "attempts_original", *last) + series(client, "attempts_retry", *last)
    return {"n_end_slowdown": int(n_end),
            "wasted_work": round(float(expired / (scenario.workers * (observe_end - trigger))), 4),
            "attempts_last30": round(float(attempts.mean()), 3)}


def counted_runs(batch: str) -> list[str]:
    with open(DATA / "batches" / batch / "progress.csv", newline="") as f:
        return [row["run_id"] for row in csv.DictReader(f)
                if row["status"] == "ok" and "_ext" not in row["run_id"]]  # extended runs are in their base row


def per_run_table(run_ids: list[str]) -> pd.DataFrame:
    rows = []
    for run_id in run_ids:
        run_dir = DATA / run_id
        with warnings.catch_warnings():  # the ρ = 0.5 cells warn "no backlog predicted": expected here
            warnings.simplefilter("ignore", UserWarning)
            scenario = Scenario.model_validate(read_metadata(run_dir)["scenario"])
        if scenario.kind != "trigger":
            continue
        with open(run_dir / "per_run.csv", newline="") as f:
            row = next(csv.DictReader(f))
        rows.append({**row, **extra_values(run_dir, scenario)})
    frame = pd.DataFrame(rows, columns=list(PER_RUN_FIELDS) + list(EXTRA_FIELDS))
    for column in ("rho", "slowdown_s", "seed", "ttr_s", "amplification", "forwarded_last30"):
        frame[column] = pd.to_numeric(frame[column].replace("", np.nan))
    frame["recovered"] = frame["recovered"] == "True"
    return frame.sort_values(CELL + ["seed"]).reset_index(drop=True)


def cell_row(runs: pd.DataFrame) -> dict:
    ttrs = [None if np.isnan(t) else float(t) for t in runs["ttr_s"]]
    row = {"runs": len(runs), **{o: int((runs["outcome"] == o).sum()) for o in OUTCOMES},
           "share_recovered": round(float(runs["recovered"].mean()), 3)}
    for name, q in (("ttr_median", 0.5), ("ttr_p25", 0.25), ("ttr_p75", 0.75)):
        value = km_quantile(ttrs, q)
        row[name] = "" if value is None else value
    for column in ("amplification", "wasted_work", "n_end_slowdown", "attempts_last30", "forwarded_last30"):
        row[f"{column}_median"] = round(float(runs[column].astype(float).median()), 4)
    return row


def per_cell_table(per_run: pd.DataFrame) -> pd.DataFrame:
    rows = [{**dict(zip(CELL, key)), **cell_row(group)} for key, group in per_run.groupby(CELL, sort=True)]
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("env", choices=("sim", "tb"))
    parser.add_argument("batch")
    args = parser.parse_args()
    per_run = per_run_table(counted_runs(args.batch))
    cells = per_cell_table(per_run)
    RESULTS.mkdir(exist_ok=True)
    per_run.to_csv(RESULTS / f"{args.env}_per_run.csv", index=False)
    cells.to_csv(RESULTS / f"{args.env}_per_cell.csv", index=False)
    print(f"{len(per_run)} trigger runs, {len(cells)} cells → results/{args.env}_per_run.csv, results/{args.env}_per_cell.csv")


if __name__ == "__main__":
    main()
