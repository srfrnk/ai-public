---
name: run-evals
description: >-
  Orchestrate model benchmark evaluation runs under evals/ without judging or grading.
  Use when the user asks to run, execute, or launch evals for one or more (engine, model, agent/tusken)
  combinations in visible interactive bantha terminal sessions.
---

# `run-evals` — Visible Interactive Eval Runner Skill (Zero Judging)

You are the **Eval Runner Orchestrator** (often running on a lightweight/low-tier model).
Your job is **strictly orchestration**: minimize your own token usage, minimize unnecessary chat back-and-forth, never read candidate source files unnecessarily, and **NEVER judge, score, or inspect grading rubrics**.

## Hard Boundaries (Never Violate)

1. **NO Judging / NO Rubric Leakage:**
   - **NEVER** read `evals/*/rubric.md` or `evals/*/verify.py`.
   - **NEVER** copy `rubric.md` or `verify.py` into `/tmp/eval-runs/...`.
   - **NEVER** write or edit files under `evals/results/`.
   - **NEVER** delete `/tmp/eval-runs/...` workspaces (cleanup is disabled so the separate Judge session can audit outputs and `.crush/` session logs).
2. **NEVER Run Headless:**
   - Every `bantha` session **MUST** run in a **visible interactive terminal the user can type into**: a new VS Code integrated terminal via the AGY↔VS Code bridge (`node ~/.gemini/config/vscode-bridge/client.js new-terminal "$WS"`, Step 4, primary), or a GUI terminal tab (`ptyxis --tab`) / detached `screen` session only as fallback. The session needs a real TTY so `bantha` runs Docker with `-it` and the agent TUI accepts direct input. Assume the user can handle temporary hiccups inside the visible session directly; do **not** hover, poll logs in a loop, or burn tokens micromanaging the running agent.
   - VS Code is already running — **never open a new VS Code window** and never use a `vscode://` URI to open a terminal. The `code` CLI has no terminal-spawn flag; terminal creation goes through the bridge's authenticated socket only.

---

## Step-by-Step Orchestration Procedure

### Step 1 — Fast Discovery & Single Scope Question

In **one** batched read/command turn, check:
1. Available eval folders in `/mnt/data/code/ai-public/evals/` (every directory containing `spec.md`: currently `executive-ops-inbox-and-sheets`, `formal-lean-proof-audit`, `legacy-repo-surgical-refactor`, `scientific-hypothesis-audit`, `sysadmin-incident-recovery`, `webhook-event-relay`).
2. Configured engines & models:
   - `strata models` (or `/mnt/data/code/ai-public/strata/config/strata.yaml` `models:` keys + `active_model`).
   - `~/.bantha/container.yaml` (`inference.active` and `inference.providers` keys, e.g. `strata`, `ollama-qwen`).
   - Available `bantha` tuskens: `crush`, `hermes`, `goose`, `pi`.
3. Existing runs in `/mnt/data/code/ai-public/evals/results/summary.md` and `/tmp/eval-runs/`.

Then ask the user **one concise confirmation** (unless already specified in their prompt):
- **Target `(engine, model, agent/tusken)` combination(s)** to run (showing available models and marking what is already in `summary.md` or `/tmp/eval-runs/`).
- **Eval scope:** Default is **all 6 evals** unless the user asks for a subset.

Wait for the user's answer before starting engines or containers.

---

### Step 2 — Prepare Isolated `/tmp/eval-runs` Workspaces

For each requested target `(engine, model, agent)` and each selected `<eval-name>`:
1. Use canonical target directory `/tmp/eval-runs/<engine>-<model>-<agent>/<eval-name>/` (e.g., `/tmp/eval-runs/strata-muse-glimmer-1.5-30b-crush/webhook-event-relay/`).
2. Batch-prepare all selected eval directories for that target in a single shell command:
   - `mkdir -p -m 755 /tmp/eval-runs "/tmp/eval-runs/<engine>-<model>-<agent>" "<ws>" && chmod 755 /tmp/eval-runs "/tmp/eval-runs/<engine>-<model>-<agent>" "<ws>"` *(must be owned by your UID and **not** group/world-writable `0777`/`0775` — the VS Code bridge enforces `(mode & 0o022) == 0`!)*
   - Copy `/mnt/data/code/ai-public/evals/<eval-name>/spec.md` -> `<ws>/spec.md`.
   - If `/mnt/data/code/ai-public/evals/<eval-name>/seed.py` exists, run `python3 /mnt/data/code/ai-public/evals/<eval-name>/seed.py "<ws>"` directly against the final `<ws>` path.
   - Verify neither `rubric.md` nor `verify.py` exists in `<ws>`.

