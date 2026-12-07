# System design

## Architecture ✅
```
load generator (client) ──► gateway ──► backend  (gets the slowdown trigger)
```
- **One backend ✅ (2026-11-27)**, one container configured by env vars. Simplified from two backends (A healthy, B slowed): with key routing and no failover, A never interacted with B, so it added complexity and testbed load without new results. Multi-backend effects (breaker cost for partial traffic, shared-budget dilution) → discussion / future work. Not yet verified on the testbed: the week-2 checkpoint is the first real check (prototype evidence is simulation only). **No failover**: an open breaker rejects requests.
- Simulator models the same parts as modules. Both read the **same scenario files** and write the **same CSV format**.

## Components (11)
| # | Component | Role |
|---|---|---|
| 1 | Load generator | Open-loop Poisson arrivals, timeouts, retries, **retry budget**, per-attempt log |
| 2 | Gateway | Forwarding, deadline check (expired only); phase 2: **circuit breaker** |
| 3 | Backend | FIFO queue (`asyncio.Queue`), N workers, **deadline drop**, trigger endpoint; phase 2: **load shedding** (admission on N) |
| 4 | Simulator | Own `heapq` event loop + client/gateway/backend modules ✅ |
| 5 | Scenario schema + generator | YAML + pydantic, generates grid |
| 6 | Runner | Runs scenarios in random order, triggers, collects, flags bad runs, progress file |
| 7 | calibrate.py | Measures capacity etc., writes `calibration.json` |
| 8 | Analysis | Summary → outcome classes → aggregation → plots → decision guide |
| 9 | Tests | pytest per mechanism + small end-to-end |
| 10 | Setup script | ulimit, backlog, CPU pinning, Docker |
| 11 | Shared protocol | Request id, attempt number, attempt deadline (attempt send time + T; no end-to-end deadline) |

Share protocol and data formats between simulator and testbed, but implement mechanisms separately in each (keeps them independent for verification) ✅.

## Key design choices
- **Service time ✅:** `asyncio.sleep` inside a fixed number of workers (capacity = workers ÷ service time, e.g. 4 ÷ 40 ms = 100 req/s). CPU-work robustness check only if time (see `03`). (Unlike ResilienceBench, where injected delays use no server capacity.)
- **Load ✅:** Poisson arrivals, open-loop (generator never waits for responses). Log intended vs. actual send rate.
- **Retries ✅:** only the client retries. R = 3 (4 attempts total); retry on timeouts and on error/rejection responses; exponential backoff 100 / 200 / 400 ms with full jitter (random wait in [0, backoff]); T = 1 s per attempt, fresh deadline per retry (no end-to-end deadline; total request latency is reported as a secondary metric). Backoff is part of the realistic client baseline, not a fifth mitigation: it delays retries but does not reduce them, so the stuck state is still possible. Use this client from the spike and week-2 checkpoint on. Runner waits a ~5 s grace period at the end of each run.
- **Timeouts ✅ (2026-11-27):** only the client decides a timeout (attempt send time + T). The gateway stops waiting at the attempt deadline, forgets the request and sends no timeout response; the backend keeps processing it (stale work). Late backend responses are discarded at the gateway and counted.
- **Connections ✅ (2026-11-28):** a few persistent TCP connections per hop (generator → gateway, gateway → backend, e.g. 4), multiplexed: many requests in flight per connection, responses matched by request_id, out of order allowed. Avoids per-attempt connect cost and TIME_WAIT, and avoids a connection pool limit that would make the generator wait (closed loop, hidden queue; ~320 attempts in flight when stuck).
- **Retry budget ✅:** one token bucket in the generator: each original request adds b = 0.2 tokens, each retry costs 1 token, capacity C = 10, starts full (2026-11-27).
- **Stale work:** the baseline backend keeps processing requests whose client already gave up.
- **Trigger ✅:** slowdown factor k = 2: the backend's service time doubles (40 → 80 ms), so its capacity halves (100 → 50 req/s) for the slowdown duration.
- **Deadline drop ✅:** "drop if it can't finish in time": the backend drops a request when a worker takes it if `now + S ≥ attempt deadline`, with nominal S = 40 ms. A dropped request gets **no response** (2026-11-30): the client sees a timeout, the drop is counted in the backend's per-second log; no new protocol status or client outcome (service time of one request, not 1/μ; underestimates the 80 ms during the slowdown, stated as a limitation). The gateway only drops already-expired requests. Not only "drop if already expired". The expired-only variant stayed stuck in the prototype with the realistic client (see `10-prototype-findings.md`); optionally report it as a comparison.
- **Queues:** explicit app-level queues; all hidden limits (listen backlog, connections) must be above μT.
- **Bounded queue note:** a limit above μT stays stuck; a limit below μT acts as load shedding.

