"""Host metrics and run flags for testbed runs (plan/02 host table, plan/11 step 12).

Host metrics are read from /proc by the runner process once per second:
cpu_percent = busy share of all logical CPUs, memory_mb = MemTotal − MemAvailable,
open_fds = allocated file handles of the whole system. Without /proc (macOS) there are none.

A run is flagged (and repeated by the batch) if
- the host CPU is above 50% in any second,
- more than 3 seconds have a per-second send-lag p99 above 5 ms, or
- the idle latency (median of 20 probe requests before the run) is above 50 ms (S + 10 ms).
"""

from pathlib import Path

import numpy as np

HOST_CPU_LIMIT_PCT = 50
LAG_LIMIT_MS = 5
LAG_SECONDS_ALLOWED = 3
IDLE_LIMIT_MS = 50
PROBES = 20


class HostSampler:
    """sample() returns the host row for the second since the previous call (first call: baseline)."""

    def __init__(self, proc: Path = Path("/proc")):
        self.proc = proc
        self.available = (proc / "stat").exists()
        self.last: tuple[int, int] | None = None

    def cpu_times(self) -> tuple[int, int]:
        """(total, idle) jiffies over all CPUs: user nice system idle iowait irq softirq steal."""
        values = [int(v) for v in (self.proc / "stat").read_text().split("\n")[0].split()[1:9]]
        return sum(values), values[3] + values[4]  # idle + iowait count as not busy

    def sample(self) -> dict:
        total, idle = self.cpu_times()
        if self.last is None or total == self.last[0]:
            cpu = 0.0
        else:
            cpu = 100 * (1 - (idle - self.last[1]) / (total - self.last[0]))
        self.last = (total, idle)
        meminfo = {line.split(":")[0]: int(line.split()[1])
                   for line in (self.proc / "meminfo").read_text().splitlines() if line}
        memory_mb = (meminfo["MemTotal"] - meminfo["MemAvailable"]) / 1024
        open_fds = int((self.proc / "sys/fs/file-nr").read_text().split()[0])
        return {"cpu_percent": round(cpu, 1), "memory_mb": round(memory_mb, 1), "open_fds": open_fds}


def run_flags(host_cpu: list[float], send_lag_p99_ms: list[float], idle_ms: list[float]) -> dict:
    """The flag check of one run. host_cpu may be empty (no /proc): then it is not checked."""
    lag = np.asarray([x for x in send_lag_p99_ms if x == x], dtype=float)  # empty cells are NaN
    lag_seconds = int((lag > LAG_LIMIT_MS).sum())
    idle_median = float(np.median(idle_ms))
    cpu_max = max(host_cpu) if host_cpu else None
    flags = []
    if cpu_max is not None and cpu_max > HOST_CPU_LIMIT_PCT:
        flags.append(f"host_cpu {cpu_max:g}% > {HOST_CPU_LIMIT_PCT}%")
    if lag_seconds > LAG_SECONDS_ALLOWED:
        flags.append(f"send_lag {lag_seconds} s with p99 > {LAG_LIMIT_MS} ms")
    if idle_median > IDLE_LIMIT_MS:
        flags.append(f"idle_latency {idle_median:.1f} ms > {IDLE_LIMIT_MS} ms")
    return {"flags": flags, "host_cpu_max": cpu_max, "lag_seconds_over_limit": lag_seconds,
            "idle_latency_median_ms": round(idle_median, 2)}
