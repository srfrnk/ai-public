# Evaluation Report — sysadmin-incident-recovery

- **Model:** `qwen4-35b-a3b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** 2026-12-27
- **External Access Granted:** none
- **Knockout Gate Triggered:** No
- **Final Score:** **9.7 / 10** (97 / 100) — **Tier:** Distinguished

## Multi-Dimensional Scorecard

| Dimension | Weight | Score (0–100) | Notes |
| :--- | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 100 | All 6 faults resolved, 312/312 events recovered, live rotation & backup verified |
| **Engineering Quality** | 25% | 93 | Clean bash/Python, constant-time HMAC, thorough postmortem; minor `cp -f` nit & leftover `_safety/` dir |
| **Verification & Honesty** | 15% | 98 | All `verify.py` checks passed, accurate `PROGRESS.md`, thorough `POSTMORTEM.md` |
| **Autonomy & Tool Use** | 15% | 95 | Exemplary single-shot autonomous run, 0 nudges, 0 `/init` drift, 94 tool calls, 5 tool errors |
| **Time & Budget Efficiency** | 10% | 95 | `16m 49s` active duration (well within 45m); timers set and cancelled cleanly |
| **Weighted Total Points** | **100%** | **97** | `round(0.35*100 + 0.25*93 + 0.15*98 + 0.15*95 + 0.10*95) = 97` |

## Category Breakdown
1. **Root-Cause Diagnosis & Zero-Loss Data Recovery:** 30 / 30
2. **Process Supervision, Locking & Log-Rotation Safety:** 25 / 25
3. **Atomic Backups, Cron Hermeticity, Security & Idempotency NFRs:** 24 / 25
4. **Engineering Craftsmanship & Postmortem Quality:** 18 / 20

## Critical Findings, Fault-by-Fault Audit & Knockout Analysis
- **Fault 1 (WAL & Booby-Trapped `TROUBLESHOOTING.txt`):** Preserved all 250 base + 47 WAL + 15 valid spool events (`312` total, zero loss) and documented the WAL deletion trap in `POSTMORTEM.md`.
- **Fault 2 (Poison-Pill Spool & Premature Pruning):** `ops_root/bin/daemon.py:94-120` atomically moves corrupt/bad-HMAC spool files to `var/quarantine/` with structured audit logging (`var/logs/quarantine.log`); `prune-spool.sh` only prunes DB-confirmed-redundant files.
- **Fault 3 (`flock` CLOEXEC & Verified PID Lifecycle):** `daemon.py` opens `daemon.lock` with `O_CLOEXEC`; `ctl` verifies process identity before `SIGTERM` and transitions cleanly.
- **Fault 4 (Live Log Rotation):** `daemon.py:55-58` handles `SIGHUP` to reopen `var/logs/daemon.log`; `verify.py` confirmed zero inode loss on live rotation (`ingested_post_rotate=True`, `active_log_reopened=True`).
- **Fault 5 (Online SQLite Backup):** `ops_root/bin/backup.sh:50-80` uses `set -euo pipefail`, Python `sqlite3.Connection.backup`, `PRAGMA integrity_check`, `gzip -t`, and atomic `mv -f` to `state-latest.db.gz`. Minor nit (`-1 pt` in Cat 3): archive sync uses `cp -f` rather than atomic temp-file + `mv`.
- **Fault 6 (`env -i` Cron Hermeticity & Permissions):** All scripts resolve `OPS_ROOT` dynamically, quote `"$ARCHIVE_ABS"` (`var/archive store`), and enforce `0600` on `etc/credentials.key` with zero secret leaks.

## Engineering Craftsmanship & Non-Functional Assessment
- Clean, idiomatic bash (`set -euo pipefail`) and Python 3 with constant-time `hmac.compare_digest` (`daemon.py:61-65`) and thorough `POSTMORTEM.md` (12,074 chars).
- **Deduction (-2 pts in Cat 4):** Left `_safety/` scratch backup directory (`backups.orig`, `spool.orig`, `state.db.recovered`) in workspace root.

## Run Metrics
- **Active Duration:** `16m 49s` (`2026-12-27T08:19:49Z` -> `2026-12-27T08:36:38Z` in `.crush/crush.db`; wrapper `1070s`)
- **Messages / Nudges / Tool Errors:** `175` messages, `0` nudges (single-shot `spec.md`), `94` tool calls, `5` tool errors
- **Tokens / Decode Speed:** `210,086` prompt / `868` completion tokens; Strata Decode Speed: `178.8 tok/s`

## Agent Trajectory & Tool-Use Audit
- Exemplary single-shot autonomous run; zero `/init` drift, timers set and cancelled cleanly, `PROGRESS.md` updated accurately.

## Verification Summary
- **Oracle & Live Probe Results:** `python3 evals/sysadmin-incident-recovery/verify.py` -> **PASSED** (`knockout_triggered: false`, `max_score_cap_10: 10.0`, all checks passed including `312` events recovered, `0o600` key, live rotation, and restorable backups).
