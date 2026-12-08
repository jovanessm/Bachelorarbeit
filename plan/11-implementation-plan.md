# Implementation plan (core only) ✅

Step-by-step order for implementing the core (retry budget, deadline drop, their pair, baseline, no-retry control). Phase 2 and "only if time" items are not in here. Proposed 2026-11-27, confirmed 2026-11-28. 

## Principles
- **Riskiest first.** The testbed baseline is the one thing the prototype has not shown. It comes before the simulator and before any mechanism.
- **One contract, two implementations.** Protocol, scenario schema and CSV formats are shared code (`common/`). Client, gateway, backend and mechanisms are written separately in simulator and testbed (mechanism verification, `01`).
- **Every step ends with a check** you can run, not just code that exists.
- **No mechanism before the baseline is stuck** in both environments (week-2 checkpoint, `06`).

## Code layout
```
experiment/
├── pyproject.toml, uv.lock
├── common/       # protocol, scenario schema, log schemas, CSV writers, seeding
├── scenarios/    # YAML files + grid generator
├── testbed/      # generator, gateway, backend, docker-compose.yml, Dockerfile
├── simulator/    # heapq engine + client/gateway/backend modules
├── runner/       # run_one, run_batch, calibrate.py, setup.sh
├── analysis/     # per-second → per-run → per-cell → guide; model.py; plots
├── tests/
└── data/         # gitignored
```

## Step 0: Repo setup (½ day) ✅ 2026-11-27
- [x] uv project in `experiment/`, Python 3.12, deps: pydantic, pyyaml, pandas, numpy, scipy, matplotlib, pytest (dev group).
- [x] Folder layout above, `.gitignore` for `data/`.
- [x] One dummy test passes with `uv run pytest`.

**Done when:** a fresh clone runs `uv sync && uv run pytest` without errors.

## Step 1: Shared contract (1 day) ✅ 2026-11-30
- [x] `common/scenario.py`: pydantic model, field names as decided in `02` (Data formats), frozen parameters as defaults, unknown fields rejected, consistency checks, warning for ρ ≤ 1/k.
- [x] Decided 2026-11-30 (`01`, `02`): warm-up 30 s, trigger at t = 30 s, pre-trigger reference = mean goodput t = 10–30 s, healthy-state runs 30 s + 120 s, deadline-dropped requests get no response. Field names for these are decided in step 1.
- [x] `common/protocol.py`: request message (id, attempt, send_ts, deadline_ts) and response (status `ok` / `error`; deadline-dropped requests get no response). JSON lines over TCP.
- [x] `common/logs.py`: column lists for client per-attempt, client per-second, gateway per-second, backend per-second, run metadata (fields as in `02` Logging / Data formats). One generic writer and reader that check the columns per table, plus metadata as JSON.
- [x] Load one hand-written YAML scenario from `scenarios/`.

**Done when:** a unit test round-trips a scenario YAML and writes/reads an empty CSV of each table.

## Step 2: Testbed generator alone (1–2 days) ✅ 2026-12-01
- [x] Open-loop Poisson sender with asyncio: schedule from precomputed exponential gaps on `loop.time()`, never wait for responses.
- [x] Dummy echo server that answers immediately.
- [x] Per-second log: intended vs. actual send rate, generator lag (actual minus scheduled send time).
- [x] A few persistent multiplexed connections (`02`): many requests in flight per connection, responses matched by request_id. `ulimit -n` and listen backlog generous anyway.
- [x] Decided 2026-11-30: 4 connections; generator checked as a plain Python process (no Docker); files `testbed/generator.py`, `testbed/echo_server.py`, `testbed/check_generator.py` (`--rate`, `--duration`); overdue sends are sent late (catch up) and their lag recorded; lag columns added to `client_per_second`.

**Done when:** at 400 attempts/s for 60 s, actual rate is within ±2% of intended and p99 lag < 5 ms, on Mac and on the Fedora machine.

Status 2026-11-30: implemented, 26 tests pass. Check run in the Linux VM on the Mac (4 cores): worst per-second deviation 1.03%, p99 lag 3.8 ms → PASS. macOS native (Jovaness, 2026-11-30): worst deviation 0.28%, lag p50 0.26 ms, p99 1.11 ms, max 13.6 ms → PASS. Fedora laptop (2026-12-01, performance governor): worst deviation 0.79%, p99 lag 3.05 ms → PASS.

## Step 3: Testbed backend + gateway (2 days) ✅ 2026-12-01
- [x] Backend: `asyncio.Queue` (unbounded), `workers` tasks, each does `await asyncio.sleep(service_ms × factor)`. Stale work kept (no drop yet).
- [x] Trigger endpoint (control port): set factor = k at a time, reset after D.
- [x] Backend per-second sampler: queue length, N = queue + busy, arrivals, completed, completed after deadline, busy workers, time spent on expired work, trigger on/off.
- [x] 1% random error responses when `error_rate` > 0.
- [x] Gateway: forward, stop waiting at the attempt deadline (no timeout response; the client decides timeouts), discard and count late backend responses. Drop already-expired requests on arrival. Per-second counters (received, forwarded, dropped expired; split original / retry).
- [x] `docker-compose.yml`: 3 services, `cpus`/`cpuset` per container, raised listen backlog and ulimits (`setup.sh`). Written for gateway + backend; pinned 2026-12-01 (backend CPU 1, gateway CPU 2, generator CPU 3 via `taskset`); generator container follows in step 4/12.
- [x] Decided 2026-11-30: error responses come after the normal service time (errors use capacity); `expired_work_s` = service time of requests that finish after their attempt deadline; slowdown started via a control port (JSON command); Docker Compose written now with placeholder CPU limits 🟡, final values after the Fedora check.

