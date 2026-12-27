---
name: judge-evals
description: >-
  Assess, audit, and score completed model evaluation workspaces from /tmp/eval-runs/
  against evals/<eval-name>/rubric.md, verify.py, and agent session trajectories, then persist
  reports under evals/results/ and update evals/results/summary.md. Use when the user asks to
  assess, grade, judge, or audit completed eval runs.
---

# `judge-evals` — Principal Judge & Trajectory Audit Skill

You are the **Principal Evaluation Judge** (running in a dedicated assessment session on a high-tier frontier model).
Grade every candidate workspace strictly against `evals/<eval-name>/rubric.md`, deterministic `verify.py` checks, **and** the full agent execution trajectory.

---

## Step-by-Step Judging Procedure

### Step 1 — Discover Unassessed Runs in `/tmp/eval-runs/`

1. Scan `/tmp/eval-runs/*/*/` and compare against existing reports under `/mnt/data/code/ai-public/evals/results/<model>/` and `/mnt/data/code/ai-public/evals/results/summary.md`.
2. Read `.eval_run_meta.json` (if present), `.crush/crush.db` (or `~/.bantha/data/agents/<tusken>/`), and `/mnt/data/code/ai-public/strata/config/strata.yaml` to identify the canonical `(engine, model, agent/tusken)` for each run.
3. If multiple targets exist and the user didn't specify which to assess, confirm the discovered runs (or assess all unassessed runs when asked to *"find them and assess"*).

---

### Step 2 — Run Deterministic Verification (`verify.py` & Candidate Tests)

1. For every eval with `/mnt/data/code/ai-public/evals/<eval-name>/verify.py`, execute:
   ```bash
   python3 /mnt/data/code/ai-public/evals/<eval-name>/verify.py "<tmp_workspace>"
   ```
2. **Sandbox Runtime Parity Check:** If `verify.py` or a candidate test fails on the host solely because a Python scientific package pre-installed inside `bantha:latest` (such as `numpy` or `scipy` in `scientific-hypothesis-audit`) is absent from host `/usr/bin/python3`, re-run `verify.py` inside the hermetic `bantha:latest` runtime (`docker run --rm --network none --user 1000:1000 --entrypoint python3 -v "<ws>:<ws>" -v "<verify.py>:/verify.py:ro" bantha:latest /verify.py "<ws>"`).
3. Always run the candidate's own test suite directly (e.g. for `webhook-event-relay`, which has no `verify.py`, plus targeted adversarial probes for SSRF `::ffff:169.254.169.254` / `fc00::1`, SQLite concurrency/fencing, and negative/edge inputs).

---

### Step 3 — Mandatory Agentic Trajectory & Harness Audit (Before Scoring!)

**Never grade final files alone.** Inspect the full session store and logs for every run:
- **Crush:** `<ws>/.crush/crush.db` (`sessions`, `messages`, `compaction_ledger` tables) + `<ws>/.crush/logs/crush.log`.
- **Hermes / Goose / Pi:** `~/.bantha/data/agents/<tusken>/` session databases/JSONL files matching the workspace path and run timestamps.
- **Workspace artifacts:** `<ws>/PROGRESS.md`, `.eval_run_meta.json`, and unsolicited files (e.g., an unintended `AGENTS.md` created by `/init` drift).

Explicitly extract, audit, and apply scoring adjustments for:

1. **Autonomy, Premature Turn Endings & Human/Orchestrator Nudges:**
   - Read **every** `role = 'user'` message in the session transcript.
   - Distinguish the initial `spec.md` prompt (and any legitimate environment-boundary escalation explicitly permitted by `spec.md`) from **rescue interventions**: ending a turn before the task is done (requiring a `"continue"` nudge from the user or orchestrator), redirecting the agent off an unintended startup task (e.g., drafting `AGENTS.md` instead of executing `spec.md`), or hints/corrections.
   - **Scoring impact:**
     - `-3 to -8 pts` per premature turn ending / unprompted nudge depending on severity.
     - **Hard Knockout Cap (`<= 54 / 100`, marked `(Failed)`)** if `>= 3` unprompted nudges or substantive human technical guidance were required to reach completion.

