# Analytical model ✅ (own chapter, ~3–4 pages)

## Scope ✅ (2026-11-27)
One backend behind the gateway; it gets the slowdown. An open circuit breaker rejects requests (no failover). All rates are per backend. Core mechanisms: retry budget, deadline drop; circuit breaker and load shedding are phase 2.

## Assumptions ✅ (all predictions are approximations under these)
| # | Assumption | Used by |
|---|---|---|
| A1 | Fluid model: average rates, no randomness (Poisson arrivals and jitter averaged out) | all |
| A2 | FIFO queue, fixed service time S (kS during the slowdown), c identical workers | N*, t_resp, drop rule |
| A3′ | Retry rounds during the slowdown (replaces A3, 2026-12-07): every request arriving after t_s times out on every attempt; retry round j (j = 1 … R) arrives from τ_j = t_s + Σᵢ₌₁ʲ (T + ½·backoffᵢ) at λ per second (budget: all retries together capped at b·λ) | B, D*, drain times |
| A4 | Backoff ignored (shifts timing, not the steady-state attempt rate) | A_stuck, stuck condition |
| A5 | Retry budget at steady state (initial tokens and bucket capacity ignored) | budget bound, t_budget |
| A6 | Healthy-state errors (1%) ignored | all |

The comparison with the simulator measures how much these assumptions matter.

**A3 replaced by A3′ (2026-12-07, post hoc).** The original A3 (no retries during the slowdown, backlog from fresh arrivals only) underestimated the backlog about 7× in the step 6 spike (80% load, D = 20 s: B = 600 vs. ≈ 4,450 in testbed and simulator), because retries start during the slowdown at t_r < D*. A3′ was derived after seeing that cell and is fixed before the simulator grid runs: the 80% / 20 s cell is not evidence for it, the other grid cells are. With A3′ the model's B is no longer a lower bound in general; its error is measured by the comparison. Thesis: mention the A3 result in one sentence ("ignoring retries during the slowdown underestimates the backlog about 7×") to motivate A3′.

## Variables and formulas ✅

| Symbol | Meaning | Unit |
|---|---|---|
| c | Workers (4) | – |
| S | Service time of one request (nominal 40 ms) | s |
| μ | Capacity, μ = c/S (4 / 40 ms = 100) | req/s |
| ρ | Load as a fraction of μ | – |
| λ | Fresh (original) arrival rate | req/s |
| T | Client timeout per attempt | s |
| R | Max retries per request | – |
| k | Slowdown factor (service time becomes kS, capacity μ/k) | – |
| D | Slowdown duration | s |
| N | Requests in system at the backend (waiting + in service) | req |
| B | N at the end of the slowdown (backlog) | req |
| b | Retry budget ratio | – |
| C | Retry budget bucket capacity | tokens |
| L | Load shedding limit (backend admission on N; phase 2) | req |

Fresh arrival rate:
$$\lambda = \rho\,\mu$$

Response time of an arriving request (no waiting while N < c; otherwise c/μ = S):
$$t_{\text{resp}} \approx \max\left(S,\ \frac{N - c}{\mu} + S\right) = \max\left(S,\ \frac{N}{\mu}\right)$$

Threshold (requests in system), always with the capacity of the current phase:
$$N^{*} = \mu T \;(\text{normal: } 100), \qquad N^{*}_{\text{slow}} = \frac{\mu}{k}\,T \;(\text{slowdown: } 50)$$
Counting only waiting requests (Q = N − c) gives μT − c = 96 and μT/k − c = 46. The model uses N.

Backlog at the end of the slowdown (A3′), per configuration; starting from an almost empty system (≈ ρc in service, ignored); valid for ρ > 1/k, otherwise B ≈ 0:
$$B_{\text{no-retry}} = \left(\lambda - \frac{\mu}{k}\right) D$$
$$B_{\text{baseline}} = \left(\lambda - \frac{\mu}{k}\right) D + \lambda \sum_{j=1}^{R} \max(0,\ D - \tau_j), \qquad \tau_j = t_s + \sum_{i=1}^{j}\left(T + \tfrac{1}{2}\,\text{backoff}_i\right)$$
$$B_{\text{budget}} = \left(\lambda - \frac{\mu}{k}\right) D + b\,\lambda\,\max(0,\ D - \tau_1)$$
Retry round j adds another λ per second from τ_j on (mean backoff = half the backoff limit, full jitter). With the retry budget, all retries together are capped at b·λ (A5: initial tokens ignored). Deadline drop and the pair: no backlog formula (only "recovers", see step 8). Without retries the first formula is exact (A3′ does not apply).

