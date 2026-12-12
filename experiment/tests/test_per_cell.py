"""Step 13a: per-run extra values, Kaplan–Meier quantiles, per-cell table, scenario picker."""

import pandas as pd
import pytest

from analysis.per_cell import cell_row, extra_values, km_quantile
from analysis.pick_scenarios import baseline_cells, pick_a, pick_b, pick_c
from common.logs import TABLES, write_table
from common.scenario import Scenario


def test_km_quantile_lower_middle_and_censoring():
    ttrs = [5, 1, 3, None, 2, 4, None, 6, 7, 8]  # 8 of 10 recovered
    assert km_quantile(ttrs, 0.5) == 5  # ⌈5⌉ = 5th smallest of 1..8
    assert km_quantile(ttrs, 0.25) == 3
    assert km_quantile(ttrs, 0.75) == 8
    assert km_quantile([1, None, None, None, None], 0.5) is None  # fewer than half recovered: censored
    assert km_quantile([None, 2, None, 4, 1], 0.5) == 4  # ⌈2.5⌉ = 3rd smallest of 1, 2, 4


def test_extra_values_from_raw_tables(tmp_path):
    sc = Scenario(scenario_id="baseline_trigger_rho80_d20_s01", kind="trigger", config="baseline",
                  seed=1, rho=0.8, slowdown_s=20)
    seconds = 175  # 30 + 20 + 120 + 5
    backend = [dict.fromkeys(TABLES["backend_per_second"], 0) | {"t": t, "in_system": t,
               "expired_work_s": 1.0 if 30 <= t < 170 else 9.0} for t in range(seconds)]
    client = [dict.fromkeys(TABLES["client_per_second"], 0) | {"t": t, "attempts_original": 80,
              "attempts_retry": 200 if t >= 140 else 0, "budget_tokens": ""} for t in range(seconds)]
    write_table(tmp_path, "backend_per_second", backend)
    write_table(tmp_path, "client_per_second", client)
    values = extra_values(tmp_path, sc)
    assert values["n_end_slowdown"] == 49  # row t = 49 holds N at time 50 (end of the slowdown)
    assert values["wasted_work"] == round(140 / (4 * 140), 4)  # only t = 30 … 169 count
    assert values["attempts_last30"] == 280.0  # t = 140 … 169


def test_cell_row_counts_and_medians():
    runs = pd.DataFrame({"outcome": ["recovered"] * 3 + ["metastability_consistent"],
                         "recovered": [True, True, True, False], "ttr_s": [2.0, 4.0, 3.0, float("nan")],
                         "amplification": [1.0, 2.0, 3.0, 4.0], "wasted_work": [0.1] * 4,
                         "n_end_slowdown": [10, 20, 30, 40], "attempts_last30": [1.0] * 4,
                         "forwarded_last30": [1.0] * 4})
    row = cell_row(runs)
    assert row["recovered"] == 3 and row["metastability_consistent"] == 1 and row["share_recovered"] == 0.75
    assert row["ttr_median"] == 3.0 and row["ttr_p75"] == 4.0
    assert row["amplification_median"] == 2.5 and row["n_end_slowdown_median"] == 25


def cells(rows):
    return baseline_cells(pd.DataFrame(
        [{"config": "baseline", "rho": r, "slowdown_s": d, "runs": 10, "share_recovered": (10 - s) / 10,
          "n_end_slowdown_median": n} for r, d, s, n in rows]))


def test_pick_a_prefers_2s_else_longest_shorter():
    assert pick_a(cells([(0.6, 1, 0, 0), (0.6, 2, 0, 0), (0.6, 5, 0, 0)]))["slowdown_s"] == 2
    assert pick_a(cells([(0.6, 1, 0, 0), (0.6, 2, 1, 0)]))["slowdown_s"] == 1
    assert pick_a(cells([(0.6, 1, 2, 0), (0.6, 2, 3, 0)])) is None


def test_pick_b_closest_to_half_then_load_then_duration():
    b = pick_b(cells([(0.9, 2, 5, 0), (0.6, 10, 5, 0), (0.7, 5, 4, 0)]))
    assert (b["rho"], b["slowdown_s"]) == (0.6, 10)  # both 5/10; 0.6 is closer to 0.7 than 0.9
    b = pick_b(cells([(0.6, 10, 5, 0), (0.8, 5, 5, 0)]))
    assert (b["rho"], b["slowdown_s"]) == (0.8, 5)  # 0.6 and 0.8 equally close to 0.7 → shorter D
    b = pick_b(cells([(0.8, 5, 5, 0), (0.6, 10, 5, 0), (0.7, 10, 5, 0), (0.7, 5, 5, 0)]))
    assert (b["rho"], b["slowdown_s"]) == (0.7, 5)
    assert pick_b(cells([(0.7, 5, 2, 0), (0.7, 10, 8, 0)])) is None


def test_pick_c_prefers_80_20_else_lowest_load_shortest_duration():
    mu_t = 97.44
    rows = [(0.8, 20, 10, 4000), (0.8, 10, 10, 1500), (0.9, 10, 10, 2000)]
    assert (lambda c: (c["rho"], c["slowdown_s"]))(pick_c(cells(rows), mu_t)) == (0.8, 20)
    rows = [(0.8, 20, 9, 4000), (0.9, 20, 10, 5000), (0.9, 10, 10, 2000), (0.8, 5, 10, 400)]
    assert (lambda c: (c["rho"], c["slowdown_s"]))(pick_c(cells(rows), mu_t)) == (0.9, 10)
    assert pick_c(cells([(0.8, 20, 10, 200)]), mu_t) is None  # backlog below 3 × μT


def test_counted_runs_take_ok_lines_only_and_skip_extended_runs(tmp_path, monkeypatch):
    import analysis.per_cell as pc
    monkeypatch.setattr(pc, "DATA", tmp_path)
    batch = tmp_path / "batches" / "b"
    batch.mkdir(parents=True)
    (batch / "progress.csv").write_text(
        "run_id,scenario,status,flags,finished_at,git_commit\n"
        "tb_x_s01,x,flagged,f,,\n"
        "tb_x_s01_rerun1,x,ok,,,\n"
        "tb_y_s01,y,given_up,f,,\n"
        "tb_x_s01_rerun1_ext,x,ok,,,\n")
    assert pc.counted_runs("b") == ["tb_x_s01_rerun1"]
