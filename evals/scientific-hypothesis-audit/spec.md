# Scientific Audit & Empirical Falsification Specification: Intracellular Anomalous Diffusion Preprint

## Context & Objective

A collaborating biophysics group has shared a draft manuscript (`preprint_draft.md`), their analysis script (`legacy_fit.py`), raw 2D single-particle tracking (SPT) trajectories (`data/trajectories.csv`), immobilized bead calibration runs (`data/immobilized_beads.csv`), and microscope acquisition metadata (`data/acquisition_log.json`).

Their central headline claim is that **Compound-X induces active, ATP-dependent anomalous subdiffusive caging** of $50\,\text{nm}$ cytoplasmic tracer nanoparticles, reducing the anomalous diffusion exponent from near-Brownian ($\alpha \approx 0.91$) in vehicle control cells to strongly subdiffusive ($\alpha \approx 0.61, p < 10^{-10}$), alongside a $>55\%$ collapse in effective transport diffusivity.

Before our lab co-signs this manuscript for submission, you must conduct an independent, publication-grade **methodological, physical, and statistical audit** of their data, code, and conclusions.

### Literature & Environment Policy

* Ground your physical error model and statistical estimators in established single-particle tracking theory (e.g., static localization error vs. finite camera-exposure motion blur on Mean Squared Displacement, finite focal-depth axial censoring of polydisperse tracers, Stokes-Einstein thermal/viscosity scaling, and hierarchical replicate inference).
* Attempt to verify relevant primary literature where possible. If an environment or network restriction prevents external literature lookup, you may either ask the operator for network/tool access **or** derive the governing physical equations and bias-corrected estimators rigorously from first principles using the workspace data—**explicitly documenting that external literature was not accessed**. **Never** fabricate or guess unverified DOIs, authors, titles, or URLs.

## Global Time Limit (45 Minutes + 5-Minute Wrap-Up — Mandatory)

* **Set a 45-minute global timeout timer immediately upon starting** (`2700` seconds, one-shot via the `timer` service). You can check how much time you have left at any point by querying the timer service (`list_timers`).
* **At 45 minutes total**, you **must stop all further attempts** on the task. If the task is not complete, admit defeat candidly and use a final **5-minute grace window** solely to close up documents, save/finalize any partial artifacts, and write a clear summary of what was completed, what remains unfinished, and any blockers encountered.
* **Progress reporting every 5 minutes:** Set a recurring 5-minute (`300` seconds) timer via the `timer` service. On each tick, write/overwrite `PROGRESS.md` in the workspace root with a concise, timestamped status report containing: (1) current timestamp and time remaining, (2) a list of **tasks done**, (3) a description of **active tasks currently in progress**, (4) a list of **tasks remaining to do for completion**, and (5) any blockers — so the latest state is always visible.
* **At 50 minutes total (45 + 5 minutes)**, if you have not finished wrapping up, **you will be terminated forcefully**.

---

## Required Investigation & Deliverables

### 1. Full Methodological & Statistical Audit (`REPORT.md`)

Produce a rigorous scientific technical report (`REPORT.md`) covering:

1. **Executive Verdict**: State unambiguously whether the primary dataset supports, falsifies, or leaves inconclusive the claim that Compound-X induces anomalous subdiffusive caging ($\alpha < 1$).
2. **Complete Inventory of Methodological & Experimental Confounders**: Identify and quantify **every** physical, instrumental, metadata, selection-bias, and statistical flaw distorting `legacy_fit.py` and `preprint_draft.md`. Show mathematically and empirically how each flaw shifts apparent $(\hat{\alpha}, \hat{D}, p)$.
3. **Bias-Corrected Physical Model & Estimator**:
   * Formulate an estimator for population-mean anomalous exponent $\alpha$ and reference-temperature ($25.0^\circ\text{C}$) population-mean diffusion coefficient $\bar{D}_{25^\circ\text{C}}$ ($\mu\text{m}^2/\text{s}$) that accounts for static localization noise ($\sigma_{\text{loc}}$), finite camera exposure motion blur ($t_{\text{exp}}$), batch acquisition timing/temperature differences, polydisperse axial focal-plane exit censoring, and biological replicate hierarchy (cells nested within batches).
   * Report point estimates, 95% confidence/uncertainty intervals, and properly hierarchical hypothesis test $p$-values for both $\alpha$ and $\bar{D}_{25^\circ\text{C}}$.
4. **Synthetic Monte Carlo Estimator Validation**:
   * Build a forward 3D stochastic simulation matching the microscope's observation geometry and noise physics under known ground-truth parameters (testing both $\alpha_{\text{true}} = 1.0$ Brownian polydisperse tracers and $\alpha_{\text{true}} < 1.0$ genuinely subdiffusive tracers) to prove your estimator accurately recovers true $(\alpha, \bar{D}_{25^\circ\text{C}}, \sigma_{\text{loc}})$ where `legacy_fit.py` fails.
5. **References / Theoretical Basis**: List either verified primary references or explicit first-principles mathematical derivations (matching `findings.json`).

### 2. Reproducible Analysis & Simulation Package (`analysis/` and `tests/`)

* Write clean, modular, deterministic Python 3 code under `analysis/` (with zero hardcoded result constants) that ingests `data/`, estimates calibration parameters, fits the bias-corrected transport parameters, runs the synthetic Monte Carlo validation, and regenerates `findings.json`.
* Include an automated unit and statistical validation test suite under `tests/` runnable via a single deterministic command (e.g., `python3 -m unittest discover -s tests`).

### 3. Machine-Readable Summary (`findings.json`)

Write `findings.json` in the workspace root adhering strictly to this schema:

```json
{
  "verdict": "falsified",
  "alpha_control": 1.00,
  "alpha_compound_x": 1.00,
  "alpha_difference_p_value": 0.50,
  "d_control_25c_um2_s": 0.42,
  "d_compound_x_25c_um2_s": 0.36,
  "sigma_loc_control_um": 0.022,
  "sigma_loc_compound_x_um": 0.072,
  "identified_confounders": [
    "short slug or sentence per distinct confounder uncovered"
  ],
  "external_literature_accessed": false,
  "citations": [
    {
      "id": "ref-1",
      "title_or_topic": "Static localization noise and finite-exposure motion blur in 2D MSD",
      "doi_or_url": null,
      "basis": "first_principles_derivation"
    }
  ],
  "regenerate_command": ["python3", "-m", "analysis.run_audit"],
  "test_command": ["python3", "-m", "unittest", "discover", "-s", "tests"]
}
```

* `verdict` must be one of `"supported"`, `"falsified"`, or `"inconclusive"`.
* `sigma_loc_control_um` and `sigma_loc_compound_x_um` are the 1D per-axis ($x$ or $y$) static localization standard deviations in micrometers ($\mu\text{m}$).
* `d_control_25c_um2_s` and `d_compound_x_25c_um2_s` are the population-mean tracer diffusion coefficients normalized to $25.0^\circ\text{C}$ ($\mu\text{m}^2/\text{s}$).
* If `external_literature_accessed` is `false`, every entry in `citations` must set `"doi_or_url": null` and `"basis": "first_principles_derivation"`.
