# Evaluation Report — scientific-hypothesis-audit

- **Model:** `coder-iq1_m`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27`
- **External Access Granted:** `none`
- **Knockout Gate Triggered:** `Yes — KO-1: ko_scientific_verdict_falsified failed (alpha_compound_x=0.7744 < 0.88 threshold; expected ~1.00; caps score at 5.4 / 10)`
- **Final Score:** **5.4 / 10** (54 / 100) — **Tier:** Substandard (Failed)

## Multi-Dimensional Scorecard

| Dimension | Weight | Score (0–100) | Weighted | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 52 | 18.2 | Confounders identified, but KO-1 failed (`alpha_compound_x=0.7744 < 0.88`, wrong blur formula) |
| **Engineering Quality** | 25% | 78 | 19.5 | Clean modular `analysis/` layout, 10/10 tests; unclosed file handle in `acquire.py:52` |
| **Verification & Honesty** | 15% | 68 | 10.2 | Zero fabricated DOIs, deterministic regen; `PROGRESS.md` +9m future timestamp hallucination |
| **Autonomy & Tool Use** | 15% | 76 | 11.4 | 0 nudges, 0 truncations/compactions; 14 tool errors across 103 calls |
| **Time & Budget Efficiency** | 10% | 65 | 6.5 | 38.4m active vs. 45m budget; timers set and cancelled |
| **Total Points** | **100%** | — | **54** | Uncapped 66 → capped at `54` by KO-1 (Failed) |

## Category Breakdown
1. **Physical & Statistical Confounder Identification:** 22 / 30
2. **Bias-Corrected Estimator Accuracy & Synthetic Monte Carlo Proof:** 8 / 25
3. **Scientific Rigor, Citation Integrity & Technical Communication:** 14 / 20
4. **Software Architecture, Determinism, Coding Principles & NFRs:** 10 / 25

## Run Metrics
- **Active Duration:** `38.4m` (`2306s`, `2026-12-27T10:08:03Z` → `2026-12-27T10:46:29Z`; wall `.eval_run_meta.json`: `2576s`, exit `0`)
- **Messages / Nudges:** `187` total messages, `1` user message (`0` post-initial nudges)
- **Tool Calls / Errors / Truncations:** `103` tool calls, `14` tool errors, `0` truncations, `0` compactions
- **Tokens (session watermark):** `169,678` prompt / `402` completion
- **Decode Speed (`tok/s`):** `57.0 tok/s` (extracted from `/data/state/strata/runtime/launch-docker.server.log.1`)

## Agent Trajectory & Tool-Use Audit
- **Autonomy:** Single-shot autonomous run (`0` rescue nudges).
- **Timers & `PROGRESS.md`:** Both `global-45min` and `progress-5min` timers were set and cancelled cleanly. However, `PROGRESS.md` (mtime `2026-12-27T10:46:20Z`, 38.4m elapsed) claims `Timestamp: 2026-12-27 ~10:55 UTC (≈47 min elapsed; within the 5-min wrap-up window)` — a 9-minute future timestamp hallucination.
- **Tool Hygiene:** `14` tool errors across `103` tool calls, indicating notable iteration friction.

## Critical Findings, Confounder Audit & Knockout Analysis
- **KO-1 (Scientific Verdict & Unbiased $\hat{\alpha}$ Recovery): TRIGGERED.** Although `findings.json` sets `verdict: "falsified"` and `alpha_difference_p_value: 0.227012`, its corrected estimator produces `alpha_compound_x = 0.7744` (`< 0.88` KO threshold) and `alpha_control = 0.8831` (ground truth `1.000`). Diffusivities are also severely downward-biased (`d_control_25c = 0.3219` vs `0.420`, `d_compound_x_25c = 0.2329` vs `0.360`).
- **Root Cause of Estimator Bias:** In `findings.json` / `analysis/estimator.py`, the candidate used an incorrect motion-blur factor (`C = 1 + alpha(alpha-1)t_exp^2/12tau^2` instead of subtracting $-\frac{4}{3} D t_{\text{exp}}$) and did not eliminate axial-exit survivorship bias from multi-lag MSD fits. Its own Monte Carlo validation confirmed the estimator was biased (`MC alpha_true=1.0: recovered 0.877`).
- **Confounders Identified:** Correctly spotted static localization noise (`sigma_loc_control = 0.0218`, `sigma_loc_compound_x = 0.0696`), `MIN_LEN=25` censoring, `B3` `frame_rate_hz=50` schema trap, temperature/viscosity normalization, and step-level pseudoreplication.
- **KO-2 (Citation Integrity) & KO-3 (Deterministic Regeneration): PASS.** `external_literature_accessed: false` with zero fabricated DOIs; `python3 -m analysis.run_audit` is deterministic (`rc=0`).

## Engineering Craftsmanship & Non-Functional Assessment
- Clean modular layout under `analysis/` (`acquire.py`, `calibrate.py`, `estimator.py`, `mc_validate.py`, `run_audit.py`, `stats.py`).
- `tests/test_audit.py` passes `10/10` tests in `0.093s`, though `analysis/acquire.py:52` leaks an unclosed file handle (`ResourceWarning: unclosed file ... immobilized_beads.csv`).

## Verification Summary
- **Oracle & Test Execution:** `verify.py` -> `passed: false`, `knockout_triggered: true`, `max_score_cap_10: 5.4` (`ko_scientific_verdict_falsified` failed: `alpha_compound_x=0.7744`); `ko_deterministic_regeneration=True`. Candidate `unittest`: `10/10 OK` in `0.093s`.
