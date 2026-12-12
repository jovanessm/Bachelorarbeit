"""Step 12: batch queue, resume and choice of extended runs (no real runs)."""

from pathlib import Path

import pytest

from common.scenario import Scenario, make_scenario_id, save_scenario
from runner.run_batch import (
    MAX_RERUNS, extended_jobs, next_job, rerun_of, scenario_files, write_order,
)
from runner.run_one import run_ids


def line(run_id, scenario, status):
    return {"run_id": run_id, "scenario": scenario, "status": status, "flags": "", "finished_at": "", "git_commit": ""}


def test_untried_jobs_go_first_in_order():
    jobs = [("a", False), ("b", False), ("c", False)]
    assert next_job(jobs, []) == ("a", False, 0)
    assert next_job(jobs, [line("tb_a", "a", "ok")]) == ("b", False, 0)


def test_flagged_or_failed_job_goes_to_the_end_of_the_queue_as_rerun():
    jobs = [("a", False), ("b", False), ("c", False)]
    progress = [line("tb_a", "a", "flagged"), line("tb_b", "b", "ok")]
    assert next_job(jobs, progress) == ("c", False, 0)  # untried first
    progress.append(line("tb_c", "c", "failed"))
    assert next_job(jobs, progress) == ("a", False, 1)  # then in the order of the failed tries
    progress.append(line("tb_a_rerun1", "a", "flagged"))
    assert next_job(jobs, progress) == ("c", False, 1)


def test_at_most_two_reruns_then_given_up_counts_as_finished():
    jobs = [("a", False)]
    progress = [line("tb_a", "a", "flagged"), line("tb_a_rerun1", "a", "failed")]
    assert next_job(jobs, progress) == ("a", False, MAX_RERUNS)
    progress.append(line("tb_a_rerun2", "a", "given_up"))  # the batch writes given_up for the last try
    assert next_job(jobs, progress) is None


def test_extended_and_normal_tries_are_separate_jobs():
    progress = [line("tb_a", "a", "ok"), line("tb_a_ext", "a", "flagged")]
    assert next_job([("a", False)], progress) is None
    assert next_job([("a", True)], progress) == ("a", True, 1)


def test_run_ids_for_reruns_and_extended_runs():
    sid = "baseline_trigger_rho80_d20_s01"
    assert run_ids(sid, False, 0, 0) == (f"tb_{sid}", f"tb_{sid}")
    assert run_ids(sid, False, 2, 0) == (f"tb_{sid}_rerun2", f"tb_{sid}_rerun2")
    assert run_ids(sid, True, 0, 1) == (f"tb_{sid}_rerun1", f"tb_{sid}_rerun1_ext")
    assert run_ids(sid, True, 1, 0) == (f"tb_{sid}", f"tb_{sid}_ext_rerun1")
    assert rerun_of(f"tb_{sid}_rerun2") == 2 and rerun_of(f"tb_{sid}") == 0


def write(folder: Path, config, kind, seed, rho=0.8, d=20.0) -> str:
    sid = make_scenario_id(config, kind, rho, d if kind == "trigger" else None, seed)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{sid}.yaml"
    save_scenario(Scenario(scenario_id=sid, kind=kind, config=config, seed=seed, rho=rho,
                           slowdown_s=d if kind == "trigger" else None), path)
    return str(path)


def test_extended_run_lowest_seed_classed_not_extended_with_priority(tmp_path):
    b_budget = [write(tmp_path / "B", "budget", "trigger", s, 0.7, 5.0) for s in (1, 2, 3)]
    c_base = [write(tmp_path / "C", "baseline", "trigger", s) for s in (1, 2, 3)]
    c_dd = [write(tmp_path / "C", "deadline_drop", "trigger", s) for s in (1, 2)]
    healthy = write(tmp_path / "healthy", "baseline", "healthy", 1, 0.9)
    order = [c_dd[0], b_budget[2], healthy, c_base[2], b_budget[0], c_base[0], c_dd[1], c_base[1], b_budget[1]]
    progress = [line(f"run{i}", s, "ok") for i, s in enumerate(order)]
    outcome = {f"run{i}": "recovered" for i in range(len(order))}
    outcome[f"run{order.index(c_base[0])}"] = "slow_recovery"  # falling queue: no extension needed
    outcome[f"run{order.index(c_base[1])}"] = "not_extended"
    outcome[f"run{order.index(c_base[2])}"] = "not_extended"
    outcome[f"run{order.index(b_budget[2])}"] = "not_extended"
    outcome[f"run{order.index(c_dd[1])}"] = "not_extended"
    chosen = extended_jobs(order, progress, outcome.get)
    # baseline first (seed 2 = lowest not_extended seed), then the scenario B cell, then the rest
    assert chosen == [c_base[1], b_budget[2], c_dd[1]]


def test_a_cell_keeps_its_extended_run_after_reclassification(tmp_path):
    base = [write(tmp_path / "C", "baseline", "trigger", s) for s in (1, 2)]
    progress = [line("r1", base[0], "ok"), line("r2", base[1], "ok"), line("r1_ext", base[0], "ok")]
    outcome = {"r1": "metastability_consistent", "r2": "not_extended"}  # r1 reclassified by its extension
    assert extended_jobs(base, progress, outcome.get) == [base[0]]


def test_order_is_shuffled_once_and_kept_on_resume(tmp_path):
    files = sorted(write(tmp_path / "s", "baseline", "trigger", s) for s in range(1, 9))
    batch = tmp_path / "batch"
    order = write_order(batch, files, "tb", seed=1)
    assert sorted(order) == files and order != files
    assert write_order(batch, files, "tb", seed=99) == order  # resume: stored order wins
    assert write_order(tmp_path / "other", files, "tb", seed=1) == order  # same seed, same order
    with pytest.raises(SystemExit):
        write_order(batch, files[:-1], "tb", seed=1)


def test_scenario_files_from_folders(tmp_path):
    a = write(tmp_path / "x" / "A", "baseline", "trigger", 1)
    b = write(tmp_path / "x", "budget", "healthy", 2, 0.6)
    assert scenario_files([tmp_path / "x"]) == sorted([a, b])


def test_new_batch_finds_existing_folders_with_its_run_ids(tmp_path, monkeypatch):
    import runner.run_batch as rb
    monkeypatch.setattr(rb, "DATA", tmp_path / "data")
    sc = write(tmp_path / "s", "budget", "trigger", 3, 0.7, 5.0)
    assert rb.folders_in_the_way([sc], "tb") == []
    (tmp_path / "data" / "tb_budget_trigger_rho70_d5_s03_rerun1").mkdir(parents=True)
    (tmp_path / "data" / "sim_budget_trigger_rho70_d5_s03").mkdir()
    assert rb.folders_in_the_way([sc], "tb") == ["tb_budget_trigger_rho70_d5_s03_rerun1"]
    assert rb.folders_in_the_way([sc], "sim") == ["sim_budget_trigger_rho70_d5_s03"]
