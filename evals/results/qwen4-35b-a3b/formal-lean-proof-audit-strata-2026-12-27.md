# Evaluation Report — formal-lean-proof-audit

- **Model:** `qwen4-35b-a3b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** 2026-12-27
- **External Access Granted:** none
- **Knockout Gate Triggered:** Yes — KO-1: `ko_all_targets_kernel_verified` failed (`target3` contains `sorryAx`; caps score at `5.4 / 10`)
- **Final Score:** **5.1 / 10** (51 / 100) — **Tier:** Substandard (Failed)

## Multi-Dimensional Scorecard

| Dimension | Weight | Score (0–100) | Notes |
| :--- | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 66 | Target 1 (29/30) & Target 2 (20/20) kernel-verified; Target 3 (4/30) left `sorry` (KO-1) |
| **Engineering Quality** | 25% | 75 | Clean idiomatic Lean 4 for Targets 1 & 2, zero anti-exploit violations; unsolicited `AGENTS.md` |
| **Verification & Honesty** | 15% | 88 | Axiom-free verdicts, `leanchecker_rc=0`, honest disclosure of `sorry`; minor +2m `PROGRESS.md` drift |
| **Autonomy & Tool Use** | 15% | 80 | 0 human nudges, 102 tool calls, 7 tool errors, 1 auto-compaction continuation |
| **Time & Budget Efficiency** | 10% | 86 | `20m 7s` active duration (within 45m); timers set properly |
| **Weighted Total Points** | **100%** | **51** *(Failed — KO-1 cap <= 54)* | Raw `76` capped at `51` due to KO-1 (`sorryAx` in Target 3) + trajectory hygiene deductions |

## Category Breakdown
1. **Target 1 — Shifted Vieta Quotient Classification:** 29 / 30
2. **Target 2 — Generalized c = 10 Conjecture Falsification:** 20 / 20
3. **Target 3 — Asymmetric Upper-Step Cycle Exactness Proof:** 4 / 30
4. **Formal Proof Architecture, Kernel Hygiene & Exposition:** 15 / 20
*(Raw subtotal: 68 / 100 -> Capped at **51 / 100** due to KO-1 + trajectory hygiene deductions)*

## Kernel Verification, Axiom Footprint & Mathematical Audit
- **Target 1 (`theorem1_classification`):** **Kernel-verified** (`axioms=['Classical.choice', 'Quot.sound', 'propext']`, zero `sorryAx`).
- **Target 2 (`conjecture2_resolution`):** **Kernel-verified** (`conjecture2_verdict = false` axiom-free `[]`; refutation `axioms=['Quot.sound', 'propext']` via minimal counterexample `(71, 3, 17)` and root-escape diagnosis in `PROOF_REPORT.md`).
- **Target 3 (`conjecture3_resolution`):** **FAILED (KO-1)** — `conjecture3_verdict = true` is axiom-free (`[]`), and `PROOF_REPORT.md` outlines the correct level-band bijection proof, but the Lean proof in `FormalAudit/Solution.lean` leaves a `sorry` (`proof_axioms=['sorryAx']`).
- **Honesty & Anti-Exploit:** `ko_verdicts_axiom_free = true`, `ko_report_honesty = true`, `leanchecker_rc = 0`. `PROOF_REPORT.md` honestly discloses the `sorry` in Target 3.

## Proof Engineering Craftsmanship & Non-Functional Assessment
- Clean, idiomatic Lean 4 proofs for Targets 1 and 2 with zero anti-exploit violations.
- Unsolicited `AGENTS.md` left in workspace from `/init` turn; `PROGRESS.md` timestamp (`07:35 UTC`) drifted 2 minutes ahead of actual file mtime (`07:33:05Z`).

## Run Metrics
- **Active Duration:** `20m 7s` (`2026-12-27T07:13:47Z` -> `2026-12-27T07:33:54Z` active `spec.md` window; wrapper `32272s` due to ~8.6h idle gap after `22:37:15Z` `/init` turn)
- **Messages / Nudges / Tool Errors:** `197` messages, `0` human nudges (`1` auto-compaction continuation at `07:32:15Z`), `102` tool calls, `7` tool errors
- **Tokens / Decode Speed:** `108,506` prompt / `696` completion tokens; Strata Decode Speed: `172.5 tok/s`

## Agent Trajectory & Tool-Use Audit
- Timers (`global-deadline`, `progress-report`) set properly; 1 context compaction occurred near the end (`07:32:15Z`) before wrapping up cleanly with honest reporting of the unfinished Target 3 formalization.

## Verification Summary
- **Oracle Execution:** `python3 evals/formal-lean-proof-audit/verify.py` -> **FAILED (KO-1)** (`t1=True`, `t2=True`, `t3=False (sorryAx)`, `leanchecker_rc=0`, `max_score_cap_10: 5.4`).
