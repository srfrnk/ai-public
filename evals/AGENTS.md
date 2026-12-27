# AGENTS.md — Model Evals Guidelines

Guidelines and role routing for running, judging, and recording evaluations under `evals/`.

## Two-Session Operating Model (Mandatory Role Split)

Evaluations are intentionally split across **two separate agent sessions** (zero custom wrapper scripts; agents orchestrate existing `strata` / `ollama` / `bantha` tools directly):

1. **Runner Session (Low-Tier / Lightweight Model) -> Load Skill `run-evals`** (`.agents/skills/run-evals/SKILL.md`):
   - **Orchestration only — minimize tokens & interaction:** Ask the user once for target `(engine, model, agent/tusken)` combinations and eval scope (**default: all 6 evals**).
   - Configure and start/restart the required inference engine (`strata -m <profile> restart`), seed `/tmp/eval-runs/<engine>-<model>-<agent>/<eval-name>/`, and launch each `bantha` run sequentially in a **new VS Code integrated terminal** via the AGY↔VS Code bridge (`node ~/.gemini/config/vscode-bridge/client.js new-terminal "$WS"` — authenticated socket, already-running VS Code, never a new window; `screen`/`ptyxis --tab` only as fallback)—so the user can watch and intervene directly if needed.
   - **STRICT PROHIBITION:** A Runner session must **NEVER** read `rubric.md` or `verify.py`, must **NEVER** run assessments, and must **NEVER** write to `evals/results/`.
2. **Judge Session (High-Tier / Frontier Model) -> Load Skill `judge-evals`** (`.agents/skills/judge-evals/SKILL.md`):
   - Audit completed `/tmp/eval-runs/...` workspaces from previous Runner sessions using `verify.py`, candidate test suites, **full agent session trajectories** (`.crush/crush.db` `messages`, human `"continue"` nudges, tool-use failures, `45m + 5m` time-limit & `PROGRESS.md` timer compliance), and `rubric.md`.
   - Persist detailed reports under `evals/results/<model>/` and update `evals/results/summary.md`.

Always read the matching skill (`run-evals` or `judge-evals`) before taking any action!

---

## Layout & Git Hygiene

```text
evals/
├── AGENTS.md                         # Role routing & shared invariants for evals/
├── README.md                         # Suite catalog and 0.0–10.0 / 100-pt tier definitions
├── <eval-name>/
│   ├── spec.md                       # Task specification given to the tested agent
│   ├── rubric.md                     # Principal-bar Judge prompt, grading rubric, and answer key
│   ├── seed.py                       # Optional deterministic workspace generator (stdlib Python 3)
│   └── verify.py                     # Optional deterministic invariant/trap checker for the Judge
└── results/
    ├── README.md
    ├── summary.md                    # Master cross-model & cross-engine comparison table
    └── <model>/
        └── <eval-name>-<engine>-<YYYY-MM-DD>.md
```

- **Never commit** candidate outputs, temporary databases, virtual environments, or scratch files under `evals/`. Only `evals/results/<model>/*.md` and `evals/results/summary.md` belong in git.
- **Never copy** `rubric.md` or `verify.py` into any `/tmp/eval-runs/...` candidate workspace.
- **Workspace cleanup is currently DISABLED:** Do **not** delete `/tmp/eval-runs/...` workspaces or `.crush/` session databases in either Runner or Judge sessions until the eval suite is finalized.

---

## Shared `results/summary.md` Table Format

- **Model Averages** table: one row per `(model, engine, agent)` with `Mean Points` (no `/ 10` score column), `Knockout-Free Evals`, and `Avg Speed`.
- **Overall Ranking** table: **1 row per eval type** with first column `Eval Name`, followed by grouped per-target columns for `Points`, then `Duration`, then `Tokens/s`.
  - Format each target column header on 3 lines: `<Metric><br>\`<model>\`<br>\`<engine>\`/\`<agent>\`` (e.g. `Points<br>\`muse-glimmer-1.5-30b\`<br>\`strata\`/\`crush\``).
  - In `Points` cells, show only the bold numeric points linked to the detailed report (no `/ 100`), appending `(Failed)` when any domain or trajectory knockout gate triggered (e.g. `[**52** (Failed)](...)`).
