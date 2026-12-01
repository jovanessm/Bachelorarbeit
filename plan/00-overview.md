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
- Implementation (`11`): steps 0–2 done (step 2 check PASS on macOS, Fedora open). Step 3 code done, check PASS on macOS as plain processes; Docker runs, Fedora checks and CPU pinning open. Next: step 4.
- Machines: Mac (development, pilots), Apple Silicon, 10 cores. Fedora laptop (main runs): Intel i5-8265U, 4 physical cores / 8 threads, 7.6 GB RAM, kernel 7.3.6, Fedora 45; uv and tests work. Docker and performance mode not yet set up (`09`).
- Simulator feasibility prototype exists (not thesis code): baseline gets stuck, no-retry control recovers.