## Mechanisms ✅
| Mechanism | Side | Where | Scope |
|---|---|---|---|
| Retry budget | Client | Load generator; b = 20%, C = 10 | **Core** |
| Deadline drop | Server | Backend (can't finish in time); gateway drops expired only | **Core** |
| Circuit breaker | Client (caller of backend) | Gateway; rejects when open, no failover | Phase 2 |
| Load shedding | Server | **Backend admission**: reject on arrival if N ≥ L. Counts the actual outstanding work; a gateway counter would miss requests the gateway already gave up on but the backend still holds (main implementation risk, Prof. feedback 2026-11-27) | Phase 2 |

Phase 2 runs only after a go at the end of week 4 (see `06-schedule.md`).

## Logging
General ✅: per-attempt rows only at the client, kept in memory and written after the run; servers only counters + queue length sampled once per second; no per-request print/logging/file writes; overhead measured once (target < 1 to 2%). Simulator writes the same files and fields.

Fields ✅:
- **Client, per attempt:** run_id, request_id, attempt (0 = first), send_ts, deadline_ts, end_ts, outcome (`ok` / `timeout` / `rejected_shed` / `rejected_breaker` / `error`), latency_ms.
- **Client, per second:** intended vs. actual send rate, attempts (original / retry), retries scheduled, retries denied by budget, budget tokens, requests in flight.
- **Gateway, per second:** received, forwarded, breaker rejections, dropped as expired (each split original / retry by attempt number), breaker state (+ each state change with timestamp), in flight.
- **Backend, per second:** queue length, arrivals, completed, completed after deadline, dropped by deadline drop, shed (phase 2), busy workers, time spent on expired work, trigger on/off.
- **Run metadata:** scenario, configuration, seed, machine, calibration version, Git commit. **Host, per second:** CPU, memory, open file descriptors.

Data formats ✅ (2026-11-30, implemented in `experiment/common/`):
- **Time in logs:** seconds since run start (simulator starts at 0; testbed converts its wall-clock timestamps when writing). Per-second tables use `t` = whole second since run start.
- **Scenario file (YAML):** `scenario_id`, `kind` (trigger / healthy), `config` (baseline / budget / deadline_drop / budget_deadline_drop / no_retry), `seed`, `rho` (load; the rate is computed from μ in `calibration.json`, μ = 100 until calibrated), `slowdown_s` (trigger runs only), timeline fields `warmup_s`, `trigger_at_s`, `reference_window_s`, `observe_s`, `measure_s`, `grace_s`, and the frozen parameters as defaults (`timeout_s`, `max_retries`, `backoff_ms`, `jitter`, `budget_ratio`, `budget_capacity`, `nominal_service_ms`, `workers`, `service_ms`, `slowdown_factor`, `error_rate` = 0.01). Unknown fields are rejected.
- **IDs:** `scenario_id = <config>_<kind>_rho<load %>_d<duration s>_s<seed>` (no `_d…` for healthy runs), e.g. `budget_trigger_rho80_d20_s03`. The runner adds the environment: `run_id = <env>_<scenario_id>` with env `sim` / `tb`; a repeated flagged run gets the suffix `_rerun<n>`.
- **Protocol:** JSON lines over TCP. Request `{"id", "attempt", "send_ts", "deadline_ts"}`, response `{"id", "attempt", "status"}` with status `ok` / `error`; ids count up per run, attempt 0 = first. Phase 2 statuses only if phase 2 happens. Deadline-dropped requests get no response.
- **Files per run** in `data/<run_id>/`, CSV: `client_attempts.csv`, `client_per_second.csv`, `gateway_per_second.csv`, `backend_per_second.csv`, `host_per_second.csv` (testbed only), plus `metadata.json`. Column names as in `experiment/common/logs.py`. Added beyond the field list above: gateway `late_responses_discarded`, backend `in_system` (N), client `send_lag_p99_ms` and `send_lag_max_ms` (generator lag = actual minus scheduled send time, per second of scheduled time; used for run flagging). `intended_rate` = sends the Poisson schedule planned for that second, `actual_rate` = sends actually made in it. Backend `trigger_on` = slowdown active at the end of that second (snapshot), so the last slowdown second can read 0; the analysis takes the slowdown timing from the scenario, not from this column. Phase 2 columns only if phase 2 happens.

Metric sources: goodput and amplification and healthy-state cost from client rows; request latency from client rows (first send_ts per request_id); offered work from gateway forwarded counts (this, not client attempts, is the work offered to the backend); attempts/s from client per-second log; queue and trend from the backend (gateway in-flight separately); wasted work from the backend; mechanism telemetry from client (budget), gateway (breaker), backend (deadline drop, shedding); run flagging from generator lag and host metrics.

## Calibration ✅
Separate script on the same testbed, no trigger, no retries, load ramp. Measures capacity μ, service-time spread, logging overhead, generator check, queue/OS limits → `calibration.json`, used by scenario generator (`rate = ρ × μ`) and simulator. Rerun per machine and after changes affecting capacity.
