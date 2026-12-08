"""Step 7: simulator engine, client retry logic, backend sanity checks, determinism."""

from fractions import Fraction

import numpy as np
import pytest
from pydantic import ValidationError

from analysis.per_run import OUTCOMES, summarize_run
from common.calibration import (
    NO_CALIBRATION, Calibration, calibration_version, capacity, load_calibration, save_calibration,
)
from common.logs import TABLES, read_metadata, read_table
from common.protocol import Request
from common.scenario import Scenario, make_scenario_id
from simulator.backend import Backend, cannot_finish_in_time
from simulator.client import Client, RetryBudget
from simulator.engine import NORMAL, SAMPLE, Engine
from simulator.run import simulate, simulate_and_write, write_run


def scenario(config="baseline", kind="trigger", rho=0.8, slowdown_s=20, seed=1, **extra) -> Scenario:
    sid = make_scenario_id(config, kind, rho, slowdown_s, seed)
    return Scenario(scenario_id=sid, kind=kind, config=config, seed=seed, rho=rho, slowdown_s=slowdown_s, **extra)


# --- engine -----------------------------------------------------------------------------------

def test_engine_runs_events_in_time_order_with_samplers_first_and_stops_before_until():
    engine, seen = Engine(), []
    engine.at(2.0, seen.append, "b")
    engine.at(1.0, seen.append, "a")
    engine.at(2.0, seen.append, "c")
    engine.at(2.0, seen.append, "sample", priority=SAMPLE)
    engine.at(3.0, seen.append, "late")
    engine.run(until=3.0)
    assert seen == ["a", "sample", "b", "c"]
    assert engine.now == 3.0
    with pytest.raises(ValueError):
        engine.at(1.0, seen.append, "past", priority=NORMAL)


# --- client retry logic (step 4 rules), against a stub gateway ---------------------------------

def run_client(status, delay=0.01, config="baseline", originals=200, until=200):
    """Originals at t = 0, 0.5, 1, ...; the stub answers each attempt with status after delay
    (status None: never answers)."""
    engine = Engine()
    client = Client(engine, scenario(config=config), "sim_test", np.random.default_rng(1),
                    np.random.default_rng(2), rate=1.0, window_end=until, seconds=until)

    def send_to(request):
        if status is not None:
            engine.at(engine.now + delay, client.on_response, request, status)

    client.send_to = send_to
    for i in range(originals):
        engine.at(0.5 * i, client.send_original)
    engine.run(until=until)
    client.finish()
    by_request = {}
    for row in client.attempts:
        by_request.setdefault(row["request_id"], []).append(row)
    return client, by_request


def check_retry_chain(rows, backoff=(0.1, 0.2, 0.4)):
    assert [r["attempt"] for r in rows] == [0, 1, 2, 3]  # never more than R + 1 = 4 attempts
    for prev, nxt in zip(rows, rows[1:]):
        wait = nxt["send_ts"] - prev["end_ts"]  # backoff starts at the moment of failure
        assert 0 <= wait <= backoff[prev["attempt"]]
    for r in rows:
        assert r["deadline_ts"] == pytest.approx(r["send_ts"] + 1.0)  # fresh deadline per attempt


def test_errors_are_retried_up_to_R_with_full_jitter_backoff():
    client, by_request = run_client("error")
    waits = {a: [] for a in range(3)}
    for rows in by_request.values():
        check_retry_chain(rows)
        assert all(r["outcome"] == "error" for r in rows)
        for prev, nxt in zip(rows, rows[1:]):
            waits[prev["attempt"]].append(nxt["send_ts"] - prev["end_ts"])
    for a, upper in enumerate((0.1, 0.2, 0.4)):  # jitter spreads over the whole range
        assert min(waits[a]) < 0.1 * upper and max(waits[a]) > 0.9 * upper
    assert sum(client.counts["retries_scheduled"]) == 3 * len(by_request)


def test_timeouts_are_retried_and_logged_at_the_deadline():
    _, by_request = run_client(None)
    for rows in by_request.values():
        check_retry_chain(rows)
        for r in rows:
            assert (r["outcome"], r["end_ts"], r["latency_ms"]) == ("timeout", r["deadline_ts"], 1000.0)


def test_late_response_counts_as_timeout():
    _, by_request = run_client("ok", delay=1.2)
    for rows in by_request.values():
        check_retry_chain(rows)
        assert all(r["outcome"] == "timeout" for r in rows)


def test_ok_is_not_retried():
    _, by_request = run_client("ok", delay=0.05)
    for rows in by_request.values():
        assert len(rows) == 1
        assert rows[0]["outcome"] == "ok" and rows[0]["latency_ms"] == pytest.approx(50)