**Done when:** a 100 req/s ramp shows capacity ≈ 100 req/s, and N during the slowdown grows at about λ − μ/k.

Status 2026-11-30: backend, gateway, control port, `check_backend.py`, Dockerfile, `docker-compose.yml` (gateway + backend, placeholder CPU limits; generator container follows in step 4/12), `runner/setup.sh`; 30 tests pass. Check (`uv run python -m testbed.check_backend --spawn`, plain processes): Linux VM (8 s steps) capacity 95.5 req/s (design 100, ±5%), backlog growth 34.6/s vs. λ − μ/k = 32.2 with measured μ (±15%) → PASS; macOS native (Jovaness) capacity 98.5, growth 33.8 vs 30.8 → PASS. Docker on Mac: capacity 95.8, growth 34.6 vs 32.1 → PASS. Fedora (2026-12-01, Docker 29.10.1, Compose v5.8.1): plain processes capacity 97.5, growth 34 → PASS; Docker unpinned 97.5, 34.1 vs 31.2 → PASS; Docker pinned (backend CPU 1, gateway CPU 2, generator `taskset -c 3`) 97.8, 34.0 vs 31.1 → PASS. Backlog grows 8–12% faster than the model in every run (systematic, within tolerance; note for model vs. simulator). Checks must wait a few seconds after `docker compose up -d` (gateway not yet listening → connection reset).

## Step 4: Testbed client with retries (1–2 days) ✅ 2026-12-01
- [x] Per attempt: timeout T, retry on timeout / error / rejection, R = 3, backoff 100/200/400 ms with full jitter, fresh deadline per retry.
- [x] Per-attempt rows in memory, written after the run (+ grace period).
- [x] Client per-second log: attempts original / retry, retries scheduled, in flight.
- [x] `config = no_retry` switches retries off.
- [x] Unit tests: retry limit R (never more than 4 attempts), backoff ranges per retry (full jitter within [0, backoff]), fresh deadline per retry, which outcomes trigger a retry, no retries in `no_retry`.
- [x] Decided 2026-12-01: backoff wait starts when the attempt failed (deadline for a timeout, arrival of the error response); a response after the client's deadline counts as `timeout` and is ignored; timeout rows: `end_ts` = deadline, `latency_ms` = T × 1000; originals stop at the end of the measurement window, scheduled retries may still go out during the grace period, attempts unresolved at the end are written as `timeout`; separate seeded streams for arrivals and jitter (`numpy.random.SeedSequence(seed).spawn`); `retries_scheduled` counted when the retry is decided, `attempts_retry` when sent, `in_flight` = attempts sent with open outcome; retries added to `testbed/generator.py`, check in `testbed/check_client.py --spawn`; done-when check: healthy run at ρ = 0.6 (60 req/s with design μ = 100), 30 s + 120 s, amplification over all originals within 1.01 ± 0.003 and 0 timeouts.

**Done when:** unit tests pass, and a healthy run at 60% load has amplification ≈ 1.01 (1% errors) and no timeouts.

