"""Pick testbed scenarios A, B, C from the simulator's baseline map (plan/03, rule fixed 2026-12-12).

    cd experiment
    uv run python -m analysis.pick_scenarios          # reads results/sim_per_cell.csv

Stuck = not recovered within the 120 s observation window.
A (mild):     ρ 0.6, D 2 s if all baseline seeds recover; else the longest D ≤ 2 s at ρ 0.6 where all recover.
B (boundary): among cells with 3–7 of 10 baseline seeds stuck, the one closest to 5;
              ties → load closest to 0.7, then the shorter D.
C (severe):   ρ 0.8, D 20 s if all baseline seeds are stuck and the median N at the end of the slowdown
              is ≥ 3 × μT; else among cells with ρ ≥ 0.8 and D ≥ 10 s meeting this, the lowest load,
              then the shortest D.
Prints the choice and the generate command; the files are committed before the testbed batch (frozen).
"""

from pathlib import Path

import pandas as pd

from common.calibration import capacity, load_calibration
from common.scenario import Scenario

PER_CELL = Path("results/sim_per_cell.csv")


def baseline_cells(cells: pd.DataFrame) -> pd.DataFrame:
    base = cells[cells["config"] == "baseline"].copy()
    base["stuck"] = base["runs"] - (base["share_recovered"] * base["runs"]).round().astype(int)
    return base


def pick_a(base: pd.DataFrame) -> pd.Series | None:
    ok = base[(base["rho"] == 0.6) & (base["slowdown_s"] <= 2) & (base["stuck"] == 0)]
    return ok.sort_values("slowdown_s").iloc[-1] if len(ok) else None  # D = 2 s if it qualifies


def pick_b(base: pd.DataFrame) -> pd.Series | None:
    ok = base[(base["stuck"] >= 0.3 * base["runs"]) & (base["stuck"] <= 0.7 * base["runs"])].copy()
    if not len(ok):
        return None
    ok["distance"] = (ok["stuck"] - ok["runs"] / 2).abs()
    ok["load_distance"] = (ok["rho"] - 0.7).abs().round(6)  # 0.6 and 0.8 tie exactly (no float noise)
    return ok.sort_values(["distance", "load_distance", "slowdown_s"]).iloc[0]


def pick_c(base: pd.DataFrame, mu_t: float) -> pd.Series | None:
    ok = base[(base["rho"] >= 0.8) & (base["slowdown_s"] >= 10) & (base["stuck"] == base["runs"])
              & (base["n_end_slowdown_median"] >= 3 * mu_t)]
    preferred = ok[(ok["rho"] == 0.8) & (ok["slowdown_s"] == 20)]
    if len(preferred):
        return preferred.iloc[0]
    return ok.sort_values(["rho", "slowdown_s"]).iloc[0] if len(ok) else None


def main() -> None:
    cells = pd.read_csv(PER_CELL)
    base = baseline_cells(cells)
    scenario = Scenario(scenario_id="baseline_trigger_rho80_d20_s01", kind="trigger", config="baseline",
                        seed=1, rho=0.8, slowdown_s=20)  # only for μ and T
    mu_t = capacity(scenario, load_calibration()) * scenario.timeout_s
    picks = {"A": pick_a(base), "B": pick_b(base), "C": pick_c(base, mu_t)}
    for label, cell in picks.items():
        if cell is None:
            print(f"{label}: no cell meets the rule")
            continue
        print(f"{label}: rho {cell['rho']:g}, D {cell['slowdown_s']:g} s | baseline stuck {cell['stuck']}/{cell['runs']}, "
              f"median N at slowdown end {cell['n_end_slowdown_median']:g} (3 x muT = {3 * mu_t:g})")
    if all(cell is not None for cell in picks.values()):
        args = " ".join(f"{label}={cell['rho']:g},{cell['slowdown_s']:g}" for label, cell in picks.items())
        print(f"\nfreeze: uv run python -m scenarios.generate --tb {args}")


if __name__ == "__main__":
    main()
