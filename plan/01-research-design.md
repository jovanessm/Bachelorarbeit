# Research design

## Research questions ✅
1. **RQ1, Vulnerability:** Under which baseline loads and slowdown durations does an unprotected service chain with client retries fail to recover after the slowdown ends?
2. **RQ2, Strategy selection:** Which single mitigation (core: retry budget, deadline drop; phase 2 if time: circuit breaker, load shedding) prevents or ends the failure under which conditions, and at what cost in normal operation?
3. **RQ3, Combination:** Under which conditions does combining a client-side and a server-side mitigation improve on either mitigation alone (whether it recovers, time to recovery, wasted work), and when is a single mitigation sufficient?

## Hypotheses ✅
| # | Hypothesis | RQ |
|---|---|---|
| H1 | Above a load-dependent slowdown duration, the unprotected chain ends in metastability-consistent non-recovery, while the no-retry control under the same trigger recovers. Test ✅ (2026-12-12): supports if the no-retry control is never metastability-consistent (all runs recover, within the window or in the extended run) and, for each load at which the baseline gets stuck, there is a duration from which the baseline majority is metastability-consistent for all longer durations; refutes if the no-retry control gets stuck in any cell or the baseline never does; loads at which the baseline never gets stuck are reported, not counted against H1. | RQ1 |
| H2 | After a large stale backlog has formed (N ≥ 3 × μT at the end of the slowdown ✅ 2026-12-12: measured baseline N at the end of the slowdown, median over seeds, not the model's B), retry budget alone recovers more slowly than deadline drop alone. Test ✅ (2026-12-01, same style as H4), per such simulator cell and testbed scenario C: 95% confidence interval of the difference in median time to recovery (budget − deadline drop; non-recovery counts as censored, slower than any recovery) lies entirely above 0 → supports; entirely below 0 → refutes; crosses 0 → inconclusive. CI ✅ (2026-12-12): median time to recovery = time by which half of the runs have recovered (Kaplan–Meier convention; not recovered if fewer than half recover within 120 s); percentile bootstrap of the difference in medians, seeds resampled with replacement within each configuration, 10,000 resamples, fixed analysis seed, 2.5% and 97.5% points. | RQ2 |
| H3 (phase 2 only) | Load shedding restores recovery only if its queue limit is at most about μT; with a higher limit the system stays stuck. The circuit breaker restores recovery, but fails all requests to the slowed backend while open, so its time to recovery grows with the open time. (Rewritten 2026-11-23 after prototype, see `10-prototype-findings.md`.) | RQ2 |
| H4 | In normal operation (healthy-state runs, 1% random errors), retry budget and deadline drop cause no measurable cost at any tested load: differences to the unprotected baseline stay within the baseline's run-to-run spread. Test ✅ (2026-11-29), per mechanism × load × metric (goodput, p99 request latency, request failure rate), cost side only: the 95% confidence interval of the difference (mechanism − baseline) lies entirely within ± one standard deviation of the baseline across seeds/repetitions → supports; lies entirely beyond it → refutes; crosses it → inconclusive. CI ✅ (2026-12-12): Welch's t-interval for the difference of the means; the band uses the sample standard deviation of the baseline runs. Metrics ✅ (2026-12-12) over the 120 s measurement window after the 30 s warm-up: goodput = mean per second; p99 request latency (first send → success) over the originals sent in the window; request failure rate = share of those originals failing after all retries. H4 is refuted if any case refutes (report where); inconclusive cases are reported, not counted as support. Phase 2 adds: load shedding rejects ≥ 1% 🟡 of requests at 90% load; circuit breaker false trips. | RQ2 |
| H5 | In high-load, long-slowdown cells (ρ ≥ 0.8 and D ≥ 10 s ✅; testbed scenario C), retry budget + deadline drop recovers in all seeds with less wasted work and fewer attempts than either mechanism alone; its median time to recovery is never longer than that of the better single mechanism, and ≤ 0.5 × that of deadline drop alone in cells where deadline drop alone takes > 5 s ✅ (avoids comparing near-instant recoveries). The retry budget alone is predicted to fail at 90% load (b = 20% > 1/ρ − 1, fluid model; near the boundary, so tested, not assumed); deadline drop alone recovers but more slowly. In low-load, short-slowdown cells (ρ ≤ 0.6 and D ≤ 2 s ✅; scenario A), both single mechanisms recover in all seeds and the pair's median time to recovery is within 1 s ✅ of the better one. Median time to recovery as in H2. Comparisons (wasted work, attempts, time to recovery) with the same bootstrap interval as H2 (supports / refutes / inconclusive per comparison); "recovers in all seeds" is a count ✅ (2026-12-12). (Thresholds confirmed 2026-12-12.) (Rewritten 2026-11-27: in the prototype deadline drop alone already recovered, so "neither recovers alone" would fail in every cell.) | RQ3 |
| Criterion | Simulator and testbed agree on the outcome class in ≥ 80% of validation cells ✅ (2026-12-12). Cell = testbed scenario × configuration with a trigger (core: 3 scenarios × 5 = 15 cells). Scenarios A and C: class per cell = majority over the testbed reps, and over the simulator seeds at the same calibrated parameters, using 3 classes: recovered, slow recovery, non-recovery (metastability-consistent and not-extended merged); ties count as disagreement. Scenario B (boundary, chosen at 30–70% stuck, so its majority is close to a coin flip): compare the share of non-recovering runs instead; a cell agrees if simulator and testbed shares differ by ≤ 30 percentage points ✅. Cells with unexplained non-recovery are excluded and reported. Agreement = matching cells ÷ cells (core: ≥ 12 of 15). | Methods |

## Definitions ✅
| Term | Definition |
|---|---|
| Capacity μ | Max requests/s the backend can finish. Design value c workers ÷ service time S = 4 ÷ 40 ms = 100; all runs, simulator inputs and model predictions use the μ measured in calibration (`calibration.json`). The frozen 40 ms is the testbed's **configured** service time; the simulator models that system with the **effective** service time S_eff = c ÷ μ_measured (≈ 41 ms for μ = 97.5); the deadline-drop rule keeps the frozen nominal S = 40 ms in both environments (decided 2026-12-08) |
| Load ρ | Fresh arrival rate as a fraction of μ (λ = ρμ) |
| Goodput | Unique original requests that succeed: at least one attempt returned ok before that attempt's deadline (attempt send time + T). Counted in the 1 s interval of success. |
| Recovered | Mean goodput over 5 consecutive 1 s intervals ≥ 90% of the pre-trigger level (averaging over 5 s keeps Poisson noise from delaying the detection; changed 2026-11-30) |
| Pre-trigger level | Mean goodput per second over t = 10–30 s of the run (the 20 s before the trigger, after a 10 s ramp-up) |
| Run timeline | Warm-up 30 s (excluded from metrics) → trigger at t = 30 s, lasting D → 120 s observation window → ~5 s grace period. Healthy-state runs: 30 s warm-up + 120 s measurement, no trigger |
| Observation window | 120 s after the slowdown ends |
| Time to recovery | End of slowdown to start of the first 5 s window that meets the recovered rule. Runs that do not recover count as censored (> 120 s) in medians and comparisons |
| Retry amplification | Total attempts ÷ original requests |
| Request latency | First send of the original request to its successful response, across retries (max ≈ 4.7 s). Secondary metric, p50/p99. Not end-to-end deadline compliance |
| Request failure rate | Share of original requests that fail after all retries |
| Offered work | Attempts forwarded to the backend by the gateway per second (client attempts minus breaker rejections and gateway drops; requests shed at the backend count as offered but cost almost nothing) |
| Wasted work | Share of server processing spent on already-expired requests |
| Recovery boundary | Longest slowdown in the grid after which the chain still recovers |
| Healthy-state cost | Goodput, p99 request latency, rejection rate without trigger |
| Queue N | Requests in system at the backend (waiting + in service); waiting queue = N − busy workers; gateway in-flight logged separately; trend = slope of linear fit of N over last 30 s |

Report results in **relative units** (ρ, slowdown duration as multiple of timeout D/T), so the guide transfers to other systems.

## Outcome classes ✅
| Outcome | Criterion |
|---|---|
| Recovered | Recovered within the 120 s window |
| Slow recovery | Not recovered in window, but queue trend negative, or recovers in extended run |
| Metastability-consistent non-recovery | Not recovered; attempts forwarded to the backend ≥ μ; N trend ≥ 0 and N stays above μT; still not recovered in extended 10 min run |
| Non-recovery, not extended | Testbed only: not recovered, not selected for extension |
| Unexplained non-recovery | Not recovered, attempts forwarded to the backend below capacity: other cause, reported separately |

Metastability is defined by the sustaining loop, not by a time limit. Finite runs show consistency with metastability, not proof.

## Controls ✅
- **Healthy-state runs (no trigger):** baseline and every mitigation configuration separately, with 1% random errors; measure healthy-state cost (H4).
- **Random errors ✅ (2026-12-01):** 1% random error responses (`error_rate` = 0.01) in all runs, trigger and healthy-state alike, so both test the same system.
- **No-retry control:** same system and trigger, retries off. Must recover; proves retries sustain the failure. Not a proposed fix.

## Mechanism verification ✅
unit tests per mechanism, per-second mechanism telemetry, analytical prediction made beforehand, positive control per mechanism, agreement of two independent implementations (simulator, testbed).
