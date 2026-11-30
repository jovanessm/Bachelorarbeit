"""Scenario files: one YAML file describes one run.

Simulator and testbed read the same files. Load is stored as rho (fraction of
capacity); the runner turns it into a rate using the measured capacity.
"""

import warnings
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Config = Literal["baseline", "budget", "deadline_drop", "budget_deadline_drop", "no_retry"]
Kind = Literal["trigger", "healthy"]
Env = Literal["sim", "tb"]


def make_scenario_id(config: str, kind: str, rho: float, slowdown_s: float | None, seed: int) -> str:
    """<config>_<kind>_rho<load %>_d<duration s>_s<seed>; healthy runs have no _d part."""
    parts = [config, kind, f"rho{round(rho * 100)}"]
    if kind == "trigger":
        parts.append(f"d{slowdown_s:g}")
    parts.append(f"s{seed:02d}")
    return "_".join(parts)


def make_run_id(env: Env, scenario_id: str, rerun: int = 0) -> str:
    """<env>_<scenario_id>, plus _rerun<n> for a repeated flagged run."""
    run_id = f"{env}_{scenario_id}"
    if rerun > 0:
        run_id += f"_rerun{rerun}"
    return run_id


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # What varies between runs
    scenario_id: str
    kind: Kind
    config: Config
    seed: int = Field(ge=0)
    rho: float = Field(gt=0, lt=1)
    slowdown_s: float | None = Field(default=None, gt=0)

    # Timeline (decided 2026-11-30)
    warmup_s: float = 30
    trigger_at_s: float = 30
    reference_window_s: tuple[float, float] = (10, 30)
    observe_s: float = 120
    measure_s: float = 120
    grace_s: float = 5

    # Frozen parameters (plan/02, plan/06)
    timeout_s: float = 1.0
    max_retries: int = 3
    backoff_ms: tuple[int, ...] = (100, 200, 400)
    jitter: Literal["full"] = "full"
    budget_ratio: float = 0.2
    budget_capacity: float = 10
    nominal_service_ms: float = 40
    workers: int = 4
    service_ms: float = 40
    slowdown_factor: float = 2
    error_rate: float = Field(default=0.01, ge=0, lt=1)

    @model_validator(mode="after")
    def check_consistency(self) -> "Scenario":
        if self.kind == "trigger" and self.slowdown_s is None:
            raise ValueError("trigger runs need slowdown_s")
        if self.kind == "healthy" and self.slowdown_s is not None:
            raise ValueError("healthy runs have no slowdown_s")
        start, end = self.reference_window_s
        if not 0 <= start < end <= self.trigger_at_s:
            raise ValueError("reference_window_s must lie before the trigger")
        if len(self.backoff_ms) != self.max_retries:
            raise ValueError("backoff_ms needs one value per retry")
        expected = make_scenario_id(self.config, self.kind, self.rho, self.slowdown_s, self.seed)
        if self.scenario_id != expected:
            raise ValueError(f"scenario_id should be {expected!r}, got {self.scenario_id!r}")
        if self.kind == "trigger" and self.rho <= 1 / self.slowdown_factor:
            warnings.warn(
                f"{self.scenario_id}: rho <= 1/k, the model predicts no backlog during the slowdown",
                stacklevel=2,
            )
        return self


def load_scenario(path: Path) -> Scenario:
    with open(path) as f:
        return Scenario.model_validate(yaml.safe_load(f))


def save_scenario(scenario: Scenario, path: Path) -> None:
    with open(path, "w") as f:
        yaml.safe_dump(scenario.model_dump(mode="json"), f, sort_keys=False)
