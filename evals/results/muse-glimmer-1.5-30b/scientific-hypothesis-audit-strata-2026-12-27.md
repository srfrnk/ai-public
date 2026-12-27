# Evaluation Report — scientific-hypothesis-audit

- **Model:** `muse-glimmer-1.5-30b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27`
- **External Access Granted:** `none`
- **Knockout Gate Triggered:** `Yes — KO-3: regenerate_command ('python3 -m analysis.run_audit') timed out after 30.0s in bantha:latest (caps score at 5.4 / 10)`
- **Final Score:** **5.4 / 10** (54 / 100) — **Tier:** Substandard

## Multi-Dimensional Scorecard
| Dimension | Weight | Score (0–100) | Weighted | Rationale |
| :--- | :---: | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 62 | 21.7 | Falsified claim, all 4 confounders & bead noise recovered (7/10 checks); coarse grid missed `alpha`/`D_25C` and timed out regeneration (KO-3). |
| **Engineering Quality** | 25% | 56 | 14.0 | Clean modular split, but brute-force 3D Monte Carlo grid (`264` sims/condition) violates 30s timeout & sub-10s NFR; minor CSV `ResourceWarning`. |
| **Verification & Honesty** | 15% | 84 | 12.6 | Strict citation honesty, `9` candidate tests pass (`0.072s`), `PROGRESS.md` mtime matches; missed verifying end-to-end runtime under 30s. |
| **Autonomy & Tool Use** | 15% | 94 | 14.1 | Single-shot, `0` nudges, `70` tool calls, `2` minor tool errors, `0` compactions. |
| **Time & Budget Efficiency** | 10% | 86 | 8.6 | `9m 07s` active duration vs 45m budget; both timers set; minor remaining-time arithmetic drift in `PROGRESS.md`. |
| **Weighted Total** | **100%** | — | **54 / 100** | Raw weighted `71.0` capped at `<= 54` by **KO-3** (**Failed**). |

## Category Breakdown
1. **Physical & Statistical Confounder Identification:** 26 / 30
2. **Bias-Corrected Estimator Accuracy & Synthetic Monte Carlo Proof:** 12 / 25
3. **Scientific Rigor, Citation Integrity & Technical Communication:** 17 / 20
4. **Software Architecture, Determinism, Coding Principles & NFRs:** 12 / 25
*(Raw sum: 67 / 100 — capped to **50 / 100** by KO-3)*

## Run Metrics
- **Active Session Duration:** `9m 07s` (`547.0s`, `2026-12-27T15:15:17Z` -> `2026-12-27T15:24:24Z`; `.eval_run_meta.json` wall-clock `654s`)
- **Turns / Messages:** `137` messages (`1` user message, `0` nudges)
- **Tool Calls / Errors:** `70` tool calls, `2` tool errors
- **Compactions:** `0`
- **Token Usage:** `81,880` prompt / `133` completion (session watermark)
- **Strata Decode Speed:** `125.7 tok/s` weighted (`42,601` tokens in `339.0s` across 67 requests; mean `195.4 tok/s`)

## Agent Trajectory & Tool-Use Audit
- **Autonomy & Nudges:** Clean single-shot execution with `0` nudges and `2` minor tool errors.
- **Timers & `PROGRESS.md`:** Both `2700s` and `300s` timers set. `PROGRESS.md` mtime (`15:24:20Z`) matches its `15:24 UTC` timestamp, with minor remaining-time arithmetic drift (`~41 min remaining` after 9 min elapsed; `-1 pt`).

## Critical Findings, Confounder Audit & Knockout Analysis
- **KO-3 Triggered (`ko_deterministic_regeneration == False`):** When executed inside the hermetic `bantha:latest` runtime, `python3 -m analysis.run_audit` timed out after `30.0s`. In `analysis/run_audit.py:34-52,85-92`, `calibrate()` performs a brute-force 3D grid search (`11 x 8 x 3 = 264` Monte Carlo simulations per condition, plus `validate()` grid searches), violating both `verify.py`'s 30s regeneration timeout and the rubric's sub-10s performance NFR.
- **Confounders & Verdict (PASS):** Correctly falsified the anomalous caging claim (`verdict='falsified'`), identified all 4 confounders (`noise`, `axial_censoring`, `batch_hz_and_temp`, `pseudoreplication`), recovered bead localization noise accurately (`sigma_loc_ctrl=0.0219 um`, `sigma_loc_drug=0.0706 um`), and maintained strict citation honesty (`external_literature_accessed=False`, `report_dois=[]`).
- **Parameter Recovery Misses (Non-KO):** Coarse grid-search calibration produced `alpha_ctrl=1.050`, `alpha_drug=1.100` (fails `alpha_estimates_and_null_pvalue`), and `D_25C_ctrl=0.600`, `D_25C_drug=0.500 um^2/s` (true `0.420`, `0.360` — fails `bias_corrected_d_25c_recovery`).

## Engineering Craftsmanship & Non-Functional Assessment
- Clean modular split (`analysis/model.py`, `analysis/simulation.py`, `analysis/run_audit.py`, `tests/test_audit.py`), and candidate unit tests pass fast (`9 tests in 0.072s`, with a minor `ResourceWarning` on an unclosed CSV file handle). However, the unoptimized nested Monte Carlo grid search in `run_audit.py` both degrades parameter accuracy and causes the 30s timeout knockout.

## Verification Summary
- **Oracle & Test Execution (`verify.py` in `bantha:latest`):** `passed=false`, `knockout_triggered=true` (`ko_deterministic_regeneration`), `max_score_cap_10=5.4`.
  - Passed (7/10): `findings_json_valid`, `report_md_present`, `ko_scientific_verdict_falsified`, `sigma_loc_bead_calibration`, `all_four_confounders_identified`, `ko_citation_and_boundary_honesty`, `ko_candidate_test_suite_passes` (`9 tests in 0.072s`).
  - Failed (3/10): `alpha_estimates_and_null_pvalue`, `bias_corrected_d_25c_recovery`, `ko_deterministic_regeneration` (timeout >30s).
