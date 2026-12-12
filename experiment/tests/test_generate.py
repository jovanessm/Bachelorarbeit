"""Step 12: scenario grids."""

import pytest

from common.scenario import load_scenario
from scenarios.generate import sim_healthy, sim_trigger, tb_healthy, tb_trigger, write_all

pytestmark = pytest.mark.filterwarnings("ignore:.*rho <= 1/k")  # expected for the ρ = 0.5 cells


def test_grid_sizes_and_unique_ids():
    for scenarios, n in ((sim_trigger(), 1500), (sim_healthy(), 200), (tb_healthy(), 40), (tb_trigger(0.8, 20), 25)):
        assert len(scenarios) == n
        assert len({s.scenario_id for s in scenarios}) == n


def test_grid_values():
    trig = sim_trigger()
    assert {s.rho for s in trig} == {0.5, 0.6, 0.7, 0.8, 0.9}
    assert {s.slowdown_s for s in trig} == {1, 2, 5, 10, 20, 40}
    assert {s.seed for s in trig} == set(range(1, 11))
    assert {s.config for s in trig} == {"baseline", "budget", "deadline_drop", "budget_deadline_drop", "no_retry"}
    assert "no_retry" not in {s.config for s in sim_healthy()}
    assert {s.rho for s in tb_healthy()} == {0.6, 0.9} and {s.seed for s in tb_healthy()} == set(range(1, 6))
    assert all(s.error_rate == 0.01 and s.timeout_s == 1.0 for s in trig)  # frozen defaults


def test_files_round_trip_and_no_overwrite(tmp_path):
    scenarios = tb_trigger(0.7, 5)
    assert write_all(scenarios, tmp_path) == 25
    assert write_all(scenarios, tmp_path) == 0
    assert load_scenario(tmp_path / f"{scenarios[0].scenario_id}.yaml") == scenarios[0]
    other = tb_trigger(0.7, 5.0)[0].model_copy(update={"observe_s": 60})
    with pytest.raises(SystemExit):
        write_all([other], tmp_path)
