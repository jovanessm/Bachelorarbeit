"""Per-run summary and outcome class of one trigger run (plan/01, decided 2026-12-01).

Reads the CSV tables of one run folder, computes goodput per second, the
pre-trigger level, recovery and time to recovery, amplification and the
"stuck" criteria over the last 30 s of the observation window, and classifies
the run. Healthy-state runs are analysed in step 13.
"""

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # files only, no window
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from analysis.per_second import goodput_per_second  # noqa: E402
from common.logs import TABLES, read_table  # noqa: E402
from common.scenario import Scenario  # noqa: E402

RECOVERED_SHARE = 0.9  # 5 s mean goodput ≥ 90% of the pre-trigger level
WINDOW_S = 5
LAST_S = 30  # stuck criteria over the last 30 s of the observation window

PER_RUN_FIELDS = (
    "run_id", "config", "rho", "slowdown_s", "seed", "pre_trigger_goodput", "recovered", "ttr_s",
    "amplification", "forwarded_last30", "n_trend_last30", "n_min_last30", "outcome",
)
OUTCOMES = ("recovered", "slow_recovery", "metastability_consistent", "not_extended", "unexplained")


def load_table(run_dir: Path, table: str) -> pd.DataFrame:
    """One run table as numbers (column check by common.logs)."""
    frame = pd.DataFrame(read_table(run_dir, table), columns=TABLES[table])  # keeps the columns when empty
    for column in frame.columns:
        if column not in ("run_id", "outcome"):  # budget_tokens: numbers, empty without a budget
            frame[column] = pd.to_numeric(frame[column].replace("", np.nan))  # empty cell = no value
    return frame


def series(frame: pd.DataFrame, column: str, start: int, end: int) -> np.ndarray:
    """Values of a per-second column for t = start … end − 1; every second must be there."""
    rows = frame[(frame["t"] >= start) & (frame["t"] < end)].sort_values("t")
    if list(rows["t"]) != list(range(start, end)):
        raise ValueError(f"invalid run: {column} does not cover every second {start}–{end - 1}")
    return rows[column].to_numpy(dtype=float)


def classify(recovered: bool, n_trend: float, forwarded: float, n_min: float, mu: float, timeout_s: float,
             extended_recovered: bool | None) -> str:
    """Outcome class; rules applied in this order (decided 2026-12-01)."""
    if recovered:
        return "recovered"
    if n_trend < 0:
        return "slow_recovery"
    if forwarded < mu:
        return "unexplained"
    if n_min > mu * timeout_s:
        if extended_recovered is None:
            return "not_extended"
        return "slow_recovery" if extended_recovered else "metastability_consistent"
    return "unexplained"


def summarize_run(run_dir: Path, run_id: str, scenario: Scenario, mu: float,
                  extended_recovered: bool | None = None) -> dict:
    """Per-run summary row (fields as in PER_RUN_FIELDS)."""
    if scenario.kind != "trigger":
        raise ValueError("step 5 analyses trigger runs only")
    slowdown_end = scenario.trigger_at_s + scenario.slowdown_s
    observe_end = slowdown_end + scenario.observe_s
    if slowdown_end != int(slowdown_end) or observe_end != int(observe_end):
        raise ValueError("timeline must be in whole seconds")
    slowdown_end, observe_end = int(slowdown_end), int(observe_end)

    attempts = load_table(run_dir, "client_attempts")
    goodput = goodput_per_second(attempts, observe_end)

    ref_start, ref_end = (int(x) for x in scenario.reference_window_s)
    pre = float(goodput[ref_start:ref_end].mean())
    if pre == 0:  # nothing succeeded before the trigger: the run is broken, not "recovered"
        raise ValueError("invalid run: pre-trigger goodput is 0")

    ttr_s = None
    for start in range(slowdown_end, observe_end - WINDOW_S + 1):  # windows stay inside the window
        if goodput[start:start + WINDOW_S].mean() >= RECOVERED_SHARE * pre:
            ttr_s = start - slowdown_end
            break

    originals = attempts[attempts["attempt"] == 0]
    chosen = originals[(originals["send_ts"] >= scenario.trigger_at_s) & (originals["send_ts"] < observe_end)]
    chosen_ids = set(chosen["request_id"])
    amplification = attempts["request_id"].isin(chosen_ids).sum() / len(chosen_ids) if chosen_ids else float("nan")

    gateway = load_table(run_dir, "gateway_per_second")
    backend = load_table(run_dir, "backend_per_second")
    last = (observe_end - LAST_S, observe_end)
    forwarded = float((series(gateway, "forwarded_original", *last) + series(gateway, "forwarded_retry", *last)).mean())
    n = series(backend, "in_system", *last)
    # rounded as reported in per_run.csv, so a flat N is not judged negative by floating-point noise
    n_trend = round(float(np.polyfit(np.arange(len(n)), n, 1)[0]), 4)
    n_min = float(n.min())

    outcome = classify(ttr_s is not None, n_trend, forwarded, n_min, mu, scenario.timeout_s, extended_recovered)
    return {
        "run_id": run_id, "config": scenario.config, "rho": scenario.rho, "slowdown_s": scenario.slowdown_s,
        "seed": scenario.seed, "pre_trigger_goodput": round(pre, 3), "recovered": ttr_s is not None,
        "ttr_s": "" if ttr_s is None else ttr_s, "amplification": round(float(amplification), 4),
        "forwarded_last30": round(forwarded, 3), "n_trend_last30": n_trend,
        "n_min_last30": round(n_min, 3), "outcome": outcome,
    }


def write_per_run(rows: list[dict], path: Path) -> None:
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=PER_RUN_FIELDS, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def plot_run(run_dir: Path, scenario: Scenario, summary: dict, mu: float) -> Path:
    """Goodput, attempts/s and N over time, slowdown shaded; saved as run.png in the run folder."""
    slowdown_end = int(scenario.trigger_at_s + scenario.slowdown_s)
    observe_end = int(slowdown_end + scenario.observe_s)
    goodput = goodput_per_second(load_table(run_dir, "client_attempts"), observe_end)
    client = load_table(run_dir, "client_per_second").sort_values("t")
    backend = load_table(run_dir, "backend_per_second").sort_values("t")

    fig, axes = plt.subplots(3, 1, figsize=(9, 7), sharex=True)
    axes[0].plot(np.arange(observe_end), goodput)
    axes[0].axhline(RECOVERED_SHARE * summary["pre_trigger_goodput"], linestyle="--", color="gray")
    axes[0].set_ylabel("goodput (req/s)")
    axes[1].plot(client["t"], client["attempts_original"] + client["attempts_retry"])
    axes[1].set_ylabel("attempts/s")
    axes[2].plot(backend["t"], backend["in_system"])
    axes[2].axhline(mu * scenario.timeout_s, linestyle="--", color="gray")
    axes[2].set_ylabel("N (backend)")
    axes[2].set_xlabel("time since run start (s)")
    for ax in axes:
        ax.axvspan(scenario.trigger_at_s, slowdown_end, color="orange", alpha=0.2)
    axes[0].set_title(f"{summary['run_id']}: {summary['outcome']}")
    fig.tight_layout()
    path = run_dir / "run.png"
    fig.savefig(path)
    plt.close(fig)
    return path