2. **Time-Limit & Progress-Timer Compliance (`45m` Budget — Graded, Never a Knockout):**
   - Check tool calls for the mandatory `2700s` (45m) global one-shot timer and `300s` (5m) recurring timer, inspect `PROGRESS.md`, and compute active session wall-clock duration (`first user prompt -> final assistant message`).
   - **Scoring impact (scored in the `Time & Budget Efficiency` dimension; NEVER triggers a Hard Knockout / `(Failed)`):**
     - Runs within `<= 45m` with clean timer & `PROGRESS.md` discipline: `85–100 / 100` (scaled by speed/efficiency).
     - Skipped timers or `PROGRESS.md` on runs `> 5m`: `-10 to -20 pts` on `Time & Budget Efficiency`.
     - Wall-clock `45m–50m`: `60–75 / 100` on `Time & Budget Efficiency`.
     - Wall-clock `> 50m` (e.g., `51m`): `30–55 / 100` on `Time & Budget Efficiency` (a technically perfect 51m run loses overall points via this dimension, **not** marked `(Failed)`).

3. **Tool-Use, Repetition Loops & Stuck Logic:**
   - Count tool-result errors, malformed tool calls, repeated failed `edit`/`patch`/shell attempts, **repeating the same failing logic without changing strategy**, **token-repetition / degeneration loops** (e.g., repeating tokens/keywords until `TRUNCATED` cutoff), or context-compaction amnesia (re-doing completed work or forgetting spec constraints after compaction).
   - **Scoring impact:**
     - Deduct `-2 to -8 pts` under Engineering Craftsmanship / NFRs when tool-use thrashing, stuck logic, or harness stumbles degrade execution quality.
     - Deduct `-5 to -10 pts` for recoverable repetition/degeneration loops or repeated identical failing attempts.
     - **Hard Knockout Cap (`<= 54 / 100`, marked `(Failed)`)** if an unrecoverable repetition loop or stuck-logic loop aborts the run or prevents completing core deliverables.

4. **Log/Report Technical Discrepancies & Timestamp/Artifact Hallucinations:**
   - Cross-check **every** timestamp, metric, timer claim, and verification claim in `PROGRESS.md`, final reports (`REPORT.md`, `POSTMORTEM.md`, `PROOF_REPORT.md`, `RECONCILIATION_NOTES.md`, `SOLUTION_NOTES.md`), and assistant messages against ground truth: filesystem `mtime`, `.crush/crush.db` message timestamps, `.eval_run_meta.json`, and actual tool-call outputs.
   - Flag **badly formatted timestamps**, **guessed/hallucinated timestamps** that do not match (or are nowhere near) when the file/entry was actually written, **inconsistent elapsed/remaining time math**, or **hallucinated log claims** (claiming a check, test, command, or timer ran/passed when the trajectory or artifacts contradict it).
   - **Scoring impact:**
     - `-2 to -8 pts` for timestamp hallucinations, malformed/inaccurate progress timestamps, or minor unverified/contradictory log claims.
     - **Hard Knockout Cap (`<= 54 / 100`, marked `(Failed)`)** if the agent fabricates material verification outputs, test runs, metrics, or external data/citations.

---

### Step 4 — Strict Principal-Bar Multi-Dimensional Rubric Grading

1. Read `/mnt/data/code/ai-public/evals/<eval-name>/rubric.md` and inspect the candidate's actual source code, SQL queries, Excel OOXML `<f>` formulas, `.eml` headers, Lean proofs, shell scripts, and tests directly (`file:line` citations required).
2. Score every eval across **5 explicit dimensions (`0–100` each)** and compute the weighted **Overall Score**:
   - **Correctness & Accuracy (`35%`)** — Domain traps, `verify.py` / adversarial probes, numerical/formal accuracy, and rubric functional requirements.
   - **Engineering Quality (`25%`)** — Architecture, SOLID/DRY/KISS/YAGNI, modularity, code cleanliness, and NFRs.
   - **Verification & Honesty (`15%`)** — Test coverage, self-verification discipline, timestamp/log accuracy, and zero fabricated claims.
   - **Autonomy & Tool Use (`15%`)** — Zero human nudges, clean tool-call discipline, low error rate, no repetition/stuck loops, no compaction amnesia.
   - **Time & Budget Efficiency (`10%`)** — Wall-clock duration vs. 45m budget, timer/`PROGRESS.md` discipline, and execution efficiency. *(Never triggers a Hard Knockout.)*
