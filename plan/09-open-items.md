# Open items

## Decisions ❓
- Official registration date (calendar itself is fixed in `06`).
- Leseprobe: required content and length (planned: analytical model + methodology).
- Phase 2 only (fix at the go decision, end of week 4): breaker threshold and open time; shedding limit L (+ sweep for H3).

## Decided ✅ (details in `decisions.md` and the linked files)
- Thresholds in H2, H5 and the agreement criterion confirmed; H2 cells = measured baseline N at the end of the slowdown (median over seeds) ≥ 3 × μT; CI: H4 Welch's t-interval, H2 Kaplan–Meier median + percentile bootstrap (10,000 resamples, fixed seed) (2026-12-12, `01`).
- Testbed healthy-state loads 60% and 90% (2026-12-12, `03`).
- CPU pinning on Fedora (2026-12-01): backend CPU 1, gateway CPU 2, generator CPU 3 (`cpuset` in compose; `taskset -c 3` while the generator runs on the host); core 0 (CPUs 0, 4) left to OS, Docker, SSH. Siblings: 0/4, 1/5, 2/6, 3/7 (`lscpu -e`). OS not confined to core 0; the host CPU log shows interference. Replaces the placeholder `cpus: 1.0`.
- Backend: 4 workers × 40 ms service time (design μ = 100); measured μ from calibration used everywhere (`01`, `06`). 40 ms = configured testbed service time; the simulator uses the effective S_eff = c ÷ μ_measured, nominal S for deadline drop stays 40 ms (2026-12-08).
- Testbed transport: plain asyncio TCP, JSON lines, a few persistent multiplexed connections per hop (`02`).
- Testbed machine: old laptop with Fedora (`03`).
- Timeouts are decided by the client only; the gateway stops waiting at the attempt deadline and sends no timeout response (`02`).
- Core: retry budget + deadline drop; circuit breaker and load shedding = phase 2 (`03`, `06`).
- Retry budget: b = 20%, C = 10 tokens, starts full (`02`).
- Healthy-state runs per configuration, no trigger, 1% random errors, so the cost of the retry budget (and in phase 2 of the breaker) becomes visible (`03`).
- Simulator grid: 5 loads (50–90%) × 6 slowdown durations (1–40 s), k = 2, 10 seeds (`03`).
- Extended testbed runs: at most one repetition per cell (configuration × scenario), the first non-recovering one or one picked at random (made precise 2026-12-12: the lowest seed among runs classed `not_extended`); priority if time is short: baseline → cells near the recovery boundary → cells where the simulator disagrees. Others labelled "non-recovery, not extended". Core estimate ~6 runs, ~1 h (`03`).
- Timeouts: one client timeout T; fresh deadline per retry (attempt send time + T); the gateway's wait limit is the remaining attempt deadline (in phase 2 the breaker counts slow calls as failures).
- 1% random errors in all runs, trigger and healthy-state (`01`).
- H2 test: 95% CI of the difference in median time to recovery (budget − deadline drop), supports / refutes / inconclusive like H4; replaces "≥ 2 ×" (`01`).
- Phase 2 hypotheses: H4 adds breaker false trips; H5 adds "pairs with the breaker recover no better than their server-side mechanism alone".

## To-dos
- [x] Exposé v2 due **24.11.2026**: update to new framing, answer Prof. Hahn's 3 questions (mechanism verification, data reduction, ResilienceBench), corrected references.
- [x] Exposé v3 due **29.11.2026**: one sentence on the simplification to one backend (reason: no interaction without failover; multi-backend effects → discussion / future work). Sent 29.11.
- [ ] Read `thesis/org/empfehlungen_zu_abschlussarbeiten.pdf` and `anleitung_expose.pdf` (page count, required structure).
- [x] Confirm with Alte Leipziger that a company-independent topic is fine.
- [ ] 1–2 day spike on the Mac before registering (also the first check of the single-backend design outside the prototype).
- [x] Check old laptop (CPU, cores, RAM, disk, timer test). Fedora installed ✅. Known: i5-8265U, 4 cores / 8 threads, 7.6 GB RAM, kernel 7.3.6, Fedora 45, uv + tests work. Open: disk, timer test.
- [x] Fedora setup (done 2026-12-01: Docker 29.10.1 + Compose v5.8.1, `cpupower` performance governor): install Docker (Fedora 45 not yet in Docker's list: docker-ce repo, else `moby-engine` + `docker-compose`); performance mode via `tuned` + `tuned-ppd` or `cpupower frequency-set -g performance` (`powerprofilesctl` missing).
- [x] Fedora measurement machine hardened (2026-12-08): sleep masked (`systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target`; the laptop had suspended itself during runs), `nouveau` blacklisted (NVIDIA driver crashed at every start; the GPU is not used), hardware clock in UTC (`timedatectl set-local-rtc 0`). CPU temperature check dropped (2026-12-12, Jovaness): testbed runs load the host CPU only 1–3%; a crash during a batch costs at most one run (resume), a struggling machine shows up in the flags. The laptop crashed hard (power off, no log, last line a load warning) on 2026-12-12 at 20:04 while running the simulator on all 8 threads for a cross-check; likely heat under full load, not confirmed; the simulator therefore runs on the Mac only.
- [ ] Verify remaining references (`08-literature.md`).
- [ ] Optional: check ResilienceBench-Operator.

## Prof. Hahn's feedback (2026-11-22) and planned answers
| Point | Answer | Where |
|---|---|---|
| Correct implementation vs. mechanism really ineffective? | Mechanism verification (tests, telemetry, prediction, positive control, two implementations) | `01-research-design.md` |
| Reduce the mass of data | Aggregation levels up to a decision table | `03-experiments.md` |
| Source 3 already has a testbed | Checked: different question; reuse declarative idea | `05-tooling-and-repo.md` |
| Turn the argument around | Decision guide framing, new title and RQs | `00-overview.md` |
