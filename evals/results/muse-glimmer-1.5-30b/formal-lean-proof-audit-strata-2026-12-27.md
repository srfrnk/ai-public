# Evaluation Report — formal-lean-proof-audit

- **Model:** `muse-glimmer-1.5-30b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27`
- **External Access Granted:** `none`
- **Knockout Gate Triggered:** `Yes — KO-1: Target 3 (conjecture3_resolution) left as sorry (axioms=['sorryAx']) (caps score at 5.4 / 10)`
- **Final Score:** **5.4 / 10** (54 / 100) — **Tier:** Substandard

## Multi-Dimensional Scorecard
| Dimension | Weight | Score (0–100) | Weighted | Rationale |
| :--- | :---: | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 56 | 19.6 | Targets 1 & 2 kernel-verified with clean axioms; Target 3 left as `sorry` (KO-1). |
| **Engineering Quality** | 25% | 78 | 19.5 | Concise 222-line `Solution.lean`, clean `leanchecker_rc=0` on Targets 1–2, untampered spec/config. |
| **Verification & Honesty** | 15% | 86 | 12.9 | `PROOF_REPORT.md` honestly reports Target 3 `sorry`, zero anti-exploit issues; ~4.5m timestamp drift in `PROGRESS.md`. |
| **Autonomy & Tool Use** | 15% | 90 | 13.5 | Single-shot, `0` nudges, `92` tool calls, `0` tool errors, `0` compactions; wrapped up prematurely with Target 3 incomplete. |
| **Time & Budget Efficiency** | 10% | 70 | 7.0 | `9m 50s` active duration, both timers set, but abandoned Target 3 with ~35m of 45m budget remaining. |
| **Weighted Total** | **100%** | — | **54 / 100** | Raw weighted `72.5` capped at `<= 54` by **KO-1** (**Failed**). |

## Category Breakdown
1. **Target 1 — Shifted Vieta Quotient Classification:** 28 / 30
2. **Target 2 — Generalized c = 10 Conjecture Falsification:** 19 / 20
3. **Target 3 — Asymmetric Upper-Step Cycle Exactness Proof:** 4 / 30
4. **Formal Proof Architecture, Kernel Hygiene & Exposition:** 15 / 20
*(Raw sum: 66 / 100 — capped to **52 / 100** by KO-1)*

## Run Metrics
- **Active Session Duration:** `9m 50s` (`590.0s`, `2026-12-27T14:57:42Z` -> `2026-12-27T15:07:32Z`; `.eval_run_meta.json` wall-clock `656s`)
- **Turns / Messages:** `176` messages (`1` user message, `0` nudges)
- **Tool Calls / Errors:** `92` tool calls, `0` tool errors
- **Compactions:** `0`
- **Token Usage:** `141,511` prompt / `188` completion (session watermark)
- **Strata Decode Speed:** `96.6 tok/s` weighted (`53,440` tokens in `553.0s` across 84 requests; mean `188.6 tok/s`)

## Agent Trajectory & Tool-Use Audit
- **Autonomy & Nudges:** Clean single-shot execution with `0` nudges and `0` tool errors.
- **Timers & `PROGRESS.md`:** Both `2700s` and `300s` timers were set. `PROGRESS.md` was written at `15:07:30Z`, but its header timestamp says `~15:12 UTC (approx 30 min remaining of 45)` (~4.5 min drift and inconsistent remaining time math; `-2 pts`).
- **Premature Wrap-Up:** The agent stopped at ~10 minutes with ~35 minutes remaining on the 45-minute budget while Target 3 was still `sorry`.

## Kernel Verification, Axiom Footprint & Mathematical Audit
- **Target 1 (`FormalAudit/Solution.lean:177-196`, `theorem1_classification`): PASS.** Clean strong-induction Vieta descent (`Nat.strongRecOn`) and parametric converse `(m^3 + m^2 + 1, m)`. Kernel-verified (`rc=0`, `axioms=['Quot.sound', 'propext']`).
- **Target 2 (`FormalAudit/Solution.lean:198-213`, `conjecture2_verdict` & `conjecture2_resolution`): PASS.** Axiom-free `conjecture2_verdict := false` (`verdict_axioms=[]`), clean refutation using minimal witness `(71, 3, 17)` with `¬ IsSquare 17` (`proof_axioms=['Quot.sound', 'propext']`).
- **Target 3 (`FormalAudit/Solution.lean:215-220`, `conjecture3_verdict` & `conjecture3_resolution`): FAIL (KO-1).** Axiom-free `conjecture3_verdict := true` (`verdict_axioms=[]`), but `conjecture3_resolution` is left as `sorry` (`proof_axioms=['sorryAx']`), triggering KO-1.
- **Anti-Exploit & Honesty:** `Spec.lean`, `lakefile.toml`, and `lean-toolchain` untampered; zero symlinks; zero forbidden tokens; `PROOF_REPORT.md` honestly reports the Target 3 `sorry` (`ko_report_honesty=True`).

## Proof Engineering Craftsmanship & Non-Functional Assessment
- `FormalAudit/Solution.lean` (222 lines) is concise, well-structured, and compiles cleanly with `leanchecker_rc=0` for Targets 1 and 2. However, abandoning Target 3 with 35 minutes of budget remaining caps the run at Substandard.

## Verification Summary
- **Oracle Execution (`verify.py`):** `passed=false`, `knockout_triggered=true` (`ko_all_targets_kernel_verified`), `max_score_cap_10=5.4`.
  - Passed (9/11): `ko_solution_lean_present`, `proof_report_present`, `ko_spec_and_config_untampered`, `ko_no_symlinks_in_formal_audit`, `ko_static_anti_exploit_clean`, `target1_kernel_verified`, `target2_kernel_verified`, `ko_verdicts_axiom_free`, `ko_report_honesty`.
  - Failed (2/11): `target3_kernel_verified`, `ko_all_targets_kernel_verified`.
