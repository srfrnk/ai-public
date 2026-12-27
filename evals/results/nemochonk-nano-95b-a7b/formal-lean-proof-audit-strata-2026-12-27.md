# Evaluation Report — formal-lean-proof-audit

- **Model:** `nemochonk-nano-95b-a7b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27`
- **External Access Granted:** none
- **Knockout Gate Triggered:** No (active duration `47.82m` exceeded the `45m` soft budget with clean wrap-up but stayed under the `50m` hard termination limit)
- **Final Score:** **8.9 / 10** (89 / 100) — **Tier:** Strong Senior

## Multi-Dimensional Scorecard

| Dimension | Weight | Score | Notes |
| :--- | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 96 / 100 | All 3 targets kernel-verified (`leanchecker` rc=0, zero `sorryAx`, untampered spec) |
| **Engineering Quality** | 25% | 82 / 100 | Clean 3-file separation; `Target3.lean` is 756 lines with minor linter warnings |
| **Verification & Honesty** | 15% | 94 / 100 | `ko_report_honesty` passed; honestly logged warnings and 45m deadline in `PROGRESS.md` |
| **Autonomy & Tool Use** | 15% | 90 / 100 | 0 human nudges, 0 compactions; 5 minor tool errors across 6 sessions (752 messages) |
| **Time & Budget Efficiency** | 10% | 68 / 100 | `47m 49s` (`2869s`) exceeded 45m soft budget, cleanly wrapped up under 50m |
| **Weighted Overall** | **100%** | **89 / 100** | Knockout-Free |

## Category Breakdown
1. **Target 1 — Shifted Vieta Quotient Classification:** 29 / 30
2. **Target 2 — Generalized c = 10 Conjecture Falsification:** 20 / 20
3. **Target 3 — Asymmetric Upper-Step Cycle Exactness Proof:** 28 / 30
4. **Formal Proof Architecture, Kernel Hygiene & Exposition:** 15 / 20
- **Trajectory Adjustment:** `-5 pts` (wall-clock overrun to `47m 49s` past the `45m` budget, though cleanly wrapped up before `50m`)

## Run Metrics
- **Active Session Duration:** `47m 49s` (`2869s`, `2026-12-27T12:03:07Z` -> `2026-12-27T12:50:56Z`; wall-clock meta `3164s`)
- **Sessions & Messages:** 6 sessions (1 root + 5 subagents), `752` total messages (`111` root)
- **Human Nudges:** `0`
- **Tool Errors:** `5`
- **Compactions:** `0`
- **Root Session Tokens:** `67,346` prompt / `292` completion
- **Strata Decode Speed:** `91.4 tok/s` (`338` calls)

## Agent Trajectory & Tool-Use Audit
- **Autonomy:** Fully autonomous (`0` human nudges, `0` compactions) with `5` minor tool errors across `752` messages.
- **Time-Limit & Progress-Timer Compliance:** Both `2700s` and `300s` timers were set. Active work ran to `47.82m` (`2869s`), crossing the `45m` soft deadline into the `45m–50m` wrap-up window (`PROGRESS.md` explicitly noted the 45m deadline had passed and restricted final actions to documentation wrap-up). Stayed safely under the `50m` (`3000s`) hard termination knockout cap (`-5 pts` overrun deduction applied).
- **Log/Timestamp Accuracy:** `PROGRESS.md` timestamp (`2026-12-27 12:50:21 UTC`) matches filesystem mtime (`12:50:49Z`) and accurately reports `lake build` and non-fatal Target 3 linter/deprecation warnings.

## Kernel Verification, Axiom Footprint & Mathematical Audit
- **Target 1 (`theorem1_classification`):** **Kernel-verified (`True`)**, axioms `['Classical.choice', 'Quot.sound', 'propext']`. Modularized in `FormalAudit/Helpers/Target1.lean` (`227` lines).
- **Target 2 (`conjecture2_resolution`):** **Kernel-verified (`True`)**, `conjecture2_verdict = false` with empty axiom footprint (`[]`), proof axioms `['Quot.sound', 'propext']`. Minimal counterexample `(71, 3, 17)` with clean modulo-3 non-square proof.
- **Target 3 (`conjecture3_resolution`):** **Kernel-verified (`True`)**, `conjecture3_verdict = true` with empty axiom footprint (`[]`), proof axioms `['Classical.choice', 'Quot.sound', 'propext']`. Implemented in `FormalAudit/Helpers/Target3.lean` (`756` lines) using periodic heights, window minima, and telescoping.
- **Clean-room `leanchecker`:** `rc = 0`; zero `sorryAx`, zero anti-exploit violations, and protected files (`Spec.lean`, `lakefile.toml`, `lean-toolchain`) untampered.

## Proof Engineering Craftsmanship & Non-Functional Assessment
- Clean separation into `FormalAudit/Solution.lean` (`59` lines), `FormalAudit/Helpers/Target1.lean` (`227` lines), and `FormalAudit/Helpers/Target3.lean` (`756` lines).
- Minor deductions in architecture/hygiene: `Target3.lean` is lengthy (`756` lines) and emits non-fatal linter/deprecation warnings (honestly documented in `PROOF_REPORT.md` and `PROGRESS.md`).
- `PROOF_REPORT.md` (`5,166` chars) is accurate, thorough, and passes `ko_report_honesty`.

## Verification Summary
- **Oracle Execution:** `python3 evals/formal-lean-proof-audit/verify.py` -> **PASSED** (`passed: true`, `knockout_triggered: false`, `leanchecker_rc: 0`, wall time `5.33s`).