Critical slowdown duration: the shortest D with B(D) ≥ μT, per configuration. B grows piecewise linearly (faster after each τ_j), so D* is computed numerically by the model script. Without retries it reduces to the closed form
$$D^{*}_{\text{no-retry}} = \frac{\mu T}{\lambda - \mu/k} = \frac{T}{\rho - 1/k}$$
(the former D* under A3, now only for the no-retry control). Applies only for 1/k < ρ < 1. For ρ ≤ 1/k no backlog builds during the slowdown (D* = ∞: the trigger alone never overloads); for ρ ≥ 1 the backend is overloaded without any trigger. The same region applies to t_s and t_r.

From when retries during the slowdown add load (first timeouts at t_s, their retries arrive about T later):
$$t_r \approx t_s + T, \qquad t_s = \frac{\mu T/k}{\lambda - \mu/k} = \frac{T}{k\rho - 1}$$

Attempt rate when stuck (client attempts):
$$A_{\text{stuck}} = \lambda\,(1 + R)$$
Offered work to the backend = attempts **forwarded** by the gateway. Without breaker or shedding this equals A_stuck; with them it is lower.

Vulnerable zone:
$$\lambda < \mu < \lambda\,(1 + R)$$

Stuck condition (with the forwarded attempt rate):
$$B > \mu T \quad \text{and} \quad \lambda\,(1+R) > \mu$$

Drain time without retries:
$$t_{\text{no-retry}} = \frac{B - \mu T}{\mu - \lambda}$$

Retry budget (one token bucket in the generator; ≈ under A1, A5):
$$\lambda\,(1+b) < \mu \iff b < \frac{1}{\rho} - 1$$
Given B > μT (stuck at the end of the slowdown), every attempt times out, so retries use the whole budget and the attempt rate is λ(1 + b). In the fluid model the backlog then drains **if and only if** λ(1 + b) < μ. In the real system this is a prediction, not a guarantee, especially near the boundary (90% load: λ(1 + b) = 108 vs. μ = 100 req/s), where randomness, transients and timing can change the outcome. Initial tokens and bucket capacity only change the transient: a full bucket at the trigger allows a burst of up to C extra retries. Keep C small (C = 10 tokens ✅) so the burst stays below ~10% of μT.

Drain time with retry budget:
$$t_{\text{budget}} = \frac{B - \mu T}{\mu - \lambda\,(1 + b)}$$

Load shedding recovers if (phase 2; admission at the backend on N, so L bounds the actual outstanding work):
$$L \lesssim \mu T$$

Drain time while the circuit breaker is open (phase 2) (no requests reach the backend; they are rejected, no failover):
$$t_{\text{breaker}} = \frac{B - \mu T}{\mu}$$

