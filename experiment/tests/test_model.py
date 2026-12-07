"""Step 8: model predictions match the tables in plan/04 (A3', 2026-12-07)."""

import pytest

from analysis.model import (
    CONFIGS, DURATIONS_S, FIELDS, LOADS, backlog, cell, critical_duration, predict, predict_grid, retry_rounds,
    timeout_start,
)

MU = 100

# plan/04 table: ρ → (t_s, t_r, τ1, τ2, τ3, D* no-retry, D* baseline, D* budget)
TABLE = {
    0.6: (5.0, 6.0, 6.05, 7.15, 8.35, 10.0, 6.6, 7.8),
    0.7: (2.5, 3.5, 3.55, 4.65, 5.85, 5.0, 3.9, 4.4),
    0.8: (1.67, 2.67, 2.72, 3.82, 5.02, 3.3, 2.9, 3.1),
    0.9: (1.25, 2.25, 2.3, 3.4, 4.6, 2.5, 2.4, 2.4),
}


@pytest.mark.parametrize("rho", TABLE)
def test_timeline_and_critical_duration_match_plan_04(rho):
    t_s, t_r, *taus, d_no_retry, d_baseline, d_budget = TABLE[rho]
    s = cell("baseline", rho, 20)
    assert timeout_start(s) == pytest.approx(t_s, abs=0.005)
    assert predict(s, MU)["t_r"] == pytest.approx(t_r, abs=0.005)
    assert retry_rounds(s) == pytest.approx(taus, abs=0.005)
    # plan/04 rounds D* to one decimal (0.8: 10/3 → 3.3)
    assert critical_duration(cell("no_retry", rho, 20), MU) == pytest.approx(d_no_retry, abs=0.05)
    assert critical_duration(s, MU) == pytest.approx(d_baseline, abs=0.05)
    assert critical_duration(cell("budget", rho, 20), MU) == pytest.approx(d_budget, abs=0.05)


def test_no_retry_critical_duration_is_the_closed_form():
    for rho in (0.6, 0.7, 0.8, 0.9):
        assert critical_duration(cell("no_retry", rho, 20), MU) == pytest.approx(1 / (rho - 0.5))


def test_backlog_at_80_percent_20_s_matches_plan_04():
    assert backlog(cell("no_retry", 0.8, 20), MU) == pytest.approx(600)
    assert backlog(cell("budget", 0.8, 20), MU) == pytest.approx(877, abs=1)
    assert backlog(cell("baseline", 0.8, 20), MU) == pytest.approx(4476, abs=1)


def test_backlog_reaches_muT_exactly_at_D_star():
    for config in ("baseline", "budget", "no_retry"):
        d = critical_duration(cell(config, 0.7, 20), MU)
        assert backlog(cell(config, 0.7, d), MU) == pytest.approx(MU * 1.0)


def test_no_retry_drain_time_is_25_s():
    # plan/04: B = 600, (600 − 100) / (100 − 80) = 25 s
    row = predict(cell("no_retry", 0.8, 20), MU)
    assert (row["stuck"], row["drain_s"]) == (False, 25.0)


def test_stuck_rules():
    assert predict(cell("baseline", 0.8, 20), MU)["stuck"] is True
    assert predict(cell("baseline", 0.8, 2), MU)["stuck"] is False  # D < D* = 2.9 s
    # budget: λ(1 + b) = 108 > μ at 90% → stuck; 96 < μ at 80% → drains slowly
    assert predict(cell("budget", 0.9, 20), MU)["stuck"] is True
    row = predict(cell("budget", 0.8, 20), MU)
    assert row["stuck"] is False and row["drain_s"] == pytest.approx((877 - 100) / (100 - 96), abs=0.5)


def test_drain_is_empty_when_stuck_and_zero_without_backlog():
    assert predict(cell("baseline", 0.8, 20), MU)["drain_s"] == ""
    assert predict(cell("baseline", 0.6, 2), MU)["drain_s"] == 0.0


def test_outside_the_model_range():
    row = predict(cell("baseline", 0.5, 20), MU)  # ρ = 1/k
    assert (row["B"], row["stuck"], row["drain_s"]) == (0.0, False, 0.0)
    assert row["D_star"] == row["t_s"] == row["t_r"] == ""


def test_deadline_drop_and_pair_only_recover():
    for config in ("deadline_drop", "budget_deadline_drop"):
        row = predict(cell(config, 0.9, 40), MU)
        assert row["stuck"] is False
        assert all(row[f] == "" for f in ("B", "D_star", "t_s", "t_r", "attempts_stuck", "drain_s"))


def test_grid_has_150_cells_with_all_columns():
    rows = predict_grid(MU)
    assert len(rows) == len(CONFIGS) * len(LOADS) * len(DURATIONS_S) == 150
    assert all(tuple(r) == FIELDS for r in rows)


def test_mu_is_an_input():
    # D* does not depend on μ (it cancels); B and drain times do
    a, b = predict(cell("baseline", 0.8, 20), 100), predict(cell("baseline", 0.8, 20), 97.5)
    assert a["D_star"] == pytest.approx(b["D_star"], abs=1e-3)
    assert a["B"] != b["B"]


def test_attempts_stuck_per_configuration():
    # plan/04: λ(1 + R) baseline, λ(1 + b) budget, λ without retries; empty outside 1/k < ρ < 1
    assert predict(cell("baseline", 0.8, 20), MU)["attempts_stuck"] == pytest.approx(320)
    assert predict(cell("budget", 0.8, 20), MU)["attempts_stuck"] == pytest.approx(96)
    assert predict(cell("no_retry", 0.8, 20), MU)["attempts_stuck"] == pytest.approx(80)
    assert predict(cell("baseline", 0.5, 20), MU)["attempts_stuck"] == ""