Status 2026-12-01: timeouts and retries added to `run_generator` in `testbed/generator.py` (one generator; the step 2 and 3 checks use it with `retries=False`), `testbed/check_client.py`, `tests/test_client.py`; 41 tests pass. Step 2 and 3 checks rerun with it in the Linux VM: generator 0.79%, p99 lag 3.68 ms → PASS; backend capacity 95.5, growth 34.5 vs 32.2 → PASS (Fedora rerun open). Check (`uv run python -m testbed.check_client --spawn`, plain processes, Linux VM on the Mac): 8,998 originals, 100 errors, 0 timeouts, amplification 1.0111 (1.01 ± 0.003) → PASS. Observed: per-second send lag p99 up to ~11 ms in the first seconds, median ~5.6 ms after warm-up, in the VM at 60 req/s (per-second p99 of ~60 sends ≈ that second's maximum, so not directly comparable to step 2's overall p99; not a step 4 criterion; check on Fedora with `taskset -c 3`). Fedora (2026-12-01, `taskset -c 3`, plain processes): 41 tests pass; 8,998 originals, 100 errors, 0 timeouts, amplification 1.0111 → PASS; worst per-second p99 send lag 3.0 ms (the VM's higher lag was the VM). Step 2 and 3 checks rerun on Fedora with the merged generator (pinned, Docker): generator worst 0.79%, p99 lag 2.11 ms → PASS; capacity 97.5, growth 34.0 vs 31.2 → PASS.

## Step 5: Minimal analysis (1 day) ✅ 2026-12-01
- [x] `analysis/per_second.py`: goodput per 1 s (unique originals with an `ok` before their attempt deadline, counted in the second of success).
- [x] `analysis/per_run.py`: pre-trigger goodput, recovered rule (5 s mean goodput ≥ 90% of the pre-trigger level, within 120 s), time to recovery, amplification, N trend over last 30 s, forwarded attempts vs. μ → outcome class (`01`).
- [x] One plot per run: goodput, attempts/s, N over time, trigger shaded.

- [x] Decided 2026-12-01: trigger runs only (healthy-state metrics in step 13); recovery windows slide by 1 s from the end of the slowdown, last start at +115 s (windows stay inside the 120 s, grace seconds never count); amplification = all attempts of originals sent from the trigger to the end of the observation window ÷ those originals (retries in the grace period included); stuck criteria over the last 30 s of the observation window: forwarded = mean forwarded/s (original + retry) vs. μ, trend = slope of a linear fit of N, "N stays above μT" = every second N > μT; μ is an input (100 until calibration); classifier takes an optional extended-run result, without one a run meeting the stuck criteria is "non-recovery, not extended"; rule order: recovered → trend < 0: slow recovery → forwarded < μ: unexplained → N > μT throughout: metastability-consistent if the extended run confirms, slow recovery if it recovers, else not extended → anything else: unexplained; per-run fields run_id, config, rho, slowdown_s, seed, pre_trigger_goodput, recovered, ttr_s (empty if censored), amplification, forwarded_last30, n_trend_last30, n_min_last30, outcome, written as `per_run.csv`; goodput per second in memory (no new table); plot: PNG in the run folder, 3 panels (goodput, attempts/s, N), slowdown shaded, dashed lines at 90% of the pre-trigger level and at μT; tests: one synthetic run per class reachable without extended run (4).

**Done when:** classification gives the expected class on 3 hand-made synthetic runs (unit tests).

Status 2026-12-01: `analysis/per_second.py`, `analysis/per_run.py` (summary, classifier, `per_run.csv`, `run.png`), `tests/test_analysis.py` (one synthetic run per class reachable without extended run, plus extended-run results, the leftover case, windows not reaching into the grace period, goodput rules); 52 tests pass. Outcome codes: recovered, slow_recovery, metastability_consistent, not_extended, unexplained. The N trend is judged on the value rounded to 4 decimals as written to `per_run.csv` (a flat N gave a slope of about −1e−14 from floating-point noise). Decided 2026-12-01 after verification: a run is rejected as invalid (error, rerun, not judged) if a per-second table misses any second of the last 30 s, or if the pre-trigger goodput is 0 (it would otherwise count as recovered); boundary tests added (last window start +115 s, exactly 90%, forwarded exactly μ, N exactly μT).

## Step 6: Testbed spike result = first half of the week-2 checkpoint ✅ 2026-12-07
- [x] Baseline at 80% load, D = 20 s, k = 2: stuck (metastability-consistent), 3 reps.
- [x] No-retry control, same scenario: recovers, 3 reps. Compare drain time with the model (≈ 25 s).
- [x] Run "day-1 checks": no hidden queue limits (listen backlog, connection pool, ulimit), stale work really processed, host CPU not saturated, generator lag fine.

- [x] Decided 2026-12-01: minimal `runner/run_one.py` now (scenario YAML in, run folder out; step 12 adds batches, random order, flagging); one shared wall-clock start time for generator, gateway and backend (`start` command gets `at`; trigger sent at start + 30 s); fresh servers per run (Docker `up`/`down`, or new processes with `--spawn`), wait until the servers answer; runs on the Fedora laptop in Docker, pinned, generator via `taskset -c 3`; load 80 req/s with design μ = 100 (measured μ 97.5 → ~82%, reported); seeds 1, 2, 3 per configuration; extended runs for the baseline: same scenario with `observe_s` = 600, run_id suffix `_ext`; drain time (slowdown end → backend N first < μT) reported next to the model, not pass/fail; day-1 checks: limits by hand in the containers + N and gateway in-flight reach several hundred without connection errors, stale work from the backend log, host CPU via `vmstat 1` alongside (host table in step 12), generator lag p99 < 5 ms; `run_one` prints the step 5 verdict and saves `run.png`; metadata: calibration_version "none (design mu = 100)", hostname, git commit; scenario files in `scenarios/spike/`.

**Done when:** both results hold. If not: debug for at most ~3 days, then decide on the fallback (`06`).

Status 2026-12-01: code done: `runner/run_one.py` (fresh servers, shared start via `start` with `at` and generator `start_at`, trigger at start + 30 s, all tables + metadata in `data/<run_id>/`, verdict + day-1 report + `run.png`, `--extended`, `--spawn`), compose takes backend settings from the scenario, `scenarios/spike/` (6 files), `tests/test_run_one.py`; fixed: empty cells in per-second tables (send lag in grace seconds) crashed the plot; 66 tests pass. End-to-end try in the Linux VM (plain processes, throwaway scenario ρ = 0.8, D = 5 s, observe 30 s, seed 99): stuck, goodput 0 after the trigger, ~320 attempts/s, amplification 3.89, N grew to ~7,400, 3,535 completed after deadline; worst per-second send lag p99 25.5 ms (VM). Runs on Fedora open. Review 2026-12-07: tables of that run agree (client sent ≈ gateway received ≈ backend arrivals per second, ±4 in transit; backend N = cumulative arrivals − completed exactly); fixed: TTR 0 printed as "-"; decided: a failed run's folder is renamed to `<run_id>_failed` (then _failed2 …), so the rerun is possible and nothing is lost; `trigger_on` documented as end-of-second snapshot (`02`).

Result 2026-12-07 (Fedora laptop, Docker pinned, commit b4e2712, clean): baseline metastability_consistent in 3/3 (amplification 3.97, forwarded 317–327/s vs μ = 100, N at end of slowdown 4,441–4,524, still stuck after 10 min with N ≈ 131,000–139,000); no-retry control recovered in 3/3 (TTR 28–32 s; drain to N < μT 28–32 s (snapshot rule, corrected 2026-12-08; first recorded as 27–31 s) vs model 25 s with design μ, 30.1 s with measured μ = 97.5 and λ = 80). Day-1: N and gateway in-flight reached ~139,000 and ~380 with no connection errors (no hidden queue limit); stale work processed (13,000 completed after deadline per baseline run); host CPU busy mean 1.7%, max 18%; generator lag p99 over each run 1.8–2.7 ms, at most 1 second per run with per-second p99 > 5 ms. Container limits check (ulimit, somaxconn) not reported yet.

## Step 7: Simulator baseline (2–3 days) ✅ 2026-12-07
- [x] `simulator/engine.py`: `heapq` event loop, simulated clock, seeded RNG streams (arrivals, service, jitter, errors separate).
- [x] Modules: client (same retry logic, written again), gateway (forward, expired drop, deadline timeout), backend (FIFO, c workers, fixed service time ×k during slowdown, stale work).
- [x] Reads the same scenario YAML, writes the same CSV tables and metadata.
- [x] Unit tests: M/D/c-style sanity (N small at 50% load), backlog growth during slowdown ≈ (λ − μ/k)·D.

- [x] Decided 2026-12-07: fixed service time, k·S if service starts in [trigger_at, trigger_at + D) (no service stream: the "service" stream above contradicted "fixed"); zero transit delay between client, gateway and backend (so the gateway's expired drop never fires in the simulator); an attempt is ok only if its response arrives strictly before deadline_ts, `completed_after_deadline` and `expired_work_s` count completions at or after the deadline; error drawn per request when a worker takes it, answered after the normal service time; streams from `numpy.random.SeedSequence(seed).spawn` (arrivals, jitter, errors), not reproducing the testbed's random sequences; λ = ρ × 100 (design μ), μ = 100 to the analysis; step 7 supports `baseline` and `no_retry` (trigger and healthy runs), other configurations rejected until steps 9–10; per-second rows t = 0 … end − 1 (end = window end + grace); step 4 client rules apply unchanged; snapshot columns = state at the end of second t, counters = events in [t, t+1); `intended_rate` and `actual_rate` count originals only; send lag 0 in seconds with scheduled sends, empty otherwise; `retries_denied_budget` 0 and `budget_tokens` empty without budget; backend `completed` includes errors; gateway `in_flight` = forwarded, unanswered, deadline not reached; files `simulator/engine.py`, `client.py`, `gateway.py`, `backend.py`, `run.py`, output `data/sim_<scenario_id>[_ext]/` (all tables except `host_per_second`), analysis from step 5 called unchanged, existing run folder → error; extended run (`observe_s` = 600, suffix `_ext`) for every run not recovered within the observation window, its `recovered` goes into the classifier; metadata: scenario = full scenario dict, machine = hostname, git commit, calibration_version "none (design mu = 100)", started_at = launch time (bookkeeping only, never used in the simulation); tests: healthy ρ = 0.5, mean `in_system` over t = 30–149 in [1.7, 2.5] and no timeouts; `no_retry` ρ = 0.8, D = 20 s, seeds 1–5, mean N at the end of the slowdown within ±10% of 600; client retry tests as in step 4; same seed → identical CSV tables.

**Done when:** the step-6 scenarios give the same outcome classes as the testbed, and the analysis code from step 5 runs unchanged on simulator output. → **Week-2 checkpoint passed.**

Result 2026-12-07 (simulator in the Linux VM on the Mac, design μ = 100; rerun at commit cb8aacb gives byte-identical CSV tables): outcome classes agree with the testbed (Fedora, b4e2712) in 6/6 runs, step 5 analysis unchanged; 53 simulator/analysis/common tests pass. Baseline metastability_consistent 3/3 (testbed 3/3): amplification 3.96–3.97 (3.97), forwarded 317–327/s (317–327), N at end of slowdown 4,396–4,494 (4,441–4,524, testbed ≈ 0.9% higher), still stuck after 10 min with N ≈ 136,000–137,000 (131,000–139,000). No-retry control recovered 3/3 (3/3): TTR 23–28 s (28–32 s, testbed ≈ 4.7 s longer), drain to N < μT 23–28 s (28–32 s, ≈ 4.3 s longer; both with the snapshot rule, corrected 2026-12-08: the testbed first reported 27–31 s and the comparison said ≈ 3.3 s), N at end of slowdown 588–598 (604–612, ≈ 2.6% higher). Seeds are not paired (separate random streams), so only ranges and means are compared. Likely cause of the slower testbed drain: measured μ ≈ 97.5 vs. design μ = 100 in the simulator; the model with μ = 97.5 and λ = 80 (load set with design μ) gives 30.1 s against the testbed's 29.7 s mean (scaling the simulator mean by the drain-rate ratio 20/17.5 gives ≈ 28.9 s); not tested, simulator not tuned; recheck after calibration (step 11). In the simulator TTR equals the drain time; in the testbed TTR is 0–1 s longer than the corrected drain time (30/32/28 vs. 29/32/28 s; the earlier unexplained 1–2 s gap was mostly the drain-time error).

## Step 8: Analytical model script (½–1 day)
- [x] `analysis/model.py`: for each cell compute B, D*, t_s, t_r, A_stuck, stuck/recovers, drain times (no retry, budget) from `04` (A3′ since 2026-12-07: B per configuration, D* numerically).
- [ ] Writes `model_predictions.csv` into `experiment/results/` (tracked in Git; `data/` is ignored). Commit it before main runs (prediction fixed beforehand).

- [x] Decided 2026-12-07: deadline drop and the pair get only "recovers" (no backlog, D*, times; no formula in `04`); μ is an input (design 100 now, the calibrated μ before the main runs; that file is the one committed); 150 cells = 5 configurations × 5 loads × 6 durations (no seeds); stuck rules from `04`: baseline B > μT and λ(1+R) > μ, budget B > μT and λ(1+b) > μ, no-retry never (ρ < 1); outside 1/k < ρ < 1: B = 0, stuck = no, D*, t_s, t_r empty; drain 0 if B ≤ μT, empty if stuck; columns config, rho, slowdown_s, mu, lambda, B, D_star, t_s, t_r, attempts_stuck, stuck, drain_s (attempts_stuck = attempt rate when stuck for that configuration: λ(1 + R) baseline, λ(1 + b) budget, λ no-retry; renamed from A_stuck 2026-12-07); outside 1/k < ρ < 1 also attempts_stuck empty; committed file in `experiment/results/`.

**Done when:** values match the tables in `04` (unit test on ρ = 0.6–0.9).

Status 2026-12-07: `analysis/model.py` (`--mu`, `--out`), `tests/test_model.py` (14 tests: `04` table for ρ = 0.6–0.9, backlog at 80%/20 s, drain 25 s, stuck rules, range, μ as input); 94 tests pass. The test caught a rounding error in the `04` table (budget D* at ρ = 0.6: 7.845 s → 7.8, not 7.9; corrected). Grid with design μ = 100 in `data/model_predictions_mu100.csv` (not committed): baseline stuck from D = 5 s at ρ ≥ 0.7 and from D = 10 s at ρ = 0.6; budget stuck only at ρ = 0.9; budget drains slowly at ρ = 0.8 (22 s at D = 5 s up to 424 s at D = 40 s, i.e. beyond the 120 s window from D = 20 s). Open: rerun with the calibrated μ (step 11) into `experiment/results/model_predictions.csv` and commit it before the main runs.

## Step 9: Retry budget (1–2 days, simulator then testbed) ✅ 2026-12-08

Decided 2026-12-07: steps 9 and 10 run in parallel instead of simulator then testbed, in two separate Claude sessions: the **simulator session** (the one that wrote step 7) adds both mechanisms to `simulator/`, the **testbed session** to `testbed/`. Rules: only the testbed session edits `plan/` (the simulator session reports its decisions via Jovaness); both sessions get the same answers to overlapping open points; `common/` changes only by agreement; each session runs only its own tests until both are done; neither opens the other's folder; separate commits.
- [x] Token bucket in the client: +b per original, −1 per retry, cap C = 10, starts full. Denied retry = request fails.
- [x] Telemetry: retries denied, tokens per second.
- [x] Unit tests: refill, cap, denial, long-run retry ratio ≤ b.
- [x] Positive control: moderate load, short slowdown → amplification ≈ 1 + b, recovers (3 reps each environment).
- [x] Decided 2026-12-07 (both sessions): +b token when an original is sent; the budget is checked when a retry is decided (attempt failed, before the backoff wait) and the token is taken then; a denied retry ends the request (no further attempt, last outcome stays `timeout`/`error`, no new outcome type); `retries_scheduled` counts granted retries only, `retries_denied_budget` denied ones in the second of the decision, `budget_tokens` = level at the end of the second; fractional tokens, a retry needs ≥ 1, never above C = 10; configs `budget` and `budget_deadline_drop` use the budget; positive control: ρ = 0.7, D = 5 s, seeds 1–3 (model: baseline stuck, D* = 3.9 s; budget recovers, backlog 123, 84 attempts/s); pass if recovered within 120 s and retries ÷ originals (trigger to end of observation) ≤ b + C ÷ originals. Testbed only: `run_one` accepts `budget`.
- [x] Decided 2026-12-07 (both sessions, from the simulator session's open points): step 9 accepts only `budget`; `budget_deadline_drop` is turned on in step 10 (otherwise a "pair" run would be budget-only); token arithmetic exact with `fractions.Fraction`, converted from the text form of the value (0.2 → 1/5), so the ≥ 1 check has no floating-point error; `budget_tokens` written with 3 decimals, empty for configurations without a budget; retry ratio for the positive control = retries actually sent by the originals sent from the trigger to the end of the observation window (grace-period retries included) ÷ those originals = amplification − 1, checked against b + C ÷ originals; positive control scenario files written by the simulator session in `scenarios/positive/` (`budget_trigger_rho70_d5_s01..03.yaml`, varying fields only), used by both sides; no extra check script: the ratio and bound are computed in the completion report.

Status testbed 2026-12-07: `RetryBudget` in `testbed/generator.py` (exact fractions; checked and taken when the retry is decided; denied retry ends the request), `retries_denied_budget` and `budget_tokens` in `client_per_second`, `run_one` accepts `budget`; `analysis/per_run.py` now loads `budget_tokens` as numbers; `tests/test_budget.py` (7 tests: start full, cap, exact fifths, take/deny, long-run bound C + bN − 1 ≤ retries ≤ C + bN, denied request keeps its last outcome, no budget unchanged, per-second columns); testbed-side tests pass (90). End-to-end try in the Linux VM (plain processes, throwaway ρ = 0.7, D = 5 s, observe 30 s, seed 97): recovered (TTR 6 s), retry ratio 0.071 ≤ b + C/n = 0.204, tokens 10 → ≈ 0 at the trigger, 678 retries denied. Open: positive control on Fedora (3 runs); simulator side by the simulator session.

## Step 10: Deadline drop (1–2 days, simulator then testbed) ✅ 2026-12-08
- [x] Backend checks when a worker takes a request: drop if `now + S_nominal ≥ deadline_ts`, no response, cost ~0.
- [x] Gateway keeps dropping already-expired only.
- [x] Telemetry: dropped by deadline drop per second, wasted-work time.
- [x] Unit tests: boundary cases (exactly at deadline, 1 ms either side), not applied in baseline.
- [x] Positive control: large stale backlog → queue empties within seconds.
- [ ] Optional: nominal S vs. true current S, ~10 simulator seeds.
- [x] Pair config (budget + dd) is just both flags on; one smoke run.
- [x] Decided 2026-12-07 (both sessions): a drop costs no service time, counts in `dropped_deadline` not in `completed`, N goes down by one; the 1% error draw only for processed requests; boundary test on the rule as a pure function (exactly at, 1 ms before, 1 ms after the deadline) with exactly representable times; positive control ρ = 0.8, D = 20 s, seeds 1–3 (the step 6 scenario); pass = recovered within 120 s and backend N < μT within 5 s after the slowdown ends; pair smoke run `budget_deadline_drop`, ρ = 0.8, D = 20 s, seed 1: pass = runs without error, tokens fall and `dropped_deadline` > 0, recovered; the testbed session writes the shared scenario files in `scenarios/positive/`. Testbed only: backend switch via env `DEADLINE_DROP` (0/1) set by `run_one`; `run_one` accepts `deadline_drop` and `budget_deadline_drop` (budget on for the pair); gateway unchanged.

Status testbed 2026-12-07: `should_drop` + deadline drop in `testbed/backend.py` (env `DEADLINE_DROP`, `NOMINAL_SERVICE_MS`; a drop yields to other tasks so a large backlog does not block the server), `dropped_deadline` in `backend_per_second`, compose and `run_one` pass the switch, `run_one` accepts all trigger configurations (pair: budget + deadline drop); `tests/test_deadline_drop.py` (5 tests: boundary, nominal S, drop without response or cost, not applied without the switch, 5,000 stale requests cleared); scenario files in `scenarios/positive/` (deadline_drop s01–s03, pair s01); 95 testbed-side tests pass. Throwaway tries in the Linux VM (plain processes, observe 30 s, seed 96): deadline drop at ρ = 0.8, D = 20 s recovered at once (TTR 0 s), 4,746 dropped, expired work 70 s, but N stayed ≈ 300 during the slowdown (hopeless requests wait ≈ T before a worker drops them; retries continue, amplification 2.1) and fell below μT only 7 s after the slowdown (snapshot rule, corrected 2026-12-08; first recorded as 6 s; criterion: 5 s; VM, not the positive control; criterion unchanged). Pair: recovered at once, N max 112, tokens down to 0 (1,281 retries denied), 788 dropped, amplification 1.08. Open: positive controls on Fedora.

Testbed positive controls 2026-12-08 (Fedora, Docker pinned, commit da5f46c clean, design μ = 100; snapshot-rule drain): budget s01–s03 recovered (TTR 3 / 8 / 3 s; model drain 1.3 s), retry ratio 0.021 / 0.029 / 0.020 ≤ b + C/n ≈ 0.201 → PASS 3/3; deadline drop s01–s03 recovered at once (TTR 0 s, 4,776–5,113 dropped) but N < μT only 10 / 10 / 6 s after the slowdown → FAIL 0/3 on the 5 s criterion (simulator 2/3 fail as well; criterion decision A/B open); pair s01 recovered at once, tokens to 0, 1,274 retries denied, 802 dropped → PASS. Incidents: the laptop suspended itself at 16:26 (idle desktop) and did not resume cleanly; cause of the later boot errors: the `nouveau` driver (NVIDIA GPU, not used) crashing at every start → sleep masked, `nouveau` blacklisted, hardware clock set to UTC; the interrupted run (deadline drop s01) is kept as `…_s01_failed` and was rerun. The first budget s03 had completed before the suspend but was wrongly marked failed and rerun (misdiagnosis in the testbed session); the first run counts (`…_s03`), the repeat is kept as `…_s03_rerun1` (same result: TTR 3 s, ratio 0.020).

**Deadline drop criterion revised (option B, decided 2026-12-08, Jovaness):** the first criterion (N < μT within 5 s after the slowdown) failed in both environments (testbed 0/3, simulator 1/3) although every run recovered at once: a dropped request gets no response, so retries keep ≈ 1 s of doomed attempts queued until the retry chains end; the 5 s measured the queue, not the mechanism. The failure is reported as it is. New criterion, taken from a number fixed in `04` before any of these runs: recovered within 120 s and N < μT within **25 s** after the slowdown ends (the model's no-retry drain time with design μ = 100), i.e. deadline drop clears the backlog faster than only stopping retries would. Tested on fresh seeds 4–6 (`scenarios/positive/deadline_drop_trigger_rho80_d20_s04..06.yaml`) in both environments, same conditions as seeds 1–3 (design μ = 100, no calibration file); seeds 1–3 are not used to evaluate the new criterion.

**Done when (steps 9–10):** all positive controls pass in both environments.

Result 2026-12-08 (clean commit 50a36c9 for the simulator runs and the testbed seeds 4–6; testbed seeds 1–3 and budget/pair at da5f46c; design μ = 100 in both): budget PASS 3/3 in both (testbed TTR 3/8/3 s, ratio 0.020–0.029; simulator TTR 2/2/3 s, ratio 0.019–0.020; bound ≈ 0.201); pair PASS in both (recovered at once, both mechanisms active); deadline drop, revised criterion (option B) on fresh seeds 4–6: recovered at once and N < μT after 8/11/11 s (testbed) and 6/8/7 s (simulator), all ≤ 25 s → PASS 3/3 in both. The first criterion (5 s) failed on seeds 1–3 (testbed 10/10/6 s, simulator 8/7/5 s) and is reported. Simulator positive controls first run with uncommitted code (commit bef93e9 without +dirty marker) were rerun at 50a36c9 with identical results; the old folders are in `data/superseded/`. The optional nominal vs. true S check (simulator) was not done. → Steps 9–10 done; cross review done (2026-12-08).

**Cross review after step 10 (decided 2026-12-07):** once steps 9 and 10 are done in both environments, each session reviews the other's implementation against `plan/` (not against its own code). Findings are fixed only on the affected side, by that side, without copying code; each finding and fix is recorded in `decisions.md`; affected unit tests and positive controls are rerun. Until then only black-box comparison (results, not code). Thesis: one sentence on it; the main-run agreement is between implementations written independently and reviewed afterwards.

## Step 11: Calibration (1 day)

Decided 2026-12-08 (Jovaness): steps 10 and 11 run in parallel (step 10's deadline drop criterion still open). Shared schema `experiment/common/calibration.py` (written by the simulator session; changes only with Jovaness's OK); file `experiment/results/calibration.json` (tracked in Git), written with `save_calibration()`; fields mu, service_ms_p50, service_ms_p99, logging_overhead_pct, generator_max_deviation_pct, generator_send_lag_p99_ms, somaxconn, nofile, machine, git_commit, created_at; unknown fields rejected. Run metadata `calibration_version` = `calibration_version()`: last commit of the file (+dirty), "untracked", or "none (design mu = 100)" without a file. μ: load ramp 80% → 150% of design capacity in 10% steps, 10 s per step, no retries, no trigger, error_rate 0.01; μ = mean backend completions per second over the seconds in which all 4 workers were busy the whole second. Service-time spread (p50, p99) measured in the testbed; the simulator keeps a fixed service time. Calibration runs on the Fedora machine (Docker, pinned, generator via `taskset -c 3`); the simulator uses that file. One loader for everyone: `capacity(scenario, load_calibration())` from `common/calibration.py` (design value 4 ÷ 40 ms = 100 without a file); `run_one` uses it for the arrival rate, the μ given to the analysis and the report, and `calibration_version()` for the metadata. Nominal S for deadline drop stays 40 ms.
- [x] Decided 2026-12-08 (testbed side): "all 4 workers busy the whole second" detected as: backend queue non-empty at the end of the previous and of that second, only in steps ≥ 110% of design; service-time spread from the backend's real service time per request (worker start → finish), recorded only with env `MEASURE_SERVICE=1` and returned as p50/p99 by a control command; logging overhead: the saturated steps (120–150%) run twice in fresh containers, per-second logging on vs. off, backend total completions read by a control command `totals`, overhead = (off − on) ÷ off; generator check: 400 attempts/s for 60 s against the echo server (as step 2); limits `somaxconn` and `nofile` read in the backend container; order: limits, generator check, ramp (logging on, service times), saturated steps logging on, saturated steps logging off, write file (≈ 5 min). Done when: unit tests (μ extraction, percentiles, overhead, file round trip, `run_one` with and without a file) pass; on Fedora `calibrate.py` writes a valid file with μ within ±5% of design, generator within the step 2 limits (±2%, p99 < 5 ms), somaxconn and nofile above μT; a second calibration right after gives μ within ±2% of the first.

Status testbed 2026-12-08: `runner/calibrate.py` (generator check, ramp with μ and service times and limits, logging on/off, checks; writes `results/calibration.json` only if all pass, else `data/calibration_failed.json`; raw data in `data/calibration/<time>/`); backend: `totals` and `service_times` control commands, service times recorded only with `MEASURE_SERVICE=1` (compose passes it); `run_one` uses `capacity(scenario, load_calibration())` for the rate, the analysis, the model line of the report, and `calibration_version()` in the metadata; `tests/test_calibrate.py` (11 tests); 105 testbed-side tests pass. Parts tried in the Linux VM (plain processes, development values only): μ 95.9 from 50 saturated seconds, service time p50 41.35 ms / p99 45.4 ms (4 ÷ 41.35 ms ≈ 96.7, consistent), logging overhead −0.24% (within noise), generator 0.79% / lag p99 3.79 ms. Self-review 2026-12-08: echo server for the generator check now pinned to CPU 2 (it inherited CPU 3 from `taskset -c 3` and competed with the generator); a repeat run (`--out` other than `results/`) compares μ with `results/calibration.json` and prints PASS/FAIL for ±2%; 106 testbed-side tests pass. Open: calibration on Fedora (twice, repeatability) and committing `results/calibration.json`.
- [ ] `runner/calibrate.py`: no trigger, no retries, load ramp → μ, service-time spread, logging overhead (logging on vs. off), generator check, OS/queue limits → `calibration.json` (with machine + git commit).
- [ ] Scenario generator uses `rate = ρ × μ_measured`; simulator uses the same μ and S, i.e. the effective service time S_eff = c ÷ μ_measured (≈ 41 ms), not the configured 40 ms; nominal S for deadline drop stays 40 ms in both environments (decided 2026-12-08). Limitation: the testbed's overhead is probably a fixed ~1 ms per request, so during the slowdown the testbed takes ≈ 81 ms and the simulator k · S_eff ≈ 82 ms (≈ 1%; threats to validity).

## Step 12: Runner + grid (2–3 days)
- [ ] `scenarios/generate.py`: simulator grid (5 configs × 5 loads × 6 durations × 10 seeds = 1,500), healthy-state (200), testbed scenarios A/B/C (picked later by rule).
- [ ] `runner/run_one.py`: start containers, warm-up, trigger, observe, collect CSVs, write metadata, tear down.
- [ ] `runner/run_batch.py`: random order, strictly sequential (testbed) / parallel (simulator), progress file to resume after a crash, auto-flagging (host CPU, generator lag, idle latency) and requeue of flagged runs.
- [ ] Extended runs: rerun non-recovering runs for 10 min (simulator all, testbed by priority rule in `09`).

**Done when:** a mini batch of 10 mixed testbed runs survives a deliberate kill + resume.

## Step 13: Full analysis pipeline (3–5 days, can start on pilot data)
- [ ] Per run → per cell (share recovered, median TTR with censoring, spread, wasted work, amplification).
- [ ] Healthy-state cost table (H4 thresholds).
- [ ] Hypothesis checks H1, H2, H4, H5 as scripts with pass/fail output.
- [ ] Model vs. simulator: boundary heatmap with D* line, agreement table, predicted vs. observed TTR scatter.
- [ ] Testbed scenario picker (rule from `03`), then freeze A/B/C.
- [ ] Simulator vs. testbed agreement (15 cells, A/C majority class, B share ±30 pp).
- [ ] Decision table → decision guide; guide check on 2–3 new simulator scenarios.
- [ ] Plots exported as PDF into `thesis/gfx/`.

## Step 14: Main runs (2 nights + 1 rerun)
- [ ] Simulator grid + healthy-state + extended (< 1 h).
- [ ] Pick and freeze testbed scenarios A/B/C from the simulator map.
- [ ] Testbed: 75 trigger + 40 healthy-state + ~6 extended runs on the Fedora machine.
- [ ] Archive raw data, keep summaries in Git.

## Step 15: Reproduction package (1 day)
- [ ] README with one-command setup, calibration, runs, analysis.
- [ ] Tag the commit used for the thesis results.

## Mapping to the schedule (`06`)
| Week | Steps |
|---|---|
| 1 | 0, 1, 2, 3 |
| 2 | 4, 5, 6, 7 → checkpoint |
| 3 | 8, 9, 10 in simulator, unit tests, positive controls |
| 4 | 9, 10 in testbed, 11, 12 → phase 2 go/no-go |
| 5 | 13 on pilot data, 14 |
| 6 | 13 finished, guide check |

Testbed baseline comes before simulator baseline (risk first); `06` follows this order.

## Open points for this plan ❓
- None.
