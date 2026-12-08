"""Calibration result (plan/02, step 11): measured on the testbed machine by runner/calibrate.py,
read by the runner, the simulator and the analysis. Stored in results/calibration.json (tracked in Git).

Without a calibration file the design capacity is used (workers ÷ service time = 4 ÷ 40 ms = 100 req/s)
and run metadata says so.
"""

import json
import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from common.scenario import Scenario

CALIBRATION_FILE = Path(__file__).resolve().parent.parent / "results" / "calibration.json"
NO_CALIBRATION = "none (design mu = 100)"


class Calibration(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mu: float = Field(gt=0)  # measured capacity, req/s
    service_ms_p50: float = Field(gt=0)  # measured service time per request (spread)
    service_ms_p99: float = Field(gt=0)
    logging_overhead_pct: float  # logging on vs. off
    generator_max_deviation_pct: float = Field(ge=0)  # generator check: worst per-second rate deviation
    generator_send_lag_p99_ms: float = Field(ge=0)
    somaxconn: int = Field(gt=0)  # OS / queue limits
    nofile: int = Field(gt=0)
    machine: str
    git_commit: str
    created_at: str


def save_calibration(calibration: Calibration, path: Path = CALIBRATION_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(calibration.model_dump(), indent=2) + "\n")


def load_calibration(path: Path = CALIBRATION_FILE) -> Calibration | None:
    """The calibration, or None if there is no file yet (then the design capacity applies)."""
    if not path.exists():
        return None
    return Calibration.model_validate_json(path.read_text())


def capacity(scenario: Scenario, calibration: Calibration | None) -> float:
    """μ for a run: measured if calibrated, else the design value workers ÷ service time."""
    if calibration is not None:
        return calibration.mu
    return scenario.workers / (scenario.service_ms / 1000)


def calibration_version(path: Path = CALIBRATION_FILE) -> str:
    """For run metadata: the last commit of the calibration file (+dirty if changed since),
    "untracked" if it is not in Git yet, NO_CALIBRATION if there is no file."""
    if not path.exists():
        return NO_CALIBRATION

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], capture_output=True, text=True, check=True,
                              cwd=path.parent).stdout.strip()

    try:
        commit = git("log", "-1", "--format=%H", "--", path.name)
        if not commit:
            return "untracked"
        return commit + ("+dirty" if git("status", "--porcelain", "--", path.name) else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
