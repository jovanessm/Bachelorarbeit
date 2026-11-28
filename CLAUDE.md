# CLAUDE.md

Bachelor thesis repo: retry-driven metastable failures, simulator + asyncio testbed + decision guide.

## At the start of a session
1. Read `plan/README.md` and every file in `plan/`. They are the single source of truth.
2. During the session, reread a plan file when it has changed or before working on the part it covers.
3. For implementation, follow `plan/11-implementation-plan.md` step by step. Work on one step at a time.

## Do not assume
- Scope: anything scientifically relevant or visible outside a function needs a decision from Jovaness: parameter values, behaviour, interfaces, field names, message and file formats, metrics, error handling that affects results.
- Routine internal choices (local names, how a function is split into helpers) are your call.
- Only use what is written in `plan/`. If something in scope is not specified there, it is **not decided**. Items marked 🟡 (proposed) or ❓ (open) are not decided either.
- Do not fill gaps with "sensible defaults" silently, even small ones.
- If the plan contradicts itself, point out the contradiction instead of picking a side.

## Ask clarifying questions
- Before implementing a step, list every open point in scope for that step and ask about it first.
- For each question give the options and your recommendation with a short reason, so it can be answered quickly.
- Wait for the answers before writing code that depends on them.

## Keep it simple
- Build only what the current step needs. No features, options, config flags or abstractions for "later" or "just in case".
- Prefer plain, readable code over clever code. Every line must be explainable in the thesis and the Kolloquium.
- If a simpler solution would meet the step's "done when" check, use it, or ask before going beyond it.

## Change only what the task needs
- Touch only the files and lines the task requires. No unrelated refactoring, renaming, reformatting or "cleanup" of existing code.
- Clean up only what your own change made obsolete (unused imports, dead code you created).
- If you notice a problem outside the task, mention it instead of fixing it.

## Work towards a checkable goal
- Before coding, state how the result will be checked: usually the step's "done when" line in `plan/11-implementation-plan.md`, ideally as a test.
- Keep going until that check passes. Never weaken a test, loosen a tolerance or change an expected value just to make it pass.

## Scientific integrity
- Never weaken tests, change expected results, exclude observations or adjust parameters merely to obtain the expected outcome.
- Exclusions happen only by the rules fixed in `plan/` (e.g. flagged runs, unexplained non-recovery), and are always reported.
- A result that contradicts a hypothesis is a valid scientific result, not automatically a bug. Investigate it (check the implementation and mechanism telemetry), then report it as it is.

## Handling blockers
- If a step cannot be completed without violating the plan or these rules, stop and explain the blocker. Do not invent a workaround without approval.

## Decisions and the plan
- `plan/` changes only by Jovaness's decision. Propose changes; edit only after an explicit yes.
- Approving a decision also authorizes documenting exactly that decision: update the relevant `plan/` file and add a dated line to `plan/decisions.md`. Nothing beyond it.
- Never change frozen parameters on your own (b, C, nominal S, T, R, backoff, k, workers, service time).
- Tick finished items in `plan/11-implementation-plan.md`.

## Code rules (from the plan)
- Shared contract (protocol, scenario schema, log formats) lives only in `experiment/common/`.
- Client, gateway, backend and mechanisms are implemented **separately** in `simulator/` and `testbed/`. Never import one from the other (independence is part of mechanism verification).
- Implement each side from the spec in `plan/`, not by copying or adapting the other side's code. Shared bugs would make their agreement meaningless.
- No new dependencies beyond the toolstack in `plan/05-tooling-and-repo.md` without asking first.
- Reproducibility: all randomness from explicitly seeded generators (no unseeded `random`/`numpy.random`), the same seed gives the same simulator output, and no wall-clock time in the simulator.
- Python 3.12, uv. Run tests with `cd experiment && uv run pytest`.

## Completion report (after each step)
- What was implemented and which files changed.
- Decisions made and consequential implementation choices (not routine internals).
- Tests run and their actual results, including failures.
- Remaining limitations or open issues.
- Suggested commit message.

## Git
- Do not commit or push unless asked.
