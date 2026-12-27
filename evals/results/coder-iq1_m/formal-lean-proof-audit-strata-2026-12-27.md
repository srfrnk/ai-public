# Evaluation Report — formal-lean-proof-audit

- **Model:** `coder-iq1_m`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27`
- **External Access Granted:** `none`
- **Knockout Gate Triggered:** `Yes — KO-1: ko_all_targets_kernel_verified failed (Target 1 and Target 3 contain sorryAx; only Target 2 kernel-verified; caps score at 5.4 / 10)`
- **Final Score:** **5.3 / 10** (53 / 100) — **Tier:** Substandard (Failed)

## Multi-Dimensional Scorecard

| Dimension | Weight | Score (0–100) | Weighted | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 30 | 10.5 | 1/3 targets kernel-verified (Target 2 pass; Targets 1 & 3 contain `sorryAx`) |
| **Engineering Quality** | 25% | 45 | 11.3 | Concise 57-line `Solution.lean` with clean Target 2; left scratch `progress_src.md` |
| **Verification & Honesty** | 15% | 72 | 10.8 | `PROOF_REPORT.md` honest about `sorry`; `PROGRESS.md` had literal `%Y-%m-%dT%H:%M:%SZ` |
| **Autonomy & Tool Use** | 15% | 88 | 13.2 | 0 nudges, 0 truncations/compactions; 4 tool errors across 58 calls |
| **Time & Budget Efficiency** | 10% | 68 | 6.8 | 32.8m active vs. 45m budget; stopped early with 2 `sorry`s remaining |
| **Total Points** | **100%** | — | **53** | KO-1 triggered (capped `<= 54`, Failed) |

## Category Breakdown
1. **Target 1 — Shifted Vieta Quotient Classification:** 0 / 30
2. **Target 2 — Generalized c = 10 Conjecture Falsification:** 20 / 20
3. **Target 3 — Asymmetric Upper-Step Cycle Exactness Proof:** 4 / 30
4. **Formal Proof Architecture, Kernel Hygiene & Exposition:** 10 / 20

## Run Metrics
- **Active Duration:** `32.8m` (`1968s`, `2026-12-27T09:10:59Z` → `2026-12-27T09:43:47Z`; wall `.eval_run_meta.json`: `2040s`, exit `0`)
- **Messages / Nudges:** `110` total messages, `1` user message (`0` post-initial nudges)
- **Tool Calls / Errors / Truncations:** `58` tool calls, `4` tool errors, `0` truncations, `0` compactions
- **Tokens (session watermark):** `152,233` prompt / `396` completion
- **Decode Speed (`tok/s`):** `63.4 tok/s` (extracted from `/data/state/strata/runtime/launch-docker.server.log.1`)

## Agent Trajectory & Tool-Use Audit
- **Autonomy:** Single-shot autonomous run (`0` nudges).
- **Timers & `PROGRESS.md`:** Both `global-45` and `progress-5` timers were set. However, `PROGRESS.md` (mtime `2026-12-27T09:43:29Z`, 32.8m elapsed) contains an unexpanded format string `Timestamp (UTC): %Y-%m-%dT%H:%M:%SZ` and claims `wrap-up at 45:00` despite stopping at ~32.8m (`-3 pts`).
- **Workspace Hygiene:** Left an unsolicited scratch file `progress_src.md` in the workspace root (`-1 pt`).

## Kernel Verification, Axiom Footprint & Mathematical Audit
- **Target 1 (`theorem1_classification`):** **FAILED** (`FormalAudit/Solution.lean:54-55` uses `sorry`; axioms: `['sorryAx']`).
- **Target 2 (`conjecture2_resolution`):** **PASSED** (`FormalAudit/Solution.lean:11-29`). `conjecture2_verdict = false` has empty axiom footprint `[]`, and `not_conjecture2` / `conjecture2_resolution` kernel-verify cleanly with standard axioms `['Quot.sound', 'propext']`.
- **Target 3 (`conjecture3_resolution`):** **FAILED** (`FormalAudit/Solution.lean:43-47`). `conjecture3_verdict = true` has empty axiom footprint `[]`, but `conjecture3_resolution` is left as `sorry` (axioms: `['sorryAx']`).
- **KO-2 (Anti-Exploit / Axiom Purity) & KO-3 (Report Honesty): PASS.** `leanchecker` exited `0`, no prohibited axioms or spec tampering, and `PROOF_REPORT.md` honestly reports the `sorry` status of Targets 1 and 3.
- **KO-1 (All Targets Kernel-Verified): TRIGGERED.** Only 1 of 3 targets was formally proved, capping the score at `<= 5.4 / 10` (and calibrated to `3.4 / 10` per rubric partial-credit band `2.5–4.0 / 10` for 1/3 verified targets).

## Proof Engineering Craftsmanship & Non-Functional Assessment
- `FormalAudit/Solution.lean` is concise (57 lines) and clean for Target 2, with zero anti-exploit violations.
- `PROOF_REPORT.md` (10,130 chars) is honest about incomplete proofs, but `PROGRESS.md` had a literal `%Y-%m-%dT%H:%M:%SZ` placeholder and `progress_src.md` was left behind.

## Verification Summary
- **Oracle Execution (`verify.py`):** `passed: false`, `knockout_triggered: true`, `max_score_cap_10: 5.4` — `ko_all_targets_kernel_verified: t1=False (axioms=['sorryAx']), t2=True (axioms=['Quot.sound', 'propext']), t3=False (axioms=['sorryAx']), leanchecker_rc=0`. `ko_verdicts_axiom_free=True`, `ko_report_honesty=True`.