Deadline drop rule ("can't finish in time"), checked by the backend when a worker takes the request:
$$\text{drop if} \quad t_{\text{now}} + S \ge \text{attempt deadline}, \qquad S = 40\text{ ms (nominal)}$$
Uses the service time of one request, not 1/μ (10 ms is only the time between completions across 4 workers). During the slowdown the true service time is 80 ms, so requests with 40–80 ms left are still processed and miss their deadline: a small extra amount of wasted work, stated as a limitation. Optional sanity check in the week-3 positive controls: nominal S vs. true current S, ~10 seeds each. The gateway only drops already-expired requests (it does not know the backend's queue).

## Retry loop
1. N > μT → every arriving request waits longer than T → all time out.
2. All timed-out requests are retried → attempts ≈ λ(1 + R).
3. The backend still processes stale work → served ≤ μ.
4. If the forwarded attempt rate λ(1 + R) > μ, N does not shrink → step 1 holds again.

Vulnerable zone: λ < μ < λ(1 + R). Induction on P(t): N(t) > μT shows the state sustains itself (for the model: average rates, FIFO, no external change). Bounded queues: invariant becomes "queue stays at limit, limit > μT".

## Which step each mechanism breaks
| Mechanism | Breaks |
|---|---|
| Retry budget | Step 2 (caps attempts at λ(1 + b)) |
| Deadline drop | Step 3 (stale work costs ~nothing) |
| Load shedding (phase 2) | Step 1: keeps in-flight requests ≤ L. Recovers only if L ≲ μT (accepted requests then finish in time); with L > μT the queue sits full at L and stays stuck ✅ |
| Circuit breaker (phase 2) | Step 1: while open, the gateway rejects all requests (no failover), so the stale backlog drains and rejected requests use up their retries quickly. Recovers, but all requests fail while open; long open time delays recovery ✅ (corrected 2026-11-23; earlier claim "loop intact" was wrong, see `10-prototype-findings.md`) |

## Simple quantitative predictions
- Threshold: N* = μT = 100 (prototype: 100; waiting-only 96).
- Critical slowdown duration D* (shortest slowdown whose backlog reaches μT; μ cancels, hardware-independent) under A3′, with k = 2 ✅, T = 1 s, backoff 100/200/400 ms:

  | ρ | t_s | t_r | τ₁, τ₂, τ₃ | D* no-retry (= former A3 value) | D* baseline | D* budget |
  |---|---|---|---|---|---|---|
  | 0.6 | 5 s | 6 s | 6.05, 7.15, 8.35 s | 10 s | 6.6 s | 7.9 s |
  | 0.7 | 2.5 s | 3.5 s | 3.55, 4.65, 5.85 s | 5 s | 3.9 s | 4.4 s |
  | 0.8 | 1.67 s | 2.67 s | 2.72, 3.82, 5.02 s | 3.3 s | 2.9 s | 3.1 s |
  | 0.9 | 1.25 s | 2.25 s | 2.3, 3.4, 4.6 s | 2.5 s | 2.4 s | 2.4 s |

  ρ ≤ 1/k = 0.5 → never (outside the applicable region 1/k < ρ < 1).
- Backlog at 80% load, D = 20 s: no-retry 600, budget ≈ 877, baseline ≈ 4,476 (step 6 measured ≈ 4,450 for the baseline; not evidence, see A3′).
- Drain time without retries: backlog B_no-retry = (λ − μ/k)·D; time until N < μT is (B − μT) / (μ − λ).
  Prototype check: B = 600, (600 − 100)/20 = **25 s** predicted vs. **24–33 s** simulated.
- Retry budget rule ✅: given B > μT, recovery in the fluid model iff b < 1/ρ − 1 (80% load → b < 25%; 90% → b < ~11%). Chosen b = 20% ✅ → drainage expected below ρ ≈ 0.83; at 90% the model predicts non-recovery, but close to the boundary, so it is tested, not assumed (gives H5 its test cell); b = 10% would satisfy the condition in the whole grid. Drain time (B_budget − μT) / (μ − λ(1 + b)).
- Outputs of the model: stuck/recovers (binary) plus quantities: threshold, D*, backlog, attempt rate when stuck, drain/recovery time, parameter limits.
- Prototype comparison ✅: direction right everywhere checked; model is consistently slightly optimistic (tips a bit earlier, recovers a bit slower than predicted), likely because retries during the slowdown (from t_r on, before D* at every load) and randomness are ignored. Step 6 (2026-12-07) confirmed the cause: retries during the slowdown multiply the backlog (A3 → A3′). Backoff is ignored on purpose (changes timing, not the steady-state attempt rate).
- Predictions are approximations under A1–A6, computed for every grid cell by a script and fixed before the main runs. Shown as: boundary heatmap with D* line, agreement table (model vs. observed outcome), predicted vs. observed time-to-recovery scatter.
- No full stochastic queueing theory (out of scope).