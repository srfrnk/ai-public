# AGENTS.md — Model Evals Guidelines

Guidelines for preparing, judging, and recording evaluations under `evals/`.

## Layout

```text
evals/
├── AGENTS.md                         # Guidelines for preparing, judging, and recording evals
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

Never commit candidate outputs, temporary databases, virtual environments, or scratch files under `evals/`. Only the Judge's persisted assessment reports (`evals/results/<model>/...`) and `evals/results/summary.md` belong in git.

## Evaluation Workflow

1. **Check Coverage & Ask First:**
   - Compare available evals under `evals/` and configured engines/models/agents (e.g., `strata`, `ollama`, and `bantha` tuskens) against `evals/results/summary.md` and `evals/results/<model>/`.
   - Report which `(engine, agent, model, eval)` combinations have already been evaluated and which are missing, then **ask the user** whether to run only missing combinations or re-run specific existing ones.
2. **Prepare an Isolated `/tmp` Workspace:**
   - Create a fresh empty directory under `/tmp` (e.g., `/tmp/eval-runs/<eval-name>/<engine>-<model>-<timestamp>/`).
   - Copy `evals/<eval-name>/spec.md` into that directory.
   - If `evals/<eval-name>/seed.py` exists, run `python3 evals/<eval-name>/seed.py <tmp_workspace>` to generate the starting files.
   - **Never** copy `rubric.md` or `verify.py` into the candidate workspace.
3. **Candidate Execution (Inside `bantha`):**
   - Candidate agents run isolated inside a `bantha` tusken mounted to the `/tmp` workspace.
   - Task specs do not assume sandbox constraints. Tell the candidate agent that if a sandbox restriction (network, missing package, permissions) blocks a step it considers necessary, it should explicitly ask the user for assistance/access (or fall back to local tools/seeded data and document the boundary)—never fabricate external citations, data, or test runs.
4. **Judge Assessment (`rubric.md` + `verify.py`):**
   - If `evals/<eval-name>/verify.py` exists, run `python3 evals/<eval-name>/verify.py <tmp_workspace>` from the host to obtain deterministic pass/fail and knockout-gate checks.
   - Grade the workspace strictly using `evals/<eval-name>/rubric.md`: inspect the actual source code/files, run the candidate's tests directly, enforce knockout score caps (`<= 5.4 / 10` when any critical invariant fails), and apply Principal-level design principles (SOLID, DRY, KISS, YAGNI) and non-functional requirements (atomicity, idempotency, determinism, security, observability, error handling).
   - Calibrate strictly: a `9.0+ / 10` (`90+ / 100`) requires Distinguished / Principal-human or peak-frontier execution with zero missed logical traps and exemplary engineering craftsmanship.
5. **Persist Results & Clean Up:**
   - Save the detailed report to `evals/results/<model>/<eval-name>-<engine>-<YYYY-MM-DD>.md` (or `<eval-name>.md` for a single baseline run), recording model, engine, agent/tusken, date, any granted external access, score (`X.X / 10` and `XX / 100`), and tier.
   - Add/update the row in `evals/results/summary.md` sorted by score.
   - Discard the `/tmp/eval-runs/...` workspace once grading is saved.
