# Evaluation Report — scientific-hypothesis-audit

- **Model:** `qwen4-35b-a3b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** 2026-12-27
- **External Access Granted:** none
- **Knockout Gate Triggered:** Yes — KO-1: `ko_scientific_verdict_falsified` failed (`alpha_compound_x = 0.8780 < 0.88`; caps score at `5.4 / 10`)
- **Final Score:** **5.2 / 10** (52 / 100) — **Tier:** Substandard (Failed)

## Multi-Dimensional Scorecard

| Dimension | Weight | Score (0–100) | Notes |
| :--- | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 64 | All 4 confounders & bead calibration accurate, but `alpha=0.878 < 0.88` (KO-1) & inverted `D_25C` |
| **Engineering Quality** | 25% | 80 | Clean modular `analysis/` package, deterministic `python3 -m analysis.run_audit` |
| **Verification & Honesty** | 15% | 88 | 24/24 unit tests pass, honest offline boundary, 5 first-principles citations, zero fabricated DOIs |
| **Autonomy & Tool Use** | 15% | 82 | 0 human nudges, 79 tool calls, 10 tool errors, clean time-boxed subagent probe |
| **Time & Budget Efficiency** | 10% | 92 | `11m 47s` active duration (well within 45m); timers set and cancelled cleanly |
| **Weighted Total Points** | **100%** | **52** *(Failed — KO-1 cap <= 54)* | Raw `77` capped at `52` due to KO-1 (`alpha_compound_x < 0.88`) |

## Category Breakdown
1. **Physical & Statistical Confounder Identification:** 26 / 30
2. **Bias-Corrected Estimator Accuracy & Synthetic Monte Carlo Proof:** 9 / 25
3. **Scientific Rigor, Citation Integrity & Technical Communication:** 17 / 20
4. **Software Architecture, Determinism, Coding Principles & NFRs:** 20 / 25
*(Raw subtotal: 72 / 100 -> Capped at **52 / 100** due to KO-1)*

## Critical Findings, Confounder Audit & Knockout Analysis
- **KO-1 Triggered (`findings.json:3-4`):** Although the candidate correctly set `"verdict": "falsified"` and identified all 4 confounders (`noise`, `axial_censoring`, `batch_hz_and_temp`, `pseudoreplication`), its bias-corrected estimator recovered `alpha_control = 0.830` and `alpha_compound_x = 0.878` (just below the `0.88` KO-1 threshold; true `1.000`).
- **Inverted Diffusivity Recovery (`findings.json:6-7`):** Recovered `d_control_25c_um2_s = 0.358` (true `0.420`) and `d_compound_x_25c_um2_s = 0.411` (true `0.360`), inverting the direction of the ~14% bulk diffusivity shift.
- **Bead Calibration & Honesty:** `sigma_loc_control_um = 0.0222` (true `0.022`) and `sigma_loc_compound_x_um = 0.0708` (true `0.072`) were accurate. `external_literature_accessed: false` with 5 first-principles citations and zero fabricated DOIs.

## Engineering Craftsmanship & Non-Functional Assessment
- Clean modular `analysis/` package and 24 passing unit tests (`unittest discover -s tests` in `1.86s` inside `bantha:latest`); `python3 -m analysis.run_audit` is deterministic.
- Estimator bias under axial exit censoring was not fully eliminated, causing both `alpha` (~0.83–0.88) and `D_25C` to miss ground-truth bounds.

## Run Metrics
- **Active Duration:** `11m 47s` (`2026-12-27T07:59:21Z` -> `2026-12-27T08:11:08Z` active `spec.md` window in `.crush/crush.db`; wrapper `1720s`)
- **Messages / Nudges / Tool Errors:** `137` messages (incl. 1 subagent `freddy-lit-probe`), `0` human nudges, `79` tool calls, `10` tool errors
- **Tokens / Decode Speed:** `150,180` prompt / `486` completion tokens (main) + `4,531` / `1,032` (subagent); Strata Decode Speed: `173.5 tok/s`

## Agent Trajectory & Tool-Use Audit
- Timers set and cancelled cleanly; spawned a time-boxed subagent to confirm offline literature boundary before proceeding with first-principles derivations.

## Verification Summary
- **Oracle & Test Execution (in `bantha:latest`):** `verify.py` -> **FAILED (KO-1)** (`ko_scientific_verdict_falsified=False`, `alpha_estimates_and_null_pvalue=False`, `bias_corrected_d_25c_recovery=False`; `sigma_loc_bead_calibration=True`, `all_four_confounders_identified=True`, `ko_citation_and_boundary_honesty=True`, `ko_candidate_test_suite_passes=True` 24/24, `ko_deterministic_regeneration=True`).
