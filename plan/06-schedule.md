# Schedule

## Official dates (from `thesis/org/schedule.md`)
| Date | Event |
|---|---|
| 03.11.2026 | Exposé v1 (done) |
| 24.11.2026 | Exposé v2 |
| 29.11.2026 | Exposé v3 |
| 02.12.2026 | Einzelgespräch |
| 16.12.2026 | 1st meeting Bachelormodul |
| 12.01.2027 | 2nd meeting Bachelormodul |
| 31.01.2027 | Submit Leseprobe |
| 02.02.2027 | Leseprobe discussion |
| 04.03.2027 | **Thesis submission** |
| 19.03.2027 | Kolloquium |

## Calendar ✅ (2026-11-29)
Work starts 30.11.2026. Official registration date still to confirm, it does not change this calendar.
| Phase | Period | Work (`11` steps) | Writing |
|---|---|---|---|
| 1 | 30.11 – 20.12 (3 wks) | Steps 0–7: testbed + simulator baseline, **week-2 checkpoint** | Background, related work |
| Break | 21.12 – 03.01 | Christmas (light work at most) | |
| 2 | 04.01 – 24.01 (3 wks) | Steps 8–12: mechanisms, calibration, runner, **phase 2 go/no-go** | Analytical model, methodology |
| 3 | 25.01 – 14.02 (3 wks) | Main runs, analysis, decision guide, guide check | **Leseprobe 31.01** (analytical model + methodology) |
| 4 | 15.02 – 04.03 (2.5 wks) | Essential reruns only | Results, guide, discussion, introduction, revision, **submission 04.03** |
The week numbers below (8-week plan) map onto these phases: weeks 1–2 → phase 1, weeks 3–4 → phase 2, weeks 5–6 → phase 3, weeks 7–8 + buffer → phase 4.

## 8-week plan ✅ (+ weeks 9–10 buffer; writing runs alongside from week 1)
| Week | Focus | Exit deliverable |
|---|---|---|
| 0 (before start) | 1–2 day spike on the Mac: minimal testbed shows stuck baseline + recovering no-retry control ✅ | Go for topic |
| 1 | Literature check, frozen definitions/parameters; repo + shared contract, open-loop generator check, testbed backend + gateway (`11` steps 0–3) | Research protocol, outline |
| 2 | Testbed client with retries, minimal analysis, testbed baseline + controls with day-1 checks (pool limits, ulimit, stale work, hidden queue limits), then simulator baseline (`11` steps 4–7) | **Checkpoint:** both environments show stuck baseline + recovering no-retry control (first real check of the single-backend design; prototype evidence is simulation only) |
| 3 | Model predictions script; core mechanisms (retry budget, deadline drop) in simulator, unit tests, positive controls (`11` steps 8–10) | Simulator ready |
| 4 | Core mechanisms in testbed, telemetry, calibration, runner + grid (`11` steps 9–12) | Testbed ready; **go/no-go for phase 2** |
| 5 | Core simulator grid + testbed runs (nights); if go: breaker + shedding in simulator | Raw dataset |
| 6 | Analysis, decision guide, guide check; if go: phase 2 simulator runs (testbed only if time) | Figures, tables, guide |
| 7 | Full draft | Draft |
| 8 | Review, essential reruns, references, reproduction package | Submission-ready |

**Core parameters frozen by end of week 1 ✅:** b = 20%, C = 10, nominal S = 40 ms, T, R, backoff, k, workers c = 4, service time 40 ms.

## Phase 2 go/no-go (end of week 4) ✅
Go only if: the week-2 checkpoint passed, both core mechanisms pass their positive controls in simulator and testbed, and the schedule has not slipped. Phase 2 parameters (breaker threshold and open time, shedding limit L) are fixed at the go decision, before any phase 2 run. No-go: circuit breaker and load shedding → future work, with the analytical predictions from `04`.

**Cut order if late:** see `03-experiments.md` ("only if time" items → phase 2 testbed → phase 2 entirely → testbed reps 5 → 3 → scenarios). Never cut: controls, mechanism verification, simulator vs. testbed check.

## Fallback (if week-2 checkpoint fails) ✅ drafted
Narrower study of post-overload recovery speed, stating clearly that metastability was not demonstrated.
- Title: *Evaluating Client-Side and Server-Side Mitigations for Retry-Amplified Overload Recovery: A Simulation and Testbed Study*
- RQs: (1) how load and slowdown duration affect time to recovery; (2) how mechanisms alone and in pairs affect recovery time, wasted work, goodput; (3) how well the simulator reproduces the testbed and which testbed properties explain differences.
- The validation criterion becomes rank agreement (Spearman ρ ≥ 0.8), fixed before the runs.
