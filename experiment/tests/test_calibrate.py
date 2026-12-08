"""Step 11: calibration on the testbed side (plan/11, decided 2026-12-08)."""

import asyncio
import time

import numpy as np
import pandas as pd
import pytest

import runner.run_one as run_one
from common.calibration import Calibration, load_calibration, save_calibration
from common.protocol import Request, encode
from runner.calibrate import (
    RAMP, STEP_S, calibration_scenario, failed_checks, generator_stats, mu_from_ramp, overhead_pct, parse_limits,
    repeat_matches,
)
from testbed.backend import Backend
from testbed.generator import ClientLog

DESIGN = 100.0


def calibration(**changes) -> Calibration:
    values = dict(mu=97.5, service_ms_p50=40.9, service_ms_p99=42.0, logging_overhead_pct=0.2,
                  generator_max_deviation_pct=0.8, generator_send_lag_p99_ms=2.1, somaxconn=4096, nofile=65536,
                  machine="fedora", git_commit="abc", created_at="2026-12-08T10:00:00+00:00")
    return Calibration(**{**values, **changes})


def ramp_table(queue, completed):
    return pd.DataFrame({"t": range(len(queue)), "queue_length": queue, "completed": completed})


def test_mu_uses_only_saturated_seconds_in_steps_from_110_percent():
    rates = [r * DESIGN for r in RAMP]  # 8 steps of 10 s; steps 3..7 are ≥ 110%
    queue = [0] * 30 + [5] * 50  # queue non-empty from t = 30 (the 110% step) on
    completed = [80] * 30 + [97] * 50
    completed[45] = 60  # would pull μ down, but the queue was empty at the end of second 44:
    queue[44] = 0
    mu, used = mu_from_ramp(ramp_table(queue, completed), rates, STEP_S, DESIGN)
    # usable: t = 31..79 except 44 (empty itself) and 45 (previous empty) → 47 seconds, all 97
    assert (mu, used) == (97.0, 47)


def test_mu_ignores_steps_below_110_percent_even_if_saturated():
    rates = [r * DESIGN for r in RAMP]
    mu, used = mu_from_ramp(ramp_table([5] * 80, [90] * 30 + [98] * 50), rates, STEP_S, DESIGN)
    assert (mu, used) == (98.0, 50)  # t = 30..79; seconds 0..29 (80–100%) never count


def test_mu_without_saturated_seconds_is_an_error():
    with pytest.raises(ValueError):
        mu_from_ramp(ramp_table([0] * 80, [80] * 80), [r * DESIGN for r in RAMP], STEP_S, DESIGN)


def test_logging_overhead():
    assert overhead_pct(3880, 3900) == pytest.approx(0.5128, abs=1e-3)
    assert overhead_pct(3900, 3900) == 0


def test_generator_stats():
    log = ClientLog(scheduled=np.array([0.1, 0.2, 1.1, 1.2]), attempts=[
        {"request_id": i, "attempt": 0, "send_ts": t, "end_ts": t + 0.01}
        for i, t in enumerate([0.101, 0.203, 1.1, 1.2])])
    deviation, lag_p99 = generator_stats(log, 2)
    assert deviation == 0.0  # every second sent what it planned
    assert lag_p99 == pytest.approx(np.percentile([1, 3, 0, 0], 99), abs=1e-6)


def test_parse_limits():
    assert parse_limits("4096\n65536\n") == (4096, 65536)


def test_checks_pass_and_fail():
    assert failed_checks(calibration(), DESIGN, 1.0) == []
    failures = failed_checks(calibration(mu=94.0, generator_send_lag_p99_ms=5.0, somaxconn=64), DESIGN, 1.0)
    assert len(failures) == 3 and any("mu" in f for f in failures) and any("somaxconn" in f for f in failures)


def test_file_round_trip(tmp_path):
    path = tmp_path / "calibration.json"
    save_calibration(calibration(), path)
    assert load_calibration(path) == calibration()
    assert load_calibration(tmp_path / "missing.json") is None


def test_run_one_uses_design_mu_without_a_file_and_the_calibrated_mu_with_one(monkeypatch):
    scenario = calibration_scenario()
    monkeypatch.setattr(run_one, "load_calibration", lambda: None)
    assert run_one.measured_capacity(scenario) == 100.0
    monkeypatch.setattr(run_one, "load_calibration", lambda: calibration(mu=97.5))
    assert run_one.measured_capacity(scenario) == 97.5


def test_backend_totals_and_measured_service_times():
    async def scenario():
        backend = Backend(service_ms=10, error_rate=0.0, measure_service=True)
        workers = [asyncio.create_task(backend.worker()) for _ in range(backend.workers)]
        server = await asyncio.start_server(backend.handle_client, "127.0.0.1", 0)
        _, writer = await asyncio.open_connection("127.0.0.1", server.sockets[0].getsockname()[1])
        now = time.time()
        for i in range(20):
            writer.write(encode(Request(i, 0, now, now + 5)))
        await asyncio.sleep(0.3)
        backend.sample()  # per-second counters reset, totals do not
        result = backend.totals(), backend.service_time_percentiles()
        writer.close()
        server.close()
        for w in workers:
            w.cancel()
        return result

    totals, service = asyncio.run(scenario())
    assert totals == {"completed": 20}
    assert service["n"] == 20 and 10 <= service["p50"] <= service["p99"] < 50  # sleep(10 ms) never shorter


def test_service_times_are_not_recorded_in_normal_runs():
    backend = Backend()
    assert backend.service_times_s is None
    with pytest.raises(ValueError):
        backend.service_time_percentiles()


def test_repeatability_within_two_percent():
    first = calibration(mu=97.5)
    assert repeat_matches(first, calibration(mu=97.5 * 1.019))  # +1.9% (an exact +2% is not exact in floating point)
    assert repeat_matches(first, calibration(mu=96.0))  # −1.5%
    assert not repeat_matches(first, calibration(mu=95.0))  # −2.6%
