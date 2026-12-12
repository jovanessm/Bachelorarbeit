"""Step 12: run flags and host metrics."""

from runner.checks import HostSampler, run_flags


def test_flag_thresholds_are_exclusive():
    ok = run_flags([50.0, 10.0], [5.0] * 10 + [6.0] * 3, [50.0] * 20)
    assert ok["flags"] == []
    bad = run_flags([50.1], [6.0] * 4, [51.0] * 20)
    assert len(bad["flags"]) == 3


def test_empty_lag_cells_and_missing_host_metrics_are_not_flagged():
    check = run_flags([], [float("nan")] * 10 + [1.0], [41.0] * 19 + [1000.0])
    assert check["flags"] == [] and check["host_cpu_max"] is None
    assert check["idle_latency_median_ms"] == 41.0  # one unanswered probe does not move the median


def test_host_sampler_reads_proc(tmp_path):
    (tmp_path / "sys/fs").mkdir(parents=True)
    (tmp_path / "meminfo").write_text("MemTotal: 8000000 kB\nMemFree: 1 kB\nMemAvailable: 6976000 kB\n")
    (tmp_path / "sys/fs/file-nr").write_text("2048\t0\t9223372036854775807\n")
    stat = tmp_path / "stat"
    stat.write_text("cpu  100 0 100 700 100 0 0 0 0 0\ncpu0 1 2 3\n")
    sampler = HostSampler(tmp_path)
    assert sampler.available
    sampler.sample()  # baseline
    stat.write_text("cpu  150 0 150 1500 100 0 0 0 0 0\n")  # +100 busy, +800 idle
    row = sampler.sample()
    assert row == {"cpu_percent": 11.1, "memory_mb": 1000.0, "open_fds": 2048}
    assert not HostSampler(tmp_path / "missing").available
