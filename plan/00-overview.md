# Overview

## Topic ✅
Retry-driven metastable failures: a short trigger (a slow backend) pushes a service chain into overload, and client retries plus stale queued work keep it overloaded after the trigger has ended.

## Framing ✅
Practitioners know several countermeasures, but nobody says **which one to use when, or whether combining them pays off**. The thesis answers this with an **experimentally derived decision guide**. The evaluation is the method, the guide is the result.

## Title ✅
**Choosing the Right Mitigation: Experimentally Derived Guidance for Client-Side and Server-Side Strategies Against Retry-Driven Metastable Failures**

## Constraints ✅
- English, IEEE citations, H-Da LaTeX template (`thesis/`).
- 8 weeks of planned work + 2 weeks buffer.
- Own implementation, measurable results, not a pure literature review, durable topic (no dependency on languages, frameworks or AI models).
- Hardware: MacBook (development), dedicated Linux machine for main testbed runs (old laptop, to be checked).

## Status (2026-12-01)
- Exposé v3 sent 29.11.2026 (`expose/v3`). Known differences to the plan: its risk paragraph still says "week 2 / week 4" (plan now uses phases, `06`); its recovery rule predates the 30.11 change (5 s mean, `01`).
- Implementation (`11`): steps 0–4 done (steps 2–3 PASS on Mac and Fedora, plain and in Docker, pinned; step 4 PASS in the Linux VM and on Fedora; step 5 analysis; step 6 PASS on Fedora: baseline stuck 3/3, no-retry recovered 3/3). Step 7 simulator built (separate Claude session, without access to the testbed code), same classes 6/6. Next: week-2 checkpoint, then step 8.
- Machines: Mac (development, pilots), Apple Silicon, 10 cores. Fedora laptop (main runs): Intel i5-8265U, 4 physical cores / 8 threads, 7.6 GB RAM, kernel 7.3.6, Fedora 45, Docker 29.10.1, Compose v5.8.1, performance governor via `cpupower` (not persistent across reboots); reached from the Mac via Tailscale SSH (`tailscale-setup.md`).
- Simulator feasibility prototype exists (not thesis code): baseline gets stuck, no-retry control recovers.