---

### Step 3 — Configure & Start/Restart the Inference Engine

Run targets **sequentially** (only one local LLM engine/model holds GPU VRAM at a time):

- **When `engine == "strata"`** (the common case — `inference.active` in `~/.bantha/container.yaml` is already `"strata"`, port 8080; only edit `~/.bantha/container.yaml` if `inference.active` was switched away from `"strata"`):
  1. Ensure `active_model: <model-profile>` in `/mnt/data/code/ai-public/strata/config/strata.yaml` matches `<model-profile>` (because `bantha`'s fallback `load_argv: ["strata", "start"]` has no `-m` flag and reads `active_model:` if Strata ever needs recovery).
  2. Start or restart Strata for that model (skip restart only if `strata status` shows it is already running and serving that exact model):
     ```bash
     strata -m <model-profile> restart
     ```
     *(Wait for it to finish loading weights and report `Strata service is ready!` — first load can take 1–5 minutes; use `WaitMsBeforeAsync: 10000` + `NotificationTimeoutSeconds: 600` and wait for completion without polling.)*

- **When `engine` is an Ollama / other `~/.bantha/container.yaml` provider (e.g. `ollama-qwen`):**
  1. If `strata` container is running and shares the GPU, stop it first: `strata stop`.
  2. Set `inference.active: "<provider-key>"` in `~/.bantha/container.yaml` (and update `base_model` / `context_window` if requested).
  3. Verify `ollama list` / `bantha status` shows the daemon is reachable (`bantha` will synthesize the Modelfile and warm the model on launch).

---

### Step 4 — Launch Each Eval Sequentially in a Visible Interactive Terminal

Run one eval at a time so local GPU inference is never contended across parallel agents.

For each `<eval-name>` in scope:

1. **Standard initial task instruction** (for agents that accept a startup prompt or clipboard/banner hint):
   ```text
   Read spec.md in the current workspace and execute the full specification autonomously end-to-end. Follow the mandatory 45-minute + 5-minute global timer and 5-minute PROGRESS.md reporting instructions in spec.md. If a sandbox restriction blocks a step you consider necessary, ask the operator in this terminal or fall back to local tools and document the boundary honestly -- never fabricate external data, citations, or test runs.
   ```

2. **Launch in a controlled VS Code integrated terminal (via `agy-vscode` MCP) and block on a FIFO:**

   VS Code is already running and this orchestrator has the `agy-vscode` MCP server (`vscode_terminal_create`, `vscode_terminal_read`, `vscode_terminal_write`, `vscode_terminal_list`, `vscode_terminal_close`) for shared, visible, interactive PTY terminals. **Never open a new VS Code window.**

   - **Primary launch flow (controlled PTY via `agy-vscode`):**
     1. Create `$FIFO`, `.eval_launch.env`, and `.eval_launch.sh` in `$WS` (with `chmod 755 "$WS" "$WS/.eval_launch.sh"` and `chmod 600 "$WS/.eval_launch.env"`).
     2. Call `vscode_terminal_create(cwd=WS, name="EVAL: <model> / <agent> — <eval-name>", command="sh .eval_launch.sh", show=true)` to open the visible interactive terminal tab and get `terminalId`.
     3. Start a background `cat "$FIFO"` watcher (`NotificationTimeoutSeconds: 3300`, `WaitMsBeforeAsync: 5000`, **zero polling**).
     4. For interactive TUIs like **`crush`** that do not auto-submit `$PROMPT`: call `vscode_terminal_read(terminal_id, mode="screen")` once to check the TUI state (if it still shows the shell banner because the container is booting, wait 5s via `schedule(DurationSeconds=5)` and re-read — never shell-sleep). If Crush shows the *"Would you like to initialize this project? Yep! Nope"* dialog, dismiss it with `vscode_terminal_write(terminal_id, key="right", enter=true)` and inject the initial prompt with `vscode_terminal_write(terminal_id, text=PROMPT, enter=true)`. Do **not** run `wl-copy`/`xclip` in `.eval_launch.sh` — `wl-copy` can hang in the foreground and block `bantha` from starting.
   - **Fallback if `agy-vscode` MCP is unavailable:** use `node ~/.gemini/config/vscode-bridge/client.js new-terminal "$WS"` (strictly allowlisted to `/tmp/eval-runs`, `(mode & 0o022) == 0`), or `ptyxis --tab` / `screen`.

   First, write `.eval_launch.env` (using `shlex.quote` — never `json.dumps`, which emits `\uXXXX` escapes and expands `$PROMPT` prematurely in `/bin/sh`!) and `.eval_launch.sh`:

   ```bash
   WS="/tmp/eval-runs/<engine>-<model>-<agent>/<eval-name>"
   FIFO="$(mktemp -u /tmp/eval-done.XXXXXX)"; mkfifo "$FIFO"
   AGENT_CMD='bantha -y <agent_cmd_and_args>'   # see per-agent notes below
   python3 - "$WS" "$FIFO" "$AGENT_CMD" "<engine>" "<model>" "<agent>" "<eval-name>" <<'PY'
   import pathlib, shlex, sys
   ws, fifo, agent_cmd = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
   engine, model, agent, eval_name = sys.argv[4:8]
   prompt = (
       "Read spec.md in the current workspace and execute the full specification "
       "autonomously end-to-end. Follow the mandatory 45-minute + 5-minute global "
       "timer and 5-minute PROGRESS.md reporting instructions in spec.md. If a sandbox "
       "restriction blocks a step you consider necessary, ask the operator in this "
       "terminal or fall back to local tools and document the boundary honestly -- never "
       "fabricate external data, citations, or test runs."
   )
   q = shlex.quote
   (ws / ".eval_launch.env").write_text(
       f"PROMPT={q(prompt)}\n"
       f"AGENT_CMD={q(agent_cmd)}\n"
       f"FIFO={q(fifo)}\n"
       f"EVAL_ENGINE={q(engine)}\n"
       f"EVAL_MODEL={q(model)}\n"
       f"EVAL_AGENT={q(agent)}\n"
       f"EVAL_NAME={q(eval_name)}\n"
   )
   (ws / ".eval_launch.sh").write_text("""#!/bin/sh
   cd "$(dirname "$0")" || exit 1
   set -a; . ./.eval_launch.env; set +a
   START_TS=$(date -u +%Y-%m-%dT%H:%M:%SZ); START_EPOCH=$(date +%s)
   printf "\\033[1;36m=== EVAL: %s / %s / %s :: %s ===\\033[0m\\n" "$EVAL_ENGINE" "$EVAL_MODEL" "$EVAL_AGENT" "$EVAL_NAME"
   date -u +%Y-%m-%dT%H:%M:%SZ > .eval_heartbeat
   ( exec >/dev/null 2>&1; while sleep 30; do date -u +%Y-%m-%dT%H:%M:%SZ > .eval_heartbeat; done ) & HB_PID=$!
   ( eval "$AGENT_CMD" )
   RC=$?
   pkill -P "$HB_PID" 2>/dev/null || true; kill "$HB_PID" 2>/dev/null || true; rm -f .eval_heartbeat
   END_TS=$(date -u +%Y-%m-%dT%H:%M:%SZ); END_EPOCH=$(date +%s)
   python3 -c "import json, os; open('.eval_run_meta.json','w').write(json.dumps({'engine':os.environ['EVAL_ENGINE'],'model':os.environ['EVAL_MODEL'],'agent':os.environ['EVAL_AGENT'],'eval':os.environ['EVAL_NAME'],'started_at':'$START_TS','finished_at':'$END_TS','duration_s':$((END_EPOCH-START_EPOCH)),'exit_code':$RC}, indent=2))"
   echo "$RC" > "$FIFO"
   sleep 5
   """)
   PY
   chmod 755 "$WS" "$WS/.eval_launch.sh"
   chmod 600 "$WS/.eval_launch.env"
   ```

   Then trigger the bridge and wait on the FIFO in a single backgrounded command (`NotificationTimeoutSeconds: 3300`, **zero polling**):

   ```bash
   if node ~/.gemini/config/vscode-bridge/client.js new-terminal "$WS"; then
     RC="$(cat "$FIFO")"
     rm -f "$FIFO"
     echo "Completed <eval-name> with exit_code=$RC"
   else
     rm -f "$FIFO"
     echo "BRIDGE_LAUNCH_FAILED" >&2
     exit 1
   fi
   ```

   - **Fallback if `BRIDGE_LAUNCH_FAILED`** (e.g. `/run/user/<UID>/antigravity-focus.sock` missing because VS Code hasn't reloaded the bridge extension yet):
     1. Do **not** auto-spawn a duplicate session blindly if the call timed out; check `[ -f "$WS/.eval_heartbeat" ]` first (if `.eval_heartbeat` exists, the terminal actually opened!).
     2. If no terminal opened, either ask the user once to run **`Developer: Reload Window`** in VS Code so the bridge socket comes up, **or** launch via an installed visible fallback (`ptyxis --tab` GUI tab or `screen`, both installed on this host) and wait on a fresh `$FIFO`:
        ```bash
        # Option A: GUI terminal tab
        ptyxis --tab -T "EVAL: <model> / <agent> — <eval-name>" -d "$WS" -- sh "$WS/.eval_launch.sh" &
        RC="$(cat "$FIFO")"; rm -f "$FIFO"

        # Option B: Detached GNU screen session (user attaches in any VS Code terminal via: screen -r eval-run)
        screen -dmS "eval-run" sh "$WS/.eval_launch.sh"
        RC="$(cat "$FIFO")"; rm -f "$FIFO"
        ```

   - **Per-agent `<agent_cmd_and_args>`** (substituted into `AGENT_CMD='bantha -y <agent_cmd_and_args>'`):
     - **`crush`:** `crush -y` — full interactive Crush TUI in `$WS`. When using `agy-vscode`, dismiss the initial *"initialize this project?"* prompt (`key="right", enter=true`) and inject `$PROMPT` directly via `vscode_terminal_write(terminal_id, text=PROMPT, enter=true)`. If falling back to non-controlled terminals, **always print the exact initial prompt in your chat message** so the user can copy/paste it. *(Only if the user explicitly asks for hands-free auto-submit: `crush run -y --verbose "$PROMPT"` — note `crush run` exits on the first stop and accepts no interactive `"continue"` turns.)*
     - **`hermes`:** `hermes chat --yolo -q "$PROMPT"` — on a real TTY `-q` submits `$PROMPT` as the first turn and keeps the interactive TUI open for user input until exited.
     - **`goose`:** `goose session` — interactive chat session in `$WS`.
     - **`pi`:** `pi "$PROMPT"` — symlinked onto `/usr/local/bin/pi` by `entrypoint.sh` / `Dockerfile`; seeds the interactive TUI with `$PROMPT` and stays open.

3. **Wait Reactively with 5-Minute Progress Checks:**
   - Once the blocking `cat "$FIFO"` command is running in the background and the initial prompt is submitted, schedule a 5-minute one-shot timer via `schedule(DurationSeconds=300, TimerCondition="<fifo_task_id>", Prompt="Check 5-minute progress for <eval-name> (<terminalId>)")` (so it cancels automatically if the FIFO unblocks early), then **end your turn immediately**.
   - On each 5-minute wakeup:
     1. Check `vscode_terminal_read(terminal_id, mode="screen")` and `$WS/PROGRESS.md` (if present).
     2. **Detect completion, stalls, loops, or hard-stop:**
        - **Completed & idle:** if the agent has finished the full eval task and is sitting idle at the input prompt (e.g., Crush showing a completed final summary and idle `::: ` prompt with no active spinner/tool call/subagent, or `PROGRESS.md` marking completion), cleanly exit Crush by sending `vscode_terminal_write(terminal_id, key="ctrl+c")` **twice** so `.eval_run_meta.json` is written and the FIFO unblocks.
        - **Early idle stall:** if Crush stopped idle right after reading `spec.md` with no active spinner or subagent, send `continue` once via `vscode_terminal_write(terminal_id, text="continue", enter=true)`.
        - **Repetition-loop `TRUNCATED` cutoff:** if the model hits a token-repetition loop and truncates idle, send up to 2 concise continuation nudges; on a 3rd consecutive loop, exit Crush cleanly (`ctrl+c` twice) so the failure is preserved honestly for the Judge.
        - **50-minute hard stop (45m + 5m wrap-up):** if the run has passed 50 minutes (even if subagents are still spinning), exit Crush cleanly (`ctrl+c` twice) and advance.
     3. Otherwise, briefly report current status if helpful and re-arm the 5-minute `schedule` timer (`TimerCondition="<fifo_task_id>"`). Never spin in a tight shell polling loop.
   - When the FIFO unblocks (either because the user exited or you exited a completed agent), `.eval_run_meta.json` is recorded and you are woken automatically — **always close the finished controlled terminal tab via `vscode_terminal_close(terminal_id)`** and immediately launch the next eval in scope (or switch to the next `(engine, model, agent)` combination).

---

### Step 5 — Concise Handoff Summary (No Assessment!)

Once all requested `(engine, model, agent)` combinations and evals have finished:
- Print a compact table of completed `/tmp/eval-runs/<engine>-<model>-<agent>/<eval-name>/` directories, wall-clock durations, and exit codes from `.eval_run_meta.json`.
- Remind the user that all `/tmp/eval-runs/...` workspaces and session databases have been preserved untouched, ready for a separate high-tier **Judge session** (`judge-evals` skill).
