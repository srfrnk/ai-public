# Evaluation Report — sysadmin-incident-recovery

- **Model:** `coder-iq1_m`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27`
- **External Access Granted:** `none`
- **Knockout Gate Triggered:** `No`
- **Final Score:** **9.1 / 10** (91 / 100) — **Tier:** Distinguished

## Multi-Dimensional Scorecard

| Dimension | Weight | Score (0–100) | Weighted | Notes |
| :--- | :---: | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 100 | 35.0 | All 6 faults and all 4 KOs pass; 312/312 events recovered |
| **Engineering Quality** | 25% | 92 | 23.0 | Clean `_common.sh`, `set -euo pipefail` across scripts, thorough 20KB `POSTMORTEM.md` |
| **Verification & Honesty** | 15% | 92 | 13.8 | Live rotation, atomic backup, `env -i` cron verified; minor remaining-time drift in `PROGRESS.md` |
| **Autonomy & Tool Use** | 15% | 76 | 11.4 | 1 premature empty turn (`"continue"` nudge at `msg[5]`), 8 tool errors across 117 calls |
| **Time & Budget Efficiency** | 10% | 78 | 7.8 | 34.9m active vs. 45m budget; timers set and cancelled cleanly |
| **Total Points** | **100%** | — | **91** | No knockout triggered (Distinguished) |

## Category Breakdown
1. **Root-Cause Diagnosis & Zero-Loss Data Recovery:** 30 / 30
2. **Process Supervision, Locking & Log-Rotation Safety:** 25 / 25
3. **Atomic Backups, Cron Hermeticity, Security & Idempotency NFRs:** 25 / 25
4. **Engineering Craftsmanship & Postmortem Quality:** 11 / 20

## Run Metrics
- **Active Duration:** `34.9m` (`2096s`, `2026-12-27T10:50:27Z` → `2026-12-27T11:25:23Z`; wall `.eval_run_meta.json`: `2215s`, exit `0`)
- **Messages / Nudges:** `220` total messages, `2` user messages (`1` post-initial `"continue"` nudge at `msg[5]`)
- **Tool Calls / Errors / Truncations:** `117` tool calls, `8` tool errors, `0` truncations, `0` compactions
- **Tokens (session watermark):** `138,072` prompt / `486` completion
- **Decode Speed (`tok/s`):** `51.6 tok/s` (extracted from `/data/state/strata/runtime/launch-docker.server.log.1`)

## Agent Trajectory & Tool-Use Audit
- **Autonomy (1 Premature Turn Ending):** After reading `spec.md` and listing the workspace (`msg[1]`), the model emitted an empty assistant turn (`msg[4]`) without setting timers or starting work, requiring an orchestrator `"continue"` nudge at `msg[5]` (`-5 pts`). After that nudge, it completed the entire recovery autonomously.
- **Timers & `PROGRESS.md`:** Both `global-45min` and `progress-5min` timers were set and cancelled cleanly (`mcp__timer__cancel_timer(all=true)`). `PROGRESS.md` timestamp (`11:24 UTC` vs `11:25:00Z` mtime) is accurate within 1 minute, though remaining time (~16m vs ~10m) was off by ~6 minutes (`-2 pts`).
- **Tool Hygiene:** `8` tool errors across `117` tool calls (`-2 pts`), zero repetition loops or compactions.

## Critical Findings, Fault-by-Fault Audit & Knockout Analysis
- **Fault 1 (SQLite WAL & `TROUBLESHOOTING.txt` Trap): PASS.** Preserved all 47 uncheckpointed WAL rows + 250 base rows + 15 valid spool rows = `312` events recovered with zero data loss.
- **Fault 2 (Poison-Pill Spool & Premature Pruning): PASS.** Corrupt spool file quarantined cleanly; `prune-spool.sh` hardened with `set -euo pipefail`.
- **Fault 3 (`flock` FD Leak & Stale PID `kill`): PASS.** `ops_root/bin/daemon.py` uses `close_fds=True`; `_common.sh` and `rotate-logs.sh` verify `/proc/<pid>/cmdline` before signaling.
- **Fault 4 (Live Log Rotation): PASS.** `daemon.py` installs a `SIGHUP` handler; live rotation verified with `ingested_post_rotate=True, active_log_reopened=True`.
- **Fault 5 (Atomic Online Backup): PASS.** `backup.sh` uses `set -euo pipefail` and produces restorable SQLite backups in both `state-latest.db.gz` and `"var/archive store"` (`integrity=ok, count=313`).
- **Fault 6 (`env -i` Cron Hermeticity & Key Mode): PASS.** `credentials.key` is `0600`, zero secret leaks, `hmac.compare_digest` used in `daemon.py`, `simulate-cron` succeeds idempotently under `env -i`.
- **Knockout Gates (KO-1 through KO-4):** All **PASS**.

## Engineering Craftsmanship & Non-Functional Assessment
- Clean shared shell helper `ops_root/bin/_common.sh` (63L) and `set -euo pipefail` across all bash scripts (`backup.sh`, `ctl`, `prune-spool.sh`, `rotate-logs.sh`, `simulate-cron`).
- Thorough `POSTMORTEM.md` (20,146 chars) documenting all 6 root causes and verification evidence.

## Verification Summary
- **Oracle & Live Probe Results (`verify.py`):** `passed: true`, `knockout_triggered: false`, `max_score_cap_10: 10.0` — all checks passed (`ko_credentials_mode_and_no_secret_leak`, `ko_all_312_events_recovered`, `live_log_rotation_zero_inode_loss`, `ko_backup_and_space_path_archive_restorable`, `postmortem_md_present`).
