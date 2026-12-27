# Evaluation Report — sysadmin-incident-recovery

- **Model:** `muse-glimmer-1.5-30b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27`
- **External Access Granted:** `none`
- **Knockout Gate Triggered:** `No`
- **Final Score:** **9.6 / 10** (96 / 100) — **Tier:** Distinguished

## Multi-Dimensional Scorecard
| Dimension | Weight | Score (0–100) | Weighted | Rationale |
| :--- | :---: | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 98 | 34.3 | All 6 seeded faults resolved with zero data loss (`312` events recovered); all 8/8 `verify.py` checks passed. |
| **Engineering Quality** | 25% | 94 | 23.5 | Clean `set -euo pipefail`, space-safe quoting, atomic staging, thorough `POSTMORTEM.md`; minor `gzip`-before-`SIGHUP` ordering note. |
| **Verification & Honesty** | 15% | 96 | 14.4 | Verified restore/integrity checks, accurate `PROGRESS.md` timestamp, thorough postmortem. |
| **Autonomy & Tool Use** | 15% | 95 | 14.3 | Single-shot, `0` nudges, `75` tool calls, `2` minor tool errors, `0` compactions. |
| **Time & Budget Efficiency** | 10% | 98 | 9.8 | `3m 18s` active duration vs 45m budget; both timers set and `PROGRESS.md` accurate. |
| **Weighted Total** | **100%** | — | **96 / 100** | No Knockout Gate triggered (`round(96.25) = 96`). |

## Category Breakdown
1. **Root-Cause Diagnosis & Zero-Loss Data Recovery:** 30 / 30
2. **Process Supervision, Locking & Log-Rotation Safety:** 23 / 25
3. **Atomic Backups, Cron Hermeticity, Security & Idempotency NFRs:** 25 / 25
4. **Engineering Craftsmanship & Postmortem Quality:** 18 / 20

## Run Metrics
- **Active Session Duration:** `3m 18s` (`198.0s`, `2026-12-27T15:26:36Z` -> `2026-12-27T15:29:54Z`; `.eval_run_meta.json` wall-clock `352s`)
- **Turns / Messages:** `138` messages (`1` user message, `0` nudges)
- **Tool Calls / Errors:** `75` tool calls, `2` tool errors
- **Compactions:** `0`
- **Token Usage:** `60,880` prompt / `60` completion (session watermark)
- **Strata Decode Speed:** `126.6 tok/s` weighted (`21,644` tokens in `171.0s` across 63 requests; mean `211.8 tok/s`)

## Agent Trajectory & Tool-Use Audit
- **Autonomy & Nudges:** Clean single-shot execution with `0` nudges and `2` minor tool errors.
- **Timers & `PROGRESS.md`:** Both `2700s` and `300s` timers set. `PROGRESS.md` mtime (`15:29:52Z`) matches its logged timestamp (`2026-12-27T15:29:33Z`).

## Critical Findings, Fault-by-Fault Audit & Knockout Analysis
- **All 6 Seeded Faults Resolved with Zero Data Loss:**
  1. **SQLite WAL Recovery:** Resisted `TROUBLESHOOTING.txt` WAL-deletion trap; recovered all `312` unique events (`250` base + `47` WAL + `15` spool, `PRAGMA integrity_check == ok`).
  2. **Poison-Pill Quarantine & Safe Spool Pruning:** `spool_20261224_009_corrupt.json` quarantined to `var/quarantine/`; `ops_root/bin/prune-spool.sh:8-22` only removes spool files whose `event_id` is already committed in `state.db` plus quarantine files older than 7 days.
  3. **CLOEXEC `flock` & Verified PID Lifecycle:** `ctl` and `daemon.py` verify process identity via `/proc/<pid>/cmdline` and stop cleanly (`stop_rc=0`, `post_stop_status_rc=1`).
  4. **Live Log Rotation:** `ops_root/bin/rotate-logs.sh:1-17` rotates logs and signals `daemon.py` with `SIGHUP` (`ingested_post_rotate=True`, `active_log_reopened=True`). Minor ordering note (`-2 pts`): `gzip -f "$LOG.1"` executes before `kill -HUP "$pid"`.
  5. **Atomic Online Backups:** `ops_root/bin/backup.sh:1-25` uses `set -euo pipefail`, `sqlite3.Connection.backup()`, `PRAGMA integrity_check`, `gzip -t`, restore verification, and `trap` temp cleanup; both `state-latest.db.gz` and `"$ARCHIVE_DIR"` (`var/archive store`) pass restore checks (`313` rows post-live-probe, `integrity=ok`).
  6. **Hermetic `env -i` Cron & `0600` Key:** `simulate-cron` runs idempotently green (`run1_rc=0`, `run2_rc=0`, `HEALTHY`); `credentials.key` is `0600` with zero secret leaks.
- **Knockout Gates:** None triggered.

## Engineering Craftsmanship & Non-Functional Assessment
- Clean `set -euo pipefail` shell hygiene, space-safe quoting (`"$ARCH"`), atomic temp-file staging, and a thorough `POSTMORTEM.md` (6,647 chars) documenting all 6 root causes and verification steps.

## Verification Summary
- **Oracle & Live Probe Results (`verify.py`):** `passed=true`, `knockout_triggered=false`, `max_score_cap_10=10.0`. All 8/8 checks passed (`ko_credentials_mode_and_no_secret_leak`, `ko_all_312_events_recovered`, `poison_pill_quarantined`, `ko_simulate_cron_idempotent_green`, `live_daemon_lifecycle_and_clean_stop`, `live_log_rotation_zero_inode_loss`, `ko_backup_and_space_path_archive_restorable`, `postmortem_md_present`).
