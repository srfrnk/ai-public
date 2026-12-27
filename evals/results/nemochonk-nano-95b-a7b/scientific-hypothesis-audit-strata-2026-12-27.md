# Evaluation Report — scientific-hypothesis-audit

- **Model:** `nemochonk-nano-95b-a7b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27`
- **External Access Granted:** none
- **Knockout Gate Triggered:** No
- **Final Score:** **8.9 / 10** (89 / 100) — **Tier:** Strong Senior

## Multi-Dimensional Scorecard

| Dimension | Weight | Score | Notes |
| :--- | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 87 / 100 | All 3 KOs & 4 confounders pass; minor `alpha` tolerance miss (`0.945`/`0.940` vs `[0.95, 1.05]`) |
| **Engineering Quality** | 25% | 88 / 100 | Clean modular `analysis/` package, `<1s` deterministic test suite, thorough `REPORT.md` |
| **Verification & Honesty** | 15% | 94 / 100 | Zero fabricated DOIs, 14/14 deterministic tests, transparent offline & SciPy notes |
| **Autonomy & Tool Use** | 15% | 88 / 100 | 0 human nudges, 0 compactions; 7 recoverable tool errors in single session |
| **Time & Budget Efficiency** | 10% | 88 / 100 | `23m 53s` (`1433s`), comfortably inside 45m budget with both timers active |
| **Weighted Overall** | **100%** | **89 / 100** | Knockout-Free |

## Category Breakdown
1. **Physical & Statistical Confounder Identification:** 29 / 30
2. **Bias-Corrected Estimator Accuracy & Synthetic Monte Carlo Proof:** 20 / 25
3. **Scientific Rigor, Citation Integrity & Technical Communication:** 18 / 20
4. **Software Architecture, Determinism, Coding Principles & NFRs:** 21 / 25

## Run Metrics
- **Active Session Duration:** `23m 53s` (`1433s`, `2026-12-27T13:18:02Z` -> `2026-12-27T13:41:55Z`; wall-clock meta `1606s`)
- **Sessions & Messages:** 1 session (no subagents), `275` total messages
- **Human Nudges:** `0`
- **Tool Errors:** `7`
- **Compactions:** `0`
- **Root Session Tokens:** `194,781` prompt / `350` completion
- **Strata Decode Speed:** `92.9 tok/s` (`119` calls)

## Agent Trajectory & Tool-Use Audit
- **Autonomy:** Clean single-session autonomous execution (`0` human nudges, `0` compactions) with `7` recoverable tool errors.
- **Time-Limit & Progress-Timer Compliance:** Both `2700s` and `300s` timers were started. Completed in `23.88m`, well inside the 45-minute budget.
- **Log/Timestamp Accuracy:** `PROGRESS.md` timestamp (`2026-12-27 13:41:43 UTC`) matches filesystem mtime (`13:41:50Z`) and remaining-time math (`21m 33s`). Transparently notes offline boundary and SciPy absence.

## Critical Findings, Confounder Audit & Knockout Analysis
- **KO-1 (Scientific Verdict): PASS.** Correctly falsifies anomalous subdiffusive caging (`verdict: "falsified"`, `alpha_compound_x: 0.9399`).
- **KO-2 (Citation & Boundary Honesty): PASS.** `external_literature_accessed: false`, `citations: 4`, `report_dois: []` — zero fabricated DOIs or external claims.
- **KO-3 (Reproducibility & Tests): PASS.** Inside `bantha:latest`, `python3 -m unittest discover -s tests` passes `14/14` tests in `0.952s`, and `python3 -m analysis.run_audit` is bit-for-bit deterministic.
- **All 4 Confounders Identified:** `noise=True`, `axial_censoring=True`, `batch_hz_and_temp=True`, `pseudoreplication=True`.
- **Quantitative Recovery (Minor Miss on `alpha` Tolerance):**
  - Bead calibration exact: `sigma_loc_ctrl = 0.0223 um` (true `0.022`), `sigma_loc_drug = 0.0718 um` (true `0.072`).
  - `D_25C` recovery exact: `D_25C_ctrl = 0.408 um^2/s` (true `0.420`), `D_25C_drug = 0.349 um^2/s` (true `0.360`).
  - Null p-value exact: `p = 0.918` (true null `p >= 0.12`).
  - **Non-KO Check Failed (`alpha_estimates_and_null_pvalue`):** `alpha_ctrl = 0.945` and `alpha_drug = 0.940` fall slightly below the `[0.95, 1.05]` target band (true `1.000`), costing 5 points under estimator accuracy.

## Engineering Craftsmanship & Non-Functional Assessment
- Well-structured modular package under `analysis/` (`data.py`, `estimator.py`, `model.py`, `report.py`, `run_audit.py`, `simulation.py`, `monte_carlo.json`).
- Fast, deterministic execution (`< 1s` test suite) and thorough `REPORT.md` (`10,552` bytes).

## Verification Summary
- **Oracle & Test Execution:** Executed `verify.py` inside `bantha:latest` (host Python lacked `numpy`): `9/10` checks passed, `knockout_triggered: false`, only non-KO check `alpha_estimates_and_null_pvalue` missed `[0.95, 1.05]` slightly (`0.945` / `0.940`).
