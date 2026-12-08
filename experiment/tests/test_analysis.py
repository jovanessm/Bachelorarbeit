"""Step 5: per-second goodput, per-run summary and outcome class on hand-made runs."""

import numpy as np
import pandas as pd
import pytest

from analysis.per_run import plot_run, summarize_run, write_per_run
from analysis.per_second import goodput_per_second
from common.logs import TABLES, write_table
from common.scenario import Scenario

MU = 100  # μT = 100 with T = 1 s
SCENARIO = Scenario(scenario_id="baseline_trigger_rho80_d20_s01", kind="trigger", config="baseline",
                    seed=1, rho=0.8, slowdown_s=20)
# Timeline: trigger at 30 s, slowdown ends at 50 s, observation ends at 170 s, grace until 175 s.
END = 175


def make_run(run_dir, goodput, failed, forwarded, n):
    """Synthetic run folder. Per second t: goodput(t) originals succeed at once;
    failed(t) originals time out 4 times (never succeed); gateway forwards forwarded(t)/s;
    the backend has n(t) requests in system."""
    attempts, rid = [], 0
    for t in range(170):
        for _ in range(goodput(t)):
            attempts.append(dict(request_id=rid, attempt=0, send_ts=t + 0.1, deadline_ts=t + 1.1,
                                 end_ts=t + 0.2, outcome="ok", latency_ms=100.0))
            rid += 1
        for _ in range(failed(t)):
            for a in range(4):  # retries keep going into the grace period
                send = t + 0.1 + 1.05 * a
                attempts.append(dict(request_id=rid, attempt=a, send_ts=send, deadline_ts=send + 1,
                                     end_ts=send + 1, outcome="timeout", latency_ms=1000.0))
            rid += 1
    for row in attempts:
        row["run_id"] = "tb_test"
    write_table(run_dir, "client_attempts", attempts)

    def zeros(table, **values):
        return [{**{c: 0 for c in TABLES[table]}, "t": t, **{k: f(t) for k, f in values.items()}} for t in range(END)]

    write_table(run_dir, "gateway_per_second", zeros("gateway_per_second", forwarded_original=forwarded))
    write_table(run_dir, "backend_per_second", zeros("backend_per_second", in_system=n))
    write_table(run_dir, "client_per_second",
                [{**r, "budget_tokens": ""} for r in zeros("client_per_second", attempts_original=goodput)])
    return run_dir


def before_after(before, after):
    return lambda t: before if t < 30 else after


def summary(tmp_path, extended_recovered=None, **run):
    make_run(tmp_path, **run)
    return summarize_run(tmp_path, "tb_test", SCENARIO, MU, extended_recovered)


def test_goodput_counts_unique_originals_ok_before_deadline_in_second_of_success():
    attempts = pd.DataFrame([
        dict(request_id=0, attempt=0, deadline_ts=3.0, end_ts=2.5, outcome="ok"),
        dict(request_id=1, attempt=0, deadline_ts=3.0, end_ts=2.1, outcome="error"),
        dict(request_id=1, attempt=1, deadline_ts=4.0, end_ts=3.2, outcome="ok"),
        dict(request_id=2, attempt=0, deadline_ts=1.0, end_ts=1.5, outcome="ok"),  # after its deadline
        dict(request_id=3, attempt=0, deadline_ts=1.0, end_ts=1.0, outcome="timeout"),
    ])
    assert list(goodput_per_second(attempts, 4)) == [0, 0, 1, 1]


def test_recovered(tmp_path):
    # 80/s before, 40/s during the slowdown, 0/s for 3 s, then 80/s again → recovers 3 s after the slowdown.
    s = summary(tmp_path, goodput=lambda t: 80 if t < 30 or t >= 53 else (40 if t < 50 else 0),
                failed=lambda t: 0, forwarded=lambda t: 80, n=lambda t: 5)
    assert (s["outcome"], s["recovered"], s["ttr_s"], s["pre_trigger_goodput"]) == ("recovered", True, 3, 80.0)
    assert s["amplification"] == 1.0


def stuck(**changes):
    run = dict(goodput=before_after(80, 10), failed=before_after(0, 70),
               forwarded=lambda t: 300, n=lambda t: 400 + 0.5 * t)
    return {**run, **changes}


def test_stuck_without_extended_run_is_not_extended(tmp_path):
    s = summary(tmp_path, **stuck())
    assert (s["outcome"], s["recovered"], s["ttr_s"]) == ("not_extended", False, "")
    assert s["amplification"] == pytest.approx((10 * 1 + 70 * 4) / 80)  # grace-period retries included
    assert (s["forwarded_last30"], s["n_trend_last30"], s["n_min_last30"]) == (300.0, pytest.approx(0.5), 470.0)


def test_slow_recovery_when_backlog_shrinks(tmp_path):
    s = summary(tmp_path, **stuck(n=lambda t: 2000 - 10 * t))
    assert s["outcome"] == "slow_recovery"


def test_unexplained_when_too_little_reaches_the_backend(tmp_path):
    s = summary(tmp_path, **stuck(forwarded=lambda t: 50, n=lambda t: 500))
    assert s["outcome"] == "unexplained"


