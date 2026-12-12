# Decisions log

| Date | Decision |
|---|---|
| ≤ 2026-11-09 | Topic: retry-driven metastable failures, simulator + Docker testbed |
| ≤ 2026-11-09 | 4 mechanisms (2 client, 2 server), all in simulator and testbed |
| ≤ 2026-11-09 | 8 weeks planned + 2 weeks buffer |
| 2026-11-09 | Five-outcome definition with extended runs; H1 uses "metastability-consistent non-recovery" |
| 2026-11-23 | Reframe as decision guide; title "When to Use Which Mitigation? ..." |
| 2026-11-23 | Simulator validity as validation step in methods (3 RQs) |
| 2026-11-23 | Testbed in Python asyncio |
| 2026-11-23 | Service time: sleep inside workers + small CPU-work robustness check |
| 2026-11-23 | Assumed (not objected): analytical model chapter, finer simulator grid, guide check, definition tweak, shared retry budget, own heapq engine |
| 2026-11-23 | 9 configurations (4 client × server pairs only) |
| 2026-11-23 | Main testbed runs on a dedicated Linux machine |
| 2026-11-23 | Monorepo with `plan/`, `experiment/`, `thesis/` |
| 2026-11-23 | Hypotheses trimmed to H1–H5 + simulator/testbed agreement criterion |
| 2026-11-23 | Client retries: R = 3, retry on timeouts and errors, exponential backoff 100/200/400 ms with full jitter, T = 1 s per attempt |
| 2026-11-23 | Simulator grid: 5 loads (50–90%) × 6 slowdown durations (1–40 s), slowdown factor k = 2, 10 seeds (3,300 runs) |
| 2026-11-27 | Load and model defined per backend B: μ = one backend's capacity, ρ = load on B, generator total rate = ρμ ÷ s_B |
| 2026-11-27 | Retries keep their key (same backend); no failover, an open breaker rejects |
| 2026-11-27 | Thresholds use requests in system N (waiting + in service): N* = μT with the current phase's capacity (100 normal, 50 during slowdown) |
| 2026-11-27 | Shared retry budget: B's effective ratio b/s_B, recovery if b < s_B(1/ρ − 1), stated as steady-state approximation |
| 2026-11-27 | Deadline drop: drop if now + S ≥ attempt deadline, nominal S = 40 ms; gateway drops expired only |
| 2026-11-27 | Deadlines per attempt; goodput by per-attempt deadline (primary), request latency first send → success (secondary); recovery judged on B's goodput |
| 2026-11-27 | Log client attempts per backend and gateway forwarded per backend separately; offered work = forwarded to B |
| 2026-11-27 | Simplified to **one backend** (was A healthy + B slowed). With key routing and no failover A never interacts with B; breaker cost for partial traffic and shared-budget dilution (b/s) derived analytically. Supersedes the per-backend / s_B entries above; retry budget rule back to b < 1/ρ − 1 |
| 2026-11-27 | Prof. feedback: core = 2 mechanisms (retry budget, deadline drop) + their pair, 6 configurations; circuit breaker and load shedding = phase 2 if time |
| 2026-11-27 | Phase 2 go/no-go at end of week 4; phase 2 parameters fixed at the go decision |
| 2026-11-27 | Load shedding (phase 2) as backend admission on N (actual outstanding work), not a gateway counter |
| 2026-11-27 | Retry budget: b = 20%, bucket capacity C = 10 tokens, starts full |
| 2026-11-27 | Model predictions presented as approximations under explicit assumptions A1–A6 |
| 2026-11-27 | Optional work demoted to "only if time": testbed CPU robustness check, testbed guide check, 4th testbed scenario |
| 2026-11-27 | H5 rewritten: pair recovers faster with less wasted work than either alone; budget alone fails at 90% load, deadline drop alone recovers more slowly (old "neither recovers alone" contradicted the prototype) |
| 2026-11-27 | RQ3 reworded: combination benefit = recovers, time to recovery, wasted work (matches new H5) |
| 2026-11-27 | Model: retry-budget inequality stated as sufficient (fluid-model drainage), not necessary; t_resp ≥ S; D* only for 1/k < ρ < 1 |
| 2026-11-27 | H2, H4, H5 quantified and agreement criterion defined (cells, majority class, 3 classes, ties = disagreement); thresholds 🟡 until confirmed |
| 2026-11-27 | Budget condition: given B > μT, iff in the fluid model (corrects the "sufficient, not necessary" wording); prediction in the real system |
| 2026-11-27 | H5: main benefit = less wasted work and fewer attempts; TTR ratio only where deadline drop alone takes > 5 s (avoids floor effect) |
| 2026-11-27 | Agreement criterion: scenario B compared by share of non-recovering runs (±30 pp), A and C by majority class |
| 2026-11-27 | Testbed machine: old laptop with Fedora (was Ubuntu or cloud VM) |
| 2026-11-27 | Timeouts decided by the client only; gateway stops waiting at the attempt deadline, no timeout response, late backend responses discarded and counted |
| 2026-11-28 | Backend frozen at 4 workers × 40 ms (design μ = 100); all runs, simulator inputs and model predictions use measured μ from calibration |
| 2026-11-28 | Testbed transport: plain asyncio TCP, JSON lines, a few persistent multiplexed connections per hop |
| 2026-11-28 | Alte Leipziger confirmed: company-independent topic is fine |
| 2026-11-28 | Implementation plan (`11`) confirmed: testbed baseline before simulator baseline; `06` week table follows it; client unit tests added to step 4 |
| 2026-11-29 | H4 without fixed thresholds: no measurable cost = 95% CI of the difference to the baseline within ± one baseline SD (cost side only); outcomes supports / refutes / inconclusive; replaces 98% goodput, 1.1× p99, +0.5 pp |
| 2026-11-29 | Calendar: work starts 30.11.2026; 4 phases with Christmas break; writing alongside (background/related work in phase 1, model/methodology in phase 2 for the Leseprobe 31.01); submission 04.03.2027 |
| 2026-11-30 | Run timeline: warm-up 30 s (excluded), trigger at t = 30 s, pre-trigger reference = mean goodput t = 10–30 s, observation 120 s, grace 5 s; healthy-state runs 30 s + 120 s |
| 2026-11-30 | Recovered = 5 s mean goodput ≥ 90% of pre-trigger level (was: each of 5 consecutive seconds ≥ 90%; Poisson noise would delay detection) |
| 2026-11-30 | Deadline-dropped requests get no response; counted in backend per-second log |
| 2026-11-30 | Data formats (`02`): relative time in logs; load stored as ρ; frozen parameters as schema defaults; scenario_id in YAML, run_id = <env>_<scenario_id> (+ _rerun<n>); protocol statuses ok/error only; CSV per table per run; added late_responses_discarded and in_system |
| 2026-11-30 | Generator: 4 multiplexed connections; overdue sends catch up (sent late, lag recorded); intended_rate = scheduled sends per second; client_per_second gets send_lag_p99_ms, send_lag_max_ms |
| 2026-11-30 | Backend: 1% errors answered after normal service time; wasted work = service time of requests finishing after their deadline; trigger via control port; Docker now with placeholder CPU limits |
| 2026-12-01 | 1% random errors (`error_rate` = 0.01) in all runs, trigger and healthy-state |
| 2026-12-01 | H2 tested like H4: 95% CI of the difference in median time to recovery (budget − deadline drop, non-recovery censored) above 0 → supports, below → refutes, crossing → inconclusive; replaces "≥ 2 ×" (Exposé v3 states only the direction) |
| 2026-12-01 | CPU pinning on Fedora: backend CPU 1, gateway CPU 2, generator CPU 3 (one physical core each, no shared hyperthread siblings); core 0 for OS/Docker/SSH; OS not confined (option A), host CPU log shows interference |
| 2026-12-01 | Step 4 client: backoff from the moment of failure; late responses = timeout; timeout rows end_ts = deadline, latency = T; originals stop at window end, retries continue in grace, unresolved = timeout; separate seeded streams for arrivals and jitter; retries_scheduled at decision, attempts_retry at send; check: healthy ρ = 0.6, amplification 1.01 ± 0.003, 0 timeouts |
| 2026-12-01 | Step 5 analysis: sliding 5 s recovery windows inside the 120 s (last start +115 s); amplification per original from trigger to end of observation; stuck criteria over the last 30 s; optional extended result, else "not extended"; leftover case = unexplained; per_run.csv fields as in `11`; plot with 90% and μT lines |
| 2026-12-01 | Analysis rejects invalid runs (error, rerun): per-second table missing a second of the last 30 s, or pre-trigger goodput 0 |
| 2026-12-01 | Step 6: minimal run_one.py now; one shared wall-clock start for all components (start command gets `at`); fresh servers per run; Fedora Docker pinned; 80 req/s with design μ; seeds 1–3; baseline extended runs (observe 600 s, `_ext`); drain time reported, not pass/fail |
| 2026-12-07 | run_one: a failed or invalid run keeps its data under `<run_id>_failed` (then _failed2 …) and is not judged; `trigger_on` = end-of-second snapshot, not used by the analysis |
| 2026-12-07 | Step 7 simulator: fixed service time (k·S if service starts during the slowdown), zero transit delay, ok only strictly before the deadline, separate seeded streams (arrivals, jitter, errors), λ = ρ × 100, baseline and no_retry only until steps 9–10, snapshots at end of second, rates count originals, extended 600 s run for every run not recovered in the window, metadata with full scenario dict and launch time (bookkeeping only); tests: N at 50% load in [1.7, 2.5], backlog after 20 s at 80% within ±10% of 600 (5 seeds), client retry tests, same seed → same tables |
| 2026-12-07 | Model: A3 (no retries during the slowdown) replaced by A3′ (retry rounds from τ_j = t_s + Σ(T + ½·backoff), each +λ; budget caps retries at b·λ); B per configuration, D* computed numerically, drain times from the new B; derived after the step 6 spike, fixed before the simulator grid; the 80%/20 s cell is not evidence |
| 2026-12-07 | Step 8 model script: 150 cells, μ as input (calibrated μ for the committed file), deadline drop / pair only "recovers", empty cells outside 1/k < ρ < 1, drain 0 if B ≤ μT and empty if stuck, columns as in `11` |
| 2026-12-07 | Model output: committed prediction file in new tracked folder `experiment/results/`; column A_stuck renamed attempts_stuck (attempt rate when stuck per configuration), empty outside 1/k < ρ < 1 |
| 2026-12-07 | Steps 9–10 in parallel, two Claude sessions: simulator session does `simulator/`, testbed session does `testbed/`; only the testbed session edits `plan/`; same answers to overlapping questions; `common/` only by agreement; separate commits |
| 2026-12-07 | Step 9 retry budget: token +b at original send; checked and taken when the retry is decided; denied retry ends the request; counters as in `11`; positive control ρ = 0.7, D = 5 s, seeds 1–3, pass = recovers and retry ratio ≤ b + C/originals |
| 2026-12-07 | Step 9 details (both sessions): only `budget` in step 9, pair from step 10; exact token arithmetic (Fraction from text, 0.2 = 1/5); budget_tokens 3 decimals; retry ratio = amplification − 1 vs b + C/originals; shared files in `scenarios/positive/` (simulator session writes them); no check script |
| 2026-12-07 | Cross review of simulator and testbed after step 10 on both sides, against `plan/`; fixes only on the affected side; findings recorded; until then black-box comparison only |
| 2026-12-07 | Step 10 deadline drop: drop costs nothing, counted in dropped_deadline (not completed); error draw only when processed; boundary test as pure function; positive control ρ = 0.8, D = 20 s, seeds 1–3, pass = recovered and N < μT within 5 s after the slowdown; pair smoke run seed 1; testbed session writes the scenario files |
| 2026-12-08 | Cross review (simulator session → testbed): drain time uses the snapshot rule on both sides: row t = state at time t + 1, start at the row for the slowdown's end, drain = t + 1 − end (testbed reported 1 s too little; step 6 no-retry 27–31 → 28–32 s, VM step 10 try 6 → 7 s); testbed `completed_after_deadline` at or after the deadline (≥, as the simulator and the client); run report prints the model's prediction for the run's configuration; `expired_work_s` 6 decimals; budget test lower bound replaced by "every denial at < 1 token" (machine-speed independent) |
| 2026-12-08 | Cross review (testbed session → simulator), to be fixed by the simulator session: budget long-run test lower bound bN − 1 should be C + bN − 1; `trigger_on` uses the state at t + 1 instead of the second just ending (marks 29–48 instead of 30–49); TTR 0 printed as "-" (run.py line 114); `git_commit` without `+dirty` (suggestion) |
| 2026-12-08 | Cross-review findings fixed by the simulator session (verified by the testbed session, 22 simulator tests pass): budget long-run test lower bound C + bN − 1; `trigger_on` = state just before t + 1 (seconds 30–49 for a slowdown at 30–50 s); TTR 0 printed as 0 (run.py); `git_commit` adds `+dirty` when tracked files have uncommitted changes (changes the step 7 metadata decision "git commit = HEAD") |
| 2026-12-08 | Measured μ in the simulator: the frozen 40 ms is the testbed's configured service time; the simulator uses the effective S_eff = c ÷ μ_measured (≈ 41 ms), so both environments run at the same real load (λ = ρ · μ_measured); nominal S for deadline drop stays 40 ms in both; resolves the contradiction raised by the simulator session (option a) |
| 2026-12-08 | Step 11 calibration: steps 10 and 11 in parallel; shared schema `common/calibration.py` → `results/calibration.json` (tracked); calibration_version from the file's last commit; μ from a ramp 80–150% (10% steps, 10 s, no retries, errors 1%) over the seconds with all 4 workers busy; service-time spread measured in the testbed, simulator keeps a fixed service time; calibration on Fedora |
| 2026-12-08 | Step 11: one loader for everyone, `capacity(scenario, load_calibration())` (design 100 without a file); run_one uses it for rate, analysis μ and report, and `calibration_version()` for metadata; nominal S for deadline drop stays 40 ms |
| 2026-12-08 | Step 11 testbed procedure: saturated seconds = queue non-empty at both ends, steps ≥ 110%; service spread measured in the backend (MEASURE_SERVICE=1); logging overhead from totals with logging on vs. off; generator check at 400/s; limits in the container; done-when incl. μ ±5% of design and repeat within ±2% |
| 2026-12-08 | Testbed positive controls: budget PASS 3/3, pair PASS, deadline drop recovers at once but fails the 5 s queue criterion 3/3 (A/B open). Interrupted run kept as `_failed` and rerun; first budget s03 counts, the unnecessary repeat kept as `_rerun1`. Measurement machine: sleep masked, `nouveau` blacklisted, hardware clock UTC |
| 2026-12-08 | Deadline drop positive control, option B: 5 s criterion failed (testbed 0/3, simulator 1/3) and is reported; new criterion = recovered and N < μT within 25 s (model no-retry drain time, fixed in `04` beforehand), tested on fresh seeds 4–6 in both environments with design μ |
| 2026-12-08 | Steps 9–10 passed in both environments (budget 3/3, pair, deadline drop 3/3 on seeds 4–6 with the 25 s criterion); simulator positive controls rerun at a clean commit (identical results) |
| 2026-12-12 | Step 11 done: Fedora calibration μ = 97.44 (repeat identical), committed in results/calibration.json; all later runs and the simulator use it (λ = ρ·μ, simulator S_eff ≈ 41.05 ms) |
| 2026-12-12 | Testbed healthy-state loads 60% and 90% |
| 2026-12-12 | Step 12: scenario files per grid in `scenarios/` (committed); healthy runs in run_one write tables + host table + metadata only; host table from /proc; flags host CPU > 50% in any second, > 3 s with send-lag p99 > 5 ms, idle latency (median of 20 probes before start) > 50 ms; flagged/failed → end of queue as _rerun<n>, max 2, then given_up; batch folder with order.csv + progress.csv, resume by same command; testbed one shuffled batch of 115, simulator parallel; extended testbed runs: lowest-seed non-recovering run per cell, baseline → B → rest; done-when check on throwaway scenarios (seeds ≥ 90, 30 s windows) |
| 2026-12-12 | Step 12: testbed batch refuses to start unless the CPU governor is `performance`; extended testbed run per cell = lowest seed among runs classed `not_extended` (only those change class through an extension) |
| 2026-12-12 | Step 12 additions: testbed runs write flags.json (read by the batch); simulator batch writes per_run.csv for trigger runs (run.py unchanged); a killed run counts as a failed try |
| 2026-12-12 | Pilot run folders (steps 6–10, design μ = 100) moved to `data/pilot/` on Mac and Fedora, so main-run ids never collide with them |
| 2026-12-12 | Step 12 done: kill + resume check on Fedora passed (runner_check batch, pkill -9 and Ctrl-C, 10/10 ok, extended run lowest seed, no flags) |
| 2026-12-12 | H2 large backlog = measured baseline N at end of slowdown (median over seeds) ≥ 3 × μT; H5 thresholds and agreement criterion (≥ 80%, B ±30 pp) confirmed as proposed |
| 2026-12-12 | CI methods: H4 Welch's t-interval for the difference of means, band = sample SD of baseline runs; H2 median TTR by Kaplan–Meier convention (censored if fewer than half recover), percentile bootstrap of the median difference (10,000 resamples within each configuration, fixed analysis seed) |
| 2026-12-12 | Step 8 done: model predictions with μ = 97.44 committed (a0befb9) before the main runs |
| 2026-12-12 | No CPU temperature check on Fedora (testbed load 1–3%); simulator cross-check on Fedora dropped after a hard crash under full load; simulator runs on the Mac only (reference set) |
| 2026-12-12 | Step 13: order 13a/13b/13c; tables in results/, figures as PDF in results/figures/; per-run table from per_run.csv + raw tables (n_end_slowdown, wasted work = expired work ÷ (c·(D + 120 s)), attempts_last30); per-cell fields with Kaplan–Meier quantiles; A/B/C picker rule with tie-breaks fixed before the per-cell map; H1 test; H5 comparisons by bootstrap as H2; H4 metric definitions; model vs. simulator comparison set |
| 2026-12-12 | Testbed scenarios picked by the fixed rule: A = 60%/2 s, B = 90%/2 s, C = 80%/20 s (frozen with their 75 files) |
