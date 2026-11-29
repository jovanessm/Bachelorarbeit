# Literature

## Verified ✅ (2026-11-09)
1. N. Bronson, A. Aghayev, A. Charapko, T. Zhu, "Metastable failures in distributed systems," HotOS '21, Ann Arbor, 2021, pp. 221–227, doi: 10.1145/3458336.3465286.
2. L. Huang et al., "Metastable failures in the wild," OSDI '22, Carlsbad, 2022, pp. 73–90.
   - Confirmed: ≥ 4 of 15 major AWS outages in the last decade; outages of 1.5 to 73.53 h (4–10 h most common); > 600 incident reports searched.
   - ✅ 21 failures (checked by Jovaness 2026-11-29). Note: the official USENIX abstract says "in-depth study of 22 metastable failures from 11 organizations"; a reviewer may see 22.
   - Example code for replicating metastable failures: github.com/lexiangh/Metastability
3. C. M. Aderaldo, T. M. Costa, D. M. Vasconcelos, N. C. Mendonça, J. Cámara, D. Garlan, "A declarative approach and benchmark tool for controlled evaluation of microservice resiliency patterns," Softw. Pract. Exper., vol. 55, no. 1, pp. 170–192, 2025, doi: 10.1002/spe.3368. (ResilienceBench)

## Verified ✅ (2026-11-29, metadata checked; content claims to be checked by reading)
4. R. Isaacs, P. Alvaro, R. Majumdar, K.-K. Muniswamy-Reddy, M. Salamati, S. Soudjani, "Analyzing metastable failures," HotOS '25, Banff, 2025, pp. 172–178, doi: 10.1145/3713082.3730380.
5. P. Alvaro, R. Isaacs, R. Majumdar, K.-K. Muniswamy-Reddy, M. Salamati, S. Soudjani, "Formal analysis of metastable failures in software systems," arXiv:2510.03551, 2025 (preprint; formal queueing/CTMC analysis, follow-up of 4).
6. A. Farahbakhsh, Q. Lu, L. Alvisi, A. Haeberlen, R. Van Renesse, "Characterizing metastable faults and failures," arXiv:2606.00942, 2026 (preprint, not yet published; causal view: destabilizing cycles between components).
7. C. M. Aderaldo, N. C. Mendonça, "How the retry pattern impacts application performance: A controlled experiment," SBES '23, Campo Grande, 2023, pp. 47–56, doi: 10.1145/3613372.3613409 (100+ retry configurations, Resilience4j/Polly, workloads × failure rates).

8. L. Kleinrock, Queueing Systems, Volume II: Computer Applications. Wiley, 1976, sec. 2.7 "The Fluid Approximation for Queues" (p. 56). Reference for the fluid model.
9. B. Beyer, C. Jones, J. Petoff, N. R. Murphy, Eds., Site Reliability Engineering: How Google Runs Production Systems. O'Reilly, 2016. Ch. 21 "Handling Overload": per-request cap of 3 attempts + per-client retry budget (retries < 10% of requests). Ch. 22 "Addressing Cascading Failures", section "Latency and Deadlines" (Mike Ulrich): check remaining deadline before work, deadline propagation, work on doomed requests is wasted.

Content check of Exposé v3 claims (2026-11-29, against abstracts/papers): [1] framework + survey of ad-hoc techniques ✅ (also: "systematic approach ... remains an open problem"); [2] 4 of 15 AWS outages, extends Bronson's model ✅, 21 in 600+ reports per slides (abstract: in-depth study of 22 from 11 organizations), 1.5–73 h not re-checked; [3] performance impact under workloads and failure scenarios ✅; [5] ch. 21 retries only while retry ratio < 10% ✅, ch. 22 deadlines ✅; [6] toolchain (CTMC, simulation, emulation, stress tests) predicting vulnerable configurations, no mitigation comparison ✅; [7] CTMC/retrial queues, metastable regions, only throttling compared ✅; [8] ✅; [9] ✅.

Numbering in Exposé v3 (by first appearance): [4] Kleinrock, [5] SRE book, [6] Isaacs, [7] Alvaro, [8] Farahbakhsh, [9] Aderaldo & Mendonça.

## Optional (found, metadata checked)
- D. Yanacek, "Using load shedding to avoid overload," Amazon Builders' Library: timeout → wasted work → retries feedback loop.
- M. Harchol-Balter, Performance Modeling and Design of Computer Systems: Queueing Theory in Action. Cambridge Univ. Press, 2013 (Little's law, operational laws; for the background chapter).

## Not found ❌
- Arolla, "It's time to retry: ...", NSDI '27 submission: no public trace (extended search 2026-11-29). Not cited unless the source turns up.

## Candidates (found, not yet checked) ❓
- Habibi et al., arXiv:2309.16181 (2023): over 50% of studied metastable incidents involved retry storms.
- "Cancellation is not enough: What retries leave behind in an overloaded LLM engine," arXiv:2611.08684 (2026): retry budgets, queue policies.
- A. Haeberlen, "Modeling metastability," HotOS '25.

## Still to do
Proper search in IEEE Xplore, ACM DL, Google Scholar: retry budgets, load shedding, deadline propagation, circuit breaker evaluation.
