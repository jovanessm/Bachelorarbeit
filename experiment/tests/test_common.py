"""Step 1: shared contract (scenario files, protocol, log formats)."""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from common import logs, protocol
from common.scenario import Scenario, load_scenario, make_run_id, make_scenario_id, save_scenario

EXAMPLE = Path(__file__).parent.parent / "scenarios" / "example_trigger.yaml"


def test_example_scenario_loads_with_frozen_defaults():
    s = load_scenario(EXAMPLE)
    assert s.scenario_id == "budget_trigger_rho80_d20_s03"
    assert (s.timeout_s, s.max_retries, s.backoff_ms) == (1.0, 3, (100, 200, 400))
    assert (s.budget_ratio, s.budget_capacity, s.nominal_service_ms) == (0.2, 10, 40)
    assert (s.workers, s.service_ms, s.slowdown_factor, s.error_rate) == (4, 40, 2, 0.01)
    assert (s.warmup_s, s.trigger_at_s, s.reference_window_s) == (30, 30, (10, 30))
    assert (s.observe_s, s.measure_s, s.grace_s) == (120, 120, 5)


def test_scenario_yaml_round_trip(tmp_path):
    original = load_scenario(EXAMPLE)
    path = tmp_path / "copy.yaml"
    save_scenario(original, path)
    assert load_scenario(path) == original


def test_ids():
    assert make_scenario_id("budget", "trigger", 0.8, 20, 3) == "budget_trigger_rho80_d20_s03"
    assert make_scenario_id("baseline", "healthy", 0.6, None, 2) == "baseline_healthy_rho60_s02"
    assert make_run_id("sim", "budget_trigger_rho80_d20_s03") == "sim_budget_trigger_rho80_d20_s03"
    assert make_run_id("tb", "x", rerun=1) == "tb_x_rerun1"


def _raw(**changes):
    data = yaml.safe_load(EXAMPLE.read_text())
    data.update(changes)
    return data


@pytest.mark.parametrize(
    "changes",
    [
        {"unknown_field": 1},  # typos fail
        {"slowdown_s": None},  # trigger without slowdown
        {"scenario_id": "wrong_id"},  # id does not match fields
        {"config": "breaker"},  # not a core configuration
        {"rho": 1.2},  # load outside (0, 1)
        {"reference_window_s": [20, 40]},  # reference window after the trigger
        {"backoff_ms": [100, 200]},  # one backoff value per retry
    ],
)
def test_invalid_scenarios_are_rejected(changes):
    with pytest.raises(ValidationError):
        Scenario.model_validate(_raw(**changes))


def test_healthy_scenario_has_no_slowdown():
    s = Scenario.model_validate(
        {"scenario_id": "baseline_healthy_rho60_s02", "kind": "healthy",
         "config": "baseline", "seed": 2, "rho": 0.6}
    )
    assert s.slowdown_s is None
    with pytest.raises(ValidationError):
        Scenario.model_validate(_raw(kind="healthy"))


def test_warning_when_load_too_low_for_a_backlog():
    with pytest.warns(UserWarning, match="no backlog"):
        Scenario.model_validate(_raw(scenario_id="budget_trigger_rho50_d20_s03", rho=0.5))


def test_protocol_round_trip():
    req = protocol.Request(id=7, attempt=1, send_ts=100.25, deadline_ts=101.25)
    res = protocol.Response(id=7, attempt=1, status="ok")
    assert protocol.encode(req).endswith(b"\n")
    assert protocol.decode_request(protocol.encode(req)) == req
    assert protocol.decode_response(protocol.encode(res)) == res
    with pytest.raises(ValueError):
        protocol.decode_response(b'{"id": 7, "attempt": 1, "status": "dropped"}')


@pytest.mark.parametrize("table", list(logs.TABLES))
def test_empty_table_round_trip(tmp_path, table):
    logs.write_table(tmp_path, table, [])
    assert logs.read_table(tmp_path, table) == []


def test_table_rejects_wrong_columns(tmp_path):
    with pytest.raises(ValueError):
        logs.write_table(tmp_path, "host_per_second", [{"t": 0, "cpu": 1}])
    (tmp_path / "host_per_second.csv").write_text("t,cpu\n")
    with pytest.raises(ValueError):
        logs.read_table(tmp_path, "host_per_second")


def test_metadata_round_trip(tmp_path):
    meta = {key: "x" for key in logs.METADATA_KEYS}
    logs.write_metadata(tmp_path, meta)
    assert logs.read_metadata(tmp_path) == meta
    with pytest.raises(ValueError):
        logs.write_metadata(tmp_path, {"run_id": "x"})