def test_no_retry_config_never_retries():
    client, by_request = run_client("error", config="no_retry")
    assert all(len(rows) == 1 for rows in by_request.values())
    assert sum(client.counts["retries_scheduled"]) == 0
    _, by_request = run_client(None, config="no_retry")
    assert all(len(rows) == 1 and rows[0]["outcome"] == "timeout" for rows in by_request.values())


def test_attempts_open_at_the_end_are_written_as_timeout():
    _, by_request = run_client(None, originals=1, until=1)  # sent at 0, deadline 1.0 = run end
    assert [(r["outcome"], r["end_ts"]) for r in by_request[0]] == [("timeout", 1.0)]


# --- whole simulation ---------------------------------------------------------------------------

def column(rows, name):
    return np.array([float(r[name]) for r in rows])


def test_low_load_keeps_n_small():
    # M/D/4 at rho = 0.5: about 2 requests in service plus ~0.1 waiting (tolerance fixed beforehand)
    tables = simulate(scenario(kind="healthy", rho=0.5, slowdown_s=None), "sim_test")
    n = column(tables["backend_per_second"], "in_system")[30:150]
    assert 1.7 <= n.mean() <= 2.5
    assert not any(r["outcome"] == "timeout" for r in tables["client_attempts"])


def test_backlog_growth_during_slowdown():
    # no retries: N grows at lambda - mu/k = 80 - 50 = 30/s, so B ≈ 600 after 20 s (±10%, fixed beforehand)
    ends = []
    for seed in range(1, 6):
        tables = simulate(scenario(config="no_retry", seed=seed), "sim_test")
        ends.append(tables["backend_per_second"][49]["in_system"])  # state at t = 50 = end of the slowdown
    assert 540 <= np.mean(ends) <= 660


def test_tables_cover_every_second_and_agree_with_each_other():
    s = scenario(slowdown_s=5, observe_s=30)
    tables = simulate(s, "sim_test")
    end = 30 + 5 + 30 + 5
    for name in ("client_per_second", "gateway_per_second", "backend_per_second"):
        assert [r["t"] for r in tables[name]] == list(range(end))
    client, gateway, backend = (tables[n] for n in ("client_per_second", "gateway_per_second", "backend_per_second"))
    sent = column(client, "attempts_original") + column(client, "attempts_retry")
    received = column(gateway, "received_original") + column(gateway, "received_retry")
    forwarded = column(gateway, "forwarded_original") + column(gateway, "forwarded_retry")
    assert (sent == received).all() and (received == forwarded).all()  # no transit delay, nothing expired
    assert (forwarded == column(backend, "arrivals")).all()
    n = np.cumsum(column(backend, "arrivals")) - np.cumsum(column(backend, "completed"))
    assert (n == column(backend, "in_system")).all()  # N = arrivals - completed (errors included)
    assert (column(client, "intended_rate") == column(client, "actual_rate")).all()
    assert len(tables["client_attempts"]) == sent.sum()


def test_same_seed_same_tables_other_seed_differs(tmp_path):
    def files(seed, name):
        write_run(tmp_path / name, simulate(scenario(seed=seed, slowdown_s=5, observe_s=30), "sim_x"),
                  {k: "x" for k in ("run_id", "scenario", "config", "seed", "machine", "calibration_version",
                                    "git_commit", "started_at")})
        return {t: (tmp_path / name / f"{t}.csv").read_bytes() for t in TABLES if t != "host_per_second"}

    first = files(1, "a")
    assert first == files(1, "b")
    assert first != files(2, "c")


def test_step5_analysis_runs_unchanged_on_simulator_output(tmp_path):
    s = scenario(config="no_retry", slowdown_s=5, observe_s=30)
    write_run(tmp_path / "run", simulate(s, "sim_test"),
              {k: "x" for k in ("run_id", "scenario", "config", "seed", "machine", "calibration_version",
                                "git_commit", "started_at")})
    for table in TABLES:
        if table != "host_per_second":
            read_table(tmp_path / "run", table)  # header check
    summary = summarize_run(tmp_path / "run", "sim_test", s, 100)
    assert summary["outcome"] in OUTCOMES


# --- retry budget (step 9) ----------------------------------------------------------------------

def test_budget_starts_full_and_never_exceeds_capacity():
    budget = RetryBudget(0.2, 10)
    assert budget.tokens == 10
    budget.add_original()
    assert budget.tokens == 10  # capped at C
    assert budget.take_retry() and budget.tokens == 9
    budget.add_original()
    assert budget.tokens == Fraction(46, 5)


def test_budget_refill_is_exact_and_retry_needs_one_token():
    budget = RetryBudget(0.2, 10)
    budget.tokens = Fraction(0)
    for _ in range(4):
        budget.add_original()
        assert not budget.take_retry()  # 0.2 … 0.8 < 1: denied, nothing taken
    budget.add_original()
    assert budget.tokens == 1  # five times 1/5 is exactly 1
    assert budget.take_retry() and budget.tokens == 0
    assert not budget.take_retry() and budget.tokens == 0


