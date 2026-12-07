"""Analytical model (plan/04, A3' since 2026-12-07): predictions per grid cell.

Fluid model, no randomness. For each configuration × load × slowdown duration:
backlog B at the end of the slowdown, critical slowdown duration D*, when requests
start timing out (t_s) and when retries start arriving (t_r), attempt rate when
stuck (attempts_stuck), stuck or not, drain time. Deadline drop and the pair get only "recovers"
(plan/04 has no formula for them).

    uv run python -m analysis.model --mu 100 --out data/model_predictions_mu100.csv    # development

Before the main runs: run with the calibrated μ into results/ and commit that file
(prediction fixed beforehand, plan/11 step 8):

    uv run python -m analysis.model --mu <calibrated> --out results/model_predictions.csv

attempts_stuck = client attempt rate when stuck for that configuration (plan/04):
λ(1 + R) baseline (= A_stuck), λ(1 + b) budget, λ without retries.
"""

import argparse
import csv
import warnings
from pathlib import Path

from common.scenario import Scenario, make_scenario_id

CONFIGS = ("baseline", "no_retry", "budget", "deadline_drop", "budget_deadline_drop")
LOADS = (0.5, 0.6, 0.7, 0.8, 0.9)
DURATIONS_S = (1, 2, 5, 10, 20, 40)
FIELDS = ("config", "rho", "slowdown_s", "mu", "lambda", "B", "D_star", "t_s", "t_r", "attempts_stuck", "stuck", "drain_s")


def cell(config: str, rho: float, slowdown_s: float) -> Scenario:
    """The scenario of a grid cell: frozen parameters (T, R, backoff, b, k) come from the schema defaults."""
    with warnings.catch_warnings():  # the "ρ ≤ 1/k" warning is for scenario files; the model handles it below
        warnings.simplefilter("ignore", UserWarning)
        return Scenario(scenario_id=make_scenario_id(config, "trigger", rho, slowdown_s, 0),
                        kind="trigger", config=config, seed=0, rho=rho, slowdown_s=slowdown_s)


def in_range(s: Scenario) -> bool:
    """The model applies for 1/k < ρ < 1 (plan/04)."""
    return 1 / s.slowdown_factor < s.rho < 1


def timeout_start(s: Scenario) -> float:
    """t_s = T / (kρ − 1): from here on every arriving request waits longer than T."""
    return s.timeout_s / (s.slowdown_factor * s.rho - 1)


def retry_rounds(s: Scenario) -> list[float]:
    """τ_j = t_s + Σ_{i ≤ j} (T + ½·backoff_i): retry round j starts arriving (A3')."""
    taus, t = [], timeout_start(s)
    for backoff_ms in s.backoff_ms:
        t += s.timeout_s + backoff_ms / 2000
        taus.append(t)
    return taus


def growth_segments(s: Scenario, mu: float) -> list[tuple[float, float]]:
    """(start time, growth rate of N) pieces during the slowdown; N grows faster after each retry round."""
    lam = s.rho * mu
    segments = [(0.0, lam - mu / s.slowdown_factor)]
    if s.config == "baseline":
        segments += [(tau, lam) for tau in retry_rounds(s)]  # each round adds another λ per second
    elif s.config == "budget":
        segments += [(retry_rounds(s)[0], s.budget_ratio * lam)]  # all retries together capped at b·λ
    return segments


def backlog(s: Scenario, mu: float) -> float:
    """B = N at the end of the slowdown: sum over pieces of rate × time the piece was active."""
    return sum(rate * max(0.0, s.slowdown_s - start) for start, rate in growth_segments(s, mu))


def critical_duration(s: Scenario, mu: float) -> float:
    """D*: the shortest slowdown whose backlog reaches μT (exact, piece by piece)."""
    threshold = mu * s.timeout_s
    starts = [start for start, _ in growth_segments(s, mu)] + [float("inf")]
    n, rate = 0.0, 0.0
    for (start, extra), end in zip(growth_segments(s, mu), starts[1:]):
        rate += extra
        if n + rate * (end - start) >= threshold:
            return start + (threshold - n) / rate
        n += rate * (end - start)
    raise AssertionError("unreachable: the last piece never ends")


def predict(s: Scenario, mu: float) -> dict:
    """One row of model_predictions.csv (plan/04; empty = not applicable)."""
    lam = s.rho * mu
    row = dict.fromkeys(FIELDS, "")
    row.update(config=s.config, rho=s.rho, slowdown_s=s.slowdown_s, mu=mu, **{"lambda": lam})
    if s.config in ("deadline_drop", "budget_deadline_drop"):
        row["stuck"] = False  # predicted to recover; no formula for backlog or times
        return row
    if not in_range(s):  # ρ ≤ 1/k: the slowed backend still keeps up, no backlog
        row.update(B=0.0, stuck=False, drain_s=0.0)
        return row

    threshold = mu * s.timeout_s
    retry_ratio = {"baseline": s.max_retries, "budget": s.budget_ratio, "no_retry": 0}[s.config]
    attempts_stuck = lam * (1 + retry_ratio)
    b = backlog(s, mu)
    stuck = b > threshold and attempts_stuck > mu
    if stuck:
        drain = ""  # never drains
    elif b <= threshold:
        drain = 0.0  # nothing to drain
    else:  # backlog above μT, but attempts below capacity: drains at μ − attempts
        drain = (b - threshold) / (mu - attempts_stuck)
    t_s = timeout_start(s)
    row.update(B=round(b, 3), D_star=round(critical_duration(s, mu), 4), t_s=round(t_s, 4),
               t_r=round(t_s + s.timeout_s, 4), attempts_stuck=attempts_stuck, stuck=stuck,
               drain_s="" if drain == "" else round(drain, 3))
    return row


def predict_grid(mu: float) -> list[dict]:
    return [predict(cell(config, rho, d), mu) for config in CONFIGS for rho in LOADS for d in DURATIONS_S]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mu", type=float, required=True, help="capacity: 100 (design) or the calibrated value")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = predict_grid(args.mu)
    with open(args.out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} cells → {args.out}")


if __name__ == "__main__":
    main()