def test_unexplained_when_N_dips_below_muT(tmp_path):
    s = summary(tmp_path, **stuck(n=lambda t: 50 if t == 150 else 150 + (t - 140)))
    assert s["n_trend_last30"] >= 0 and s["n_min_last30"] == 50
    assert s["outcome"] == "unexplained"


@pytest.mark.parametrize("extended_recovered, outcome", [(False, "metastability_consistent"), (True, "slow_recovery")])
def test_extended_run_result(tmp_path, extended_recovered, outcome):
    assert summary(tmp_path, extended_recovered, **stuck())["outcome"] == outcome


def test_recovery_windows_stay_inside_the_observation_window(tmp_path):
    # Goodput comes back only at 166 s: no 5 s window inside 50–169 s reaches 90%; grace seconds must not count.
    s = summary(tmp_path, **stuck(goodput=lambda t: 80 if t < 30 or t >= 166 else 0))
    assert s["recovered"] is False


def test_per_run_csv_and_plot(tmp_path):
    s = summary(tmp_path, **stuck())
    write_per_run([s], tmp_path / "per_run.csv")
    assert pd.read_csv(tmp_path / "per_run.csv").loc[0, "outcome"] == "not_extended"
    assert plot_run(tmp_path, SCENARIO, s, MU).stat().st_size > 0


def test_healthy_runs_are_rejected(tmp_path):
    healthy = Scenario(scenario_id="baseline_healthy_rho60_s01", kind="healthy", config="baseline", seed=1, rho=0.6)
    with pytest.raises(ValueError):
        summarize_run(tmp_path, "x", healthy, MU)


# Boundaries (verification 2026-12-01)

def test_last_allowed_window_start(tmp_path):
    # last start = slowdown end (50) + 115 = 165: goodput back from 165 on → recovered, ttr 115
    s = summary(tmp_path, **stuck(goodput=lambda t: 80 if t < 30 or t >= 165 else 0))
    assert (s["recovered"], s["ttr_s"]) == (True, 115)


def test_exactly_90_percent_counts_as_recovered(tmp_path):
    s = summary(tmp_path, goodput=before_after(80, 72), failed=lambda t: 0, forwarded=lambda t: 80, n=lambda t: 5)
    assert (s["recovered"], s["ttr_s"]) == (True, 0)


def test_just_below_90_percent_is_not_recovered(tmp_path):
    s = summary(tmp_path, goodput=before_after(80, 71), failed=lambda t: 0,
                forwarded=lambda t: 300, n=lambda t: 400 + t)
    assert s["recovered"] is False


def test_forwarded_exactly_mu_is_not_below_mu(tmp_path):
    assert summary(tmp_path, **stuck(forwarded=lambda t: 100))["outcome"] == "not_extended"


def test_N_exactly_muT_is_not_above_muT(tmp_path):
    s = summary(tmp_path, **stuck(n=lambda t: 100 + (t - 140)))
    assert s["n_min_last30"] == 100 and s["outcome"] == "unexplained"


# Invalid runs are rejected, not judged (decided 2026-12-01)

def test_missing_seconds_are_an_error(tmp_path):
    make_run(tmp_path, **stuck())
    gateway = pd.read_csv(tmp_path / "gateway_per_second.csv")
    gateway[gateway["t"] < 160].to_csv(tmp_path / "gateway_per_second.csv", index=False)
    with pytest.raises(ValueError, match="every second"):
        summarize_run(tmp_path, "x", SCENARIO, MU)


def test_zero_pre_trigger_goodput_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="pre-trigger goodput is 0"):
        summary(tmp_path, goodput=before_after(0, 1), failed=lambda t: 0, forwarded=lambda t: 0, n=lambda t: 0)


def test_empty_client_log_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="pre-trigger goodput is 0"):
        summary(tmp_path, goodput=lambda t: 0, failed=lambda t: 0, forwarded=lambda t: 0, n=lambda t: 0)


def test_empty_cells_in_per_second_tables(tmp_path):
    # real client logs have no send lag in the grace seconds (no new sends): plot and summary must still work
    make_run(tmp_path, **stuck())
    client = pd.read_csv(tmp_path / "client_per_second.csv")
    client.loc[client["t"] >= 170, ["send_lag_p99_ms", "send_lag_max_ms"]] = None
    client.to_csv(tmp_path / "client_per_second.csv", index=False)
    assert client["send_lag_p99_ms"].isna().sum() == 5
    s = summarize_run(tmp_path, "tb_test", SCENARIO, MU)
    assert plot_run(tmp_path, SCENARIO, s, MU).exists()


def test_budget_tokens_load_as_numbers(tmp_path):
    make_run(tmp_path, **stuck())
    client = pd.read_csv(tmp_path / "client_per_second.csv")
    client["budget_tokens"] = 10.0
    client.loc[client["t"] >= 40, "budget_tokens"] = None  # empty cells stay allowed
    client.to_csv(tmp_path / "client_per_second.csv", index=False)
    from analysis.per_run import load_table
    tokens = load_table(tmp_path, "client_per_second")["budget_tokens"]
    assert tokens.iloc[0] == 10.0 and tokens.isna().sum() == 175 - 40