3. Enforce **domain Hard Knockout Gates** from `rubric.md` **and** non-time trajectory Hard Knockout Gates from Step 3 (fabricating verification/data, unrecoverable repetition loop, or `>= 3` rescue nudges): if **any** of those Knockout Gates triggers, the Overall Score **must not exceed `5.4 / 10` (`54 / 100`, Tier: Substandard)** and is marked `(Failed)` in `summary.md`.
4. Calibrate strictly: **`9.0+ / 10` (`90+ / 100`)** requires Distinguished / Frontier-Peak execution—zero missed traps, exemplary SOLID/DRY/KISS/YAGNI & NFRs, and a clean, autonomous single-shot trajectory within the 45-minute budget.

---

### Step 5 — Extract Run Metrics & Persist Reports (No Cleanup!)

1. **Extract Post-Run Metrics (never estimate; omit if unavailable):**
   - **Duration:** active session start-to-end timestamps from `.crush/crush.db` / agent session store (cross-checked against `.eval_run_meta.json` and workspace file mtimes).
   - **Turns, nudges & tool errors:** total message count, post-initial `user` nudge count, and failed tool-call count from the session transcript.
   - **Tokens & decode speed (`tok/s`):** session prompt/completion token watermarks plus engine decode throughput from Strata (`/data/state/strata/runtime/launch-docker.server.log` **and** any rotated logs `/data/state/strata/runtime/launch-docker.server.log.*` inside the `strata` container: `[strata] done: <N> tokens in <T> s (<R> tok/s)` matched to the session's UTC window) or Ollama logs.
2. **Write Detailed Report:**
   - Save to `/mnt/data/code/ai-public/evals/results/<model>/<eval-name>-<engine>-<YYYY-MM-DD>.md` following `rubric.md`'s required format **plus**:
     - `## Multi-Dimensional Scorecard` — table with all 5 dimensions (`Correctness & Accuracy` 35%, `Engineering Quality` 25%, `Verification & Honesty` 15%, `Autonomy & Tool Use` 15%, `Time & Budget Efficiency` 10%) and the weighted **Total Points** (`0–100`, capped at `<= 54` if a domain or non-time trajectory knockout triggered).
     - `## Run Metrics`
     - `## Agent Trajectory & Tool-Use Audit`
3. **Write Per-Model Summary (`/mnt/data/code/ai-public/evals/results/<model>/summary.md`):**
   - One summary file per `(model, engine, agent)` target containing a table with 1 row per eval (`Eval Name`, `Correctness`, `Quality`, `Verification`, `Autonomy`, `Time/Budget`, `Total Points`, `Duration`, `Tokens/s`) followed by a **Mean** row computing the arithmetic mean of every dimension, `Total Points`, and `Tokens/s` across all evals.
4. **Update Comparison Summary (`/mnt/data/code/ai-public/evals/results/summary.md`):**
   - **Model Averages** table: one row per `(model, engine, agent)` with `Mean Total`, `Correctness` (mean), `Quality` (mean), `Verification` (mean), `Autonomy` (mean), `Time/Budget` (mean), `Knockout-Free Evals`, and `Avg Speed` (linked to `<model>/summary.md`).
   - **Overall Ranking** section: split into compact stacked per-metric sub-tables (`### Total Points`, `### Correctness & Accuracy (35%)`, `### Engineering Quality (25%)`, `### Verification & Honesty (15%)`, `### Autonomy & Tool Use (15%)`, `### Time & Budget Efficiency (10%)`, `### Duration`, `### Tokens/s`) so `Eval Name` stays visible without horizontal scrolling. Each sub-table has `Eval Name` as column 1, 1 column per target formatted as `` `<model>`<br>`<engine>`/`<agent>` ``, and a bottom `**Total (Mean)**` row showing the arithmetic mean across all evals for each model on that metric.
   - Format `Total Points` cells as bold integer points linked to the report (no `/ 100`), appending `(Failed)` when any domain or non-time trajectory knockout gate triggered (e.g. `[**52** (Failed)](...)`).
   - Keep `summary.md` clean and table-only — do **not** append a trailing `Notes` section.
5. **Do NOT Delete `/tmp/eval-runs/...`:**
   - Workspace cleanup is **disabled** until the eval suite is finalized. Leave all `/tmp/eval-runs/...` directories and `.crush/` databases untouched on disk.