def test_denied_retry_ends_the_request():
    _, by_request = run_client("error", config="budget", originals=1, until=10)
    # one original: the bucket starts full, so this request gets all 3 retries
    assert [r["attempt"] for r in by_request[0]] == [0, 1, 2, 3]

    engine = Engine()
    client = Client(engine, scenario(config="budget"), "sim_test", np.random.default_rng(1),
                    np.random.default_rng(2), rate=1.0, window_end=10, seconds=10)
    client.budget.tokens = Fraction(0)
    client.send_to = lambda request: engine.at(engine.now + 0.01, client.on_response, request, "error")
    engine.at(0.5, client.send_original)
    engine.run(until=10)
    assert [(r["attempt"], r["outcome"]) for r in client.attempts] == [(0, "error")]  # last outcome stays
    assert sum(client.counts["retries_denied_budget"]) == 1 and client.counts["retries_denied_budget"][0] == 1
    assert sum(client.counts["retries_scheduled"]) == 0


def test_long_run_retry_ratio_approaches_b_when_every_attempt_fails():
    originals = 2000
    client, by_request = run_client("error", config="budget", originals=originals, until=1100)
    retries = sum(len(rows) - 1 for rows in by_request.values())
    # all of C + bN is used except the first original's b (bucket still full) and a rest below 1
    assert 10 + 0.2 * originals - 1 <= retries <= 10 + 0.2 * originals
    assert retries == sum(client.counts["retries_scheduled"])
    denied = sum(client.counts["retries_denied_budget"])
    # each request decides at most 3 times: granted until a denial (then it ends) or until attempt 3
    assert retries + denied == sum(min(len(rows), 3) for rows in by_request.values())
    for rows in by_request.values():
        assert [r["attempt"] for r in rows] == list(range(len(rows)))  # no gaps after a denial


def test_budget_telemetry_in_the_tables():
    tables = simulate(scenario(config="budget", slowdown_s=5, observe_s=30), "sim_test")
    tokens = [r["budget_tokens"] for r in tables["client_per_second"]]
    assert all(isinstance(x, float) and 0 <= x <= 10 and x == round(x, 3) for x in tokens)
    assert min(tokens) < 1  # the slowdown uses the budget up
    assert sum(r["retries_denied_budget"] for r in tables["client_per_second"]) > 0
    baseline = simulate(scenario(slowdown_s=5, observe_s=30), "sim_test")["client_per_second"]
    assert all(r["budget_tokens"] == "" and r["retries_denied_budget"] == 0 for r in baseline)


# --- deadline drop (step 10) --------------------------------------------------------------------

def test_drop_rule_at_the_boundary():
    # exactly representable times: 1.75 + 0.25 is exactly 2.0
    assert cannot_finish_in_time(1.75, 0.25, 2.0)  # exactly at the deadline: drop
    assert cannot_finish_in_time(1.751, 0.25, 2.0)  # 1 ms later: drop
    assert not cannot_finish_in_time(1.749, 0.25, 2.0)  # 1 ms earlier: process
    # with the real nominal S = 40 ms
    now, s_nominal = 10.0, 0.04
    deadline = now + s_nominal
    assert cannot_finish_in_time(now, s_nominal, deadline)
    assert cannot_finish_in_time(now + 0.001, s_nominal, deadline)
    assert not cannot_finish_in_time(now - 0.001, s_nominal, deadline)


class CountingErrors:
    """Stands in for the error stream: never an error, counts the draws."""

    def __init__(self):
        self.draws = 0

    def random(self):
        self.draws += 1
        return 0.5


def run_backend(config):
    """6 requests arrive at t = 0 with deadline 0.05 s: 4 workers start at once (finish at 0.04);
    the last 2 are taken at 0.04, when 0.04 + 0.04 >= 0.05."""
    engine, errors, responses = Engine(), CountingErrors(), []
    backend = Backend(engine, scenario(config=config), errors, seconds=1, service_s=0.04)
    backend.respond = lambda request, status: responses.append((engine.now, request.id, status))
    for i in range(6):
        engine.at(0.0, backend.arrive, Request(id=i, attempt=0, send_ts=0.0, deadline_ts=0.05))
    engine.run(until=1.0)
    backend.sample(0)
    return backend, errors, responses


