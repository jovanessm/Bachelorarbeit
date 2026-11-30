"""Log files written by simulator and testbed, one folder per run.

All times are seconds since run start. Per-second tables use t = whole second.
"""

import csv
import json
from pathlib import Path

TABLES: dict[str, tuple[str, ...]] = {
    "client_attempts": (
        "run_id", "request_id", "attempt", "send_ts", "deadline_ts", "end_ts",
        "outcome", "latency_ms",
    ),
    "client_per_second": (
        "t", "intended_rate", "actual_rate", "attempts_original", "attempts_retry",
        "retries_scheduled", "retries_denied_budget", "budget_tokens", "in_flight",
        "send_lag_p99_ms", "send_lag_max_ms",
    ),
    "gateway_per_second": (
        "t", "received_original", "received_retry", "forwarded_original", "forwarded_retry",
        "dropped_expired_original", "dropped_expired_retry", "late_responses_discarded",
        "in_flight",
    ),
    "backend_per_second": (
        "t", "queue_length", "in_system", "arrivals", "completed", "completed_after_deadline",
        "dropped_deadline", "busy_workers", "expired_work_s", "trigger_on",
    ),
    "host_per_second": ("t", "cpu_percent", "memory_mb", "open_fds"),  # testbed only
}

# Client outcome per attempt (plan/02). rejected_* only occur in phase 2.
OUTCOMES = ("ok", "timeout", "rejected_shed", "rejected_breaker", "error")

METADATA_KEYS = (
    "run_id", "scenario", "config", "seed", "machine", "calibration_version", "git_commit",
    "started_at",
)


def write_table(run_dir: Path, table: str, rows: list[dict]) -> Path:
    """Write one table as CSV; every row must have exactly the table's columns."""
    columns = TABLES[table]
    path = run_dir / f"{table}.csv"
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)
    return path


def read_table(run_dir: Path, table: str) -> list[dict]:
    """Read one table; fails if the header does not match the expected columns."""
    path = run_dir / f"{table}.csv"
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != TABLES[table]:
            raise ValueError(f"{path}: unexpected columns {reader.fieldnames}")
        return list(reader)


def write_metadata(run_dir: Path, metadata: dict) -> Path:
    if set(metadata) != set(METADATA_KEYS):
        raise ValueError(f"metadata keys must be {METADATA_KEYS}")
    path = run_dir / "metadata.json"
    path.write_text(json.dumps(metadata, indent=2))
    return path


def read_metadata(run_dir: Path) -> dict:
    return json.loads((run_dir / "metadata.json").read_text())
