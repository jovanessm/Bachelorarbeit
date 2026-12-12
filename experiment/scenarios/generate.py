"""Write the scenario files of the grids (plan/03, plan/11 step 12).

    cd experiment
    uv run python -m scenarios.generate                                 # simulator grids + testbed healthy runs
    uv run python -m scenarios.generate --tb A=0.6,2 B=0.7,5 C=0.8,20   # + testbed trigger runs (A/B/C frozen in step 13)

Folders: scenarios/sim_trigger/ (1,500), scenarios/sim_healthy/ (200), scenarios/tb/healthy/ (40),
scenarios/tb/A|B|C/ (25 each). An existing file is left alone if it describes the same scenario, otherwise it is an error.
"""

import argparse
from pathlib import Path

from common.scenario import Scenario, load_scenario, make_scenario_id, save_scenario

TRIGGER_CONFIGS = ("baseline", "budget", "deadline_drop", "budget_deadline_drop", "no_retry")
HEALTHY_CONFIGS = ("baseline", "budget", "deadline_drop", "budget_deadline_drop")
SIM_LOADS = (0.5, 0.6, 0.7, 0.8, 0.9)
SIM_DURATIONS_S = (1, 2, 5, 10, 20, 40)
SIM_SEEDS = range(1, 11)
TB_HEALTHY_LOADS = (0.6, 0.9)
TB_SEEDS = range(1, 6)  # one seed per repetition
HERE = Path(__file__).resolve().parent


def scenario(config: str, kind: str, rho: float, slowdown_s: float | None, seed: int) -> Scenario:
    """A scenario with the frozen defaults; only the varying fields are set."""
    return Scenario(scenario_id=make_scenario_id(config, kind, rho, slowdown_s, seed), kind=kind,
                    config=config, seed=seed, rho=rho, slowdown_s=slowdown_s)


def sim_trigger() -> list[Scenario]:
    return [scenario(c, "trigger", rho, float(d), s)
            for c in TRIGGER_CONFIGS for rho in SIM_LOADS for d in SIM_DURATIONS_S for s in SIM_SEEDS]


def sim_healthy() -> list[Scenario]:
    return [scenario(c, "healthy", rho, None, s) for c in HEALTHY_CONFIGS for rho in SIM_LOADS for s in SIM_SEEDS]


def tb_healthy() -> list[Scenario]:
    return [scenario(c, "healthy", rho, None, s) for c in HEALTHY_CONFIGS for rho in TB_HEALTHY_LOADS for s in TB_SEEDS]


def tb_trigger(rho: float, slowdown_s: float) -> list[Scenario]:
    return [scenario(c, "trigger", rho, slowdown_s, s) for c in TRIGGER_CONFIGS for s in TB_SEEDS]


def write_all(scenarios: list[Scenario], folder: Path) -> int:
    """Write one YAML file per scenario; returns how many files were new."""
    folder.mkdir(parents=True, exist_ok=True)
    new = 0
    for sc in scenarios:
        path = folder / f"{sc.scenario_id}.yaml"
        if path.exists():
            if load_scenario(path) != sc:
                raise SystemExit(f"{path} exists with different content: not overwriting")
        else:
            save_scenario(sc, path)
            new += 1
    return new


def parse_tb(text: str) -> tuple[str, float, float]:
    """"B=0.7,5" → ("B", 0.7, 5.0)."""
    label, values = text.split("=")
    rho, slowdown_s = values.split(",")
    if label not in ("A", "B", "C"):
        raise argparse.ArgumentTypeError("label must be A, B or C")
    return label, float(rho), float(slowdown_s)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tb", nargs="+", type=parse_tb, default=[], metavar="LABEL=RHO,D",
                        help="frozen testbed trigger scenarios, e.g. A=0.6,2 B=0.7,5 C=0.8,20")
    args = parser.parse_args()
    jobs = [(sim_trigger(), HERE / "sim_trigger"), (sim_healthy(), HERE / "sim_healthy"),
            (tb_healthy(), HERE / "tb" / "healthy")]
    jobs += [(tb_trigger(rho, d), HERE / "tb" / label) for label, rho, d in args.tb]
    for scenarios, folder in jobs:
        new = write_all(scenarios, folder)
        print(f"{folder.relative_to(HERE.parent)}: {len(scenarios)} scenarios, {new} new files")


if __name__ == "__main__":
    main()