def test_deadline_drop_costs_nothing_and_sends_no_response():
    backend, errors, responses = run_backend("deadline_drop")
    row = backend.rows[0]
    assert [r[1] for r in responses] == [0, 1, 2, 3]  # dropped requests get no response
    assert all(t == pytest.approx(0.04) for t, _, _ in responses)  # no worker time spent on the drops
    assert (row["completed"], row["dropped_deadline"], row["completed_after_deadline"]) == (4, 2, 0)
    assert (row["in_system"], row["busy_workers"]) == (0, 0)  # N goes down by the drops too
    assert errors.draws == 4  # the error draw only for processed requests


def test_deadline_drop_not_applied_without_it():
    for config in ("baseline", "budget", "no_retry"):
        backend, errors, responses = run_backend(config)
        row = backend.rows[0]
        assert len(responses) == 6 and errors.draws == 6
        assert (row["completed"], row["dropped_deadline"], row["completed_after_deadline"]) == (6, 0, 2)


def test_pair_uses_both_mechanisms_and_n_balances():
    tables = simulate(scenario(config="budget_deadline_drop", slowdown_s=5, observe_s=30), "sim_test")
    client, backend = tables["client_per_second"], tables["backend_per_second"]
    assert all(r["budget_tokens"] != "" for r in client) and sum(r["retries_denied_budget"] for r in client) > 0
    assert sum(r["dropped_deadline"] for r in backend) > 0
    n = np.cumsum(column(backend, "arrivals")) - np.cumsum(column(backend, "completed")) \
        - np.cumsum(column(backend, "dropped_deadline"))
    assert (n == column(backend, "in_system")).all()  # N = arrivals - completed - dropped


def test_trigger_on_marks_exactly_the_slowdown_seconds():
    rows = simulate(scenario(config="no_retry", slowdown_s=5, observe_s=30), "sim_test")["backend_per_second"]
    assert [r["t"] for r in rows if r["trigger_on"]] == [30, 31, 32, 33, 34]  # slowdown 30–35 s


# --- calibration (step 11) ----------------------------------------------------------------------

CAL = dict(mu=97.5, service_ms_p50=40.9, service_ms_p99=42.0, logging_overhead_pct=0.5,
           generator_max_deviation_pct=0.8, generator_send_lag_p99_ms=2.1, somaxconn=4096, nofile=65536,
           machine="fedora", git_commit="abc", created_at="2026-12-08T00:00:00+00:00")


def test_calibration_file_round_trip_and_design_fallback(tmp_path):
    path = tmp_path / "calibration.json"
    assert load_calibration(path) is None
    assert capacity(scenario(), None) == 100  # design: 4 workers ÷ 40 ms
    assert calibration_version(path) == NO_CALIBRATION
    save_calibration(Calibration(**CAL), path)
    cal = load_calibration(path)
    assert cal == Calibration(**CAL) and capacity(scenario(), cal) == 97.5
    with pytest.raises(ValidationError):
        Calibration(**CAL, extra_field=1)


def test_measured_mu_sets_the_arrival_rate():
    rows = simulate(scenario(kind="healthy", rho=0.6, slowdown_s=None), "sim_test", mu=97.5)["client_per_second"]
    rate = column(rows, "attempts_original")[30:150].mean()
    assert abs(rate - 0.6 * 97.5) < 2  # λ = ρ·μ_measured = 58.5/s (Poisson noise of the mean ≈ 0.7)


def test_measured_mu_sets_the_service_time_but_not_the_nominal_one():
    engine = Engine()
    s_eff = 4 / 97.5  # c ÷ μ_measured ≈ 41 ms
    backend = Backend(engine, scenario(config="deadline_drop"), CountingErrors(), seconds=10, service_s=s_eff)
    backend.respond = lambda request, status: None
    for i in range(2000):  # saturated: all 4 workers busy the whole time
        engine.at(0.0, backend.arrive, Request(id=i, attempt=0, send_ts=0.0, deadline_ts=100.0))
    engine.run(until=10.0)
    assert sum(backend.completed) == 4 * int(10 / s_eff)  # 972 in 10 s = μ_measured
    # deadline drop keeps the nominal 40 ms: 40.5 ms left is processed (and then finishes late)
    engine = Engine()
    backend = Backend(engine, scenario(config="deadline_drop"), CountingErrors(), seconds=1, service_s=s_eff)
    backend.respond = lambda request, status: None
    engine.at(0.0, backend.arrive, Request(id=0, attempt=0, send_ts=0.0, deadline_ts=0.0405))
    engine.run(until=1.0)
    assert (backend.dropped_deadline[0], backend.completed[0], backend.completed_after_deadline[0]) == (0, 1, 1)


def test_calibration_version_goes_into_metadata(tmp_path):
    s = scenario(slowdown_s=5, observe_s=30)
    run_dir = simulate_and_write(s, "sim_test", tmp_path, "2026-12-08T00:00:00+00:00", 97.5, "v-test")
    assert read_metadata(run_dir)["calibration_version"] == "v-test"
