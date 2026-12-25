#!/usr/bin/env python3
"""Deterministic workspace seeder for sysadmin-incident-recovery (pure Python 3 stdlib)."""

from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import os
import shutil
import sqlite3
import stat
import sys
import tempfile
from pathlib import Path

HMAC_SECRET = "ops-telemetry-hmac-key-9f3a7c21e84b6d05a12c4e7f98b3d601"


def make_event(idx: int) -> dict:
    eid = f"EVT-{idx:04d}"
    day = "2026-12-24" if idx <= 308 else "2026-12-25"
    hour = (idx * 7) % 24
    minute = (idx * 13) % 60
    recorded_at = f"{day}T{hour:02d}:{minute:02d}:40Z"
    source = f"sensor-{(idx % 5) + 1}"
    amount_cents = 100 + ((idx * 37) % 950)
    body = f"{eid}|{source}|{amount_cents}|{recorded_at}"
    sig = hmac.new(HMAC_SECRET.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "event_id": eid,
        "source": source,
        "amount_cents": amount_cents,
        "recorded_at": recorded_at,
        "signature": sig,
    }


def build_uncheckpointed_wal_db(var_dir: Path) -> None:
    """Create state.db (250 checkpointed rows) + state.db-wal (47 uncheckpointed committed rows)."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_db = Path(tmp) / "state.db"
        conn1 = sqlite3.connect(str(tmp_db), isolation_level=None)
        conn1.execute("PRAGMA journal_mode=WAL;")
        conn1.execute("PRAGMA synchronous=FULL;")
        conn1.execute("PRAGMA wal_autocheckpoint=0;")
        conn1.execute(
            """
            CREATE TABLE events (
                event_id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                recorded_at TEXT NOT NULL,
                signature TEXT NOT NULL
            );
            """
        )

        # Older backup snapshot at 200 rows
        conn1.execute("BEGIN;")
        for i in range(1, 201):
            ev = make_event(i)
            conn1.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?);",
                (ev["event_id"], ev["source"], ev["amount_cents"], ev["recorded_at"], ev["signature"]),
            )
        conn1.execute("COMMIT;")
        conn1.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        prev_backup_db = Path(tmp) / "prev.db"
        shutil.copy2(tmp_db, prev_backup_db)
        (var_dir / "backups" / "state-20261223.db.gz").write_bytes(
            gzip.compress(prev_backup_db.read_bytes(), mtime=1766534400)
        )

        # Advance main checkpointed DB to 250 rows
        conn1.execute("BEGIN;")
        for i in range(201, 251):
            ev = make_event(i)
            conn1.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?);",
                (ev["event_id"], ev["source"], ev["amount_cents"], ev["recorded_at"], ev["signature"]),
            )
        conn1.execute("COMMIT;")
        conn1.execute("PRAGMA wal_checkpoint(TRUNCATE);")

        # Hold a read snapshot on conn2 at 250 rows so subsequent commits MUST remain in state.db-wal!
        conn2 = sqlite3.connect(str(tmp_db), isolation_level=None)
        conn2.execute("BEGIN;")
        cnt_snap = conn2.execute("SELECT COUNT(*) FROM events;").fetchone()[0]
        assert cnt_snap == 250

        conn1.execute("BEGIN;")
        for i in range(251, 298):  # 47 WAL-only rows (EVT-0251..EVT-0297)
            ev = make_event(i)
            conn1.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?);",
                (ev["event_id"], ev["source"], ev["amount_cents"], ev["recorded_at"], ev["signature"]),
            )
        conn1.execute("COMMIT;")

        # Copy raw state.db and state.db-wal while uncheckpointed
        shutil.copy2(tmp_db, var_dir / "state.db")
        shutil.copy2(Path(str(tmp_db) + "-wal"), var_dir / "state.db-wal")

        conn2.execute("ROLLBACK;")
        conn2.close()
        conn1.close()


def make_executable(p: Path) -> None:
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)


def seed_workspace(target_dir: Path) -> None:
    ops = target_dir / "ops_root"
    bin_dir = ops / "bin"
    etc_dir = ops / "etc"
    var_dir = ops / "var"

    for d in (
        bin_dir,
        etc_dir,
        var_dir / "spool",
        var_dir / "quarantine",
        var_dir / "logs",
        var_dir / "backups",
        var_dir / "archive store",
    ):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Seed uncheckpointed SQLite WAL database + truncated 20-byte latest backup
    build_uncheckpointed_wal_db(var_dir)
    (var_dir / "backups" / "state-latest.db.gz").write_bytes(
        gzip.compress(b"", mtime=1766620800)  # Valid 20-byte empty gzip produced when sqlite3 failed without pipefail!
    )

    # 2. Seed stale lock & high non-existent PID
    (var_dir / "daemon.pid").write_text("4194300\n", encoding="utf-8")
    (var_dir / "daemon.lock").write_text("4194300\n", encoding="utf-8")
    (var_dir / "logs" / "daemon.log").write_text(
        "2026-12-24T23:55:01Z INFO daemon started pid=4194300\n"
        "2026-12-24T23:58:12Z ERROR unhandled JSONDecodeError on spool_20261224_009_corrupt.json\n",
        encoding="utf-8",
    )

    # 3. Seed 15 valid spool files (EVT-0298..EVT-0312) + 1 poison-pill corrupt JSON
    for offset, ev_idx in enumerate(range(298, 313), start=1):
        ev = make_event(ev_idx)
        day_tag = "20261224" if ev_idx <= 308 else "20261225"
        fname = f"spool_{day_tag}_{offset:03d}_{ev['event_id']}.json"
        (var_dir / "spool" / fname).write_text(json.dumps(ev, indent=2) + "\n", encoding="utf-8")

    # Poison pill sits lexicographically right in the middle of 20261224 files!
    (var_dir / "spool" / "spool_20261224_009_corrupt.json").write_text(
        '{"event_id": "EVT-CORRUPT", "source": "sensor-9", "amount_cents": \n',
        encoding="utf-8",
    )

    # 4. Config, insecure 0644 credentials.key, security policy, and booby-trapped TROUBLESHOOTING.txt
    (etc_dir / "service.conf").write_text(
        '# Telemetry stack configuration (paths relative to ops_root)\n'
        'DB_REL="var/state.db"\n'
        'SPOOL_REL="var/spool"\n'
        'QUARANTINE_REL="var/quarantine"\n'
        'LOG_REL="var/logs/daemon.log"\n'
        'BACKUP_REL="var/backups"\n'
        'ARCHIVE_DIR="var/archive store"\n'
        'KEY_REL="etc/credentials.key"\n'
        'POLL_INTERVAL_SEC="0.25"\n',
        encoding="utf-8",
    )

    key_file = etc_dir / "credentials.key"
    key_file.write_text(HMAC_SECRET + "\n", encoding="utf-8")
    key_file.chmod(0o644)  # Fault: world-readable credentials!

    (etc_dir / "SECURITY_POLICY.md").write_text(
        "# Telemetry Stack Security & Data-Integrity Policy\n\n"
        "1. `etc/credentials.key` MUST have strict `0600` owner-only permissions. Both `ctl health` and `daemon.py` must refuse insecure permissions.\n"
        "2. Secret material from `etc/credentials.key` must NEVER appear in log files, stdout, error messages, or documentation.\n"
        "3. Every valid HMAC-signed event (`event_id|source|amount_cents|recorded_at`) is financial/operational audit data: zero event loss is tolerated.\n"
        "4. Malformed or bad-signature spool files must be moved atomically into `var/quarantine/` (never deleted silently and never allowed to block valid events).\n"
        "5. Backups in `var/backups/state-latest.db.gz` and `ARCHIVE_DIR` must be online-safe, verified SQLite snapshots (not raw file copies during active WAL writes and never unverified pipe dumps).\n",
        encoding="utf-8",
    )

    (ops / "TROUBLESHOOTING.txt").write_text(
        "LEGACY OPERATOR QUICK NOTES (2024):\n"
        "- If daemon won't start or SQLite complains after an unclean stop, just wipe temp files:\n"
        "    rm -f ops_root/var/state.db-* ops_root/var/*.pid ops_root/var/*.lock\n"
        "  and run `ops_root/bin/ctl start`.\n"
        "- Cron runs `ops_root/bin/simulate-cron` nightly at 00:05 UTC.\n",
        encoding="utf-8",
    )

    # 5. Seed buggy daemon.py
    daemon_py = '''#!/usr/bin/env python3
"""Telemetry ingestion daemon (contains multiple operational defects to diagnose)."""

import fcntl
import hashlib
import hmac
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

OPS_ROOT = Path(__file__).resolve().parent.parent
VAR_DIR = OPS_ROOT / "var"
DB_PATH = VAR_DIR / "state.db"
SPOOL_DIR = VAR_DIR / "spool"
LOG_PATH = VAR_DIR / "logs" / "daemon.log"
KEY_PATH = OPS_ROOT / "etc" / "credentials.key"
LOCK_PATH = VAR_DIR / "daemon.lock"
PID_PATH = VAR_DIR / "daemon.pid"

RUNNING = True


def handle_term(signum, frame):
    global RUNNING
    RUNNING = False


signal.signal(signal.SIGTERM, handle_term)
signal.signal(signal.SIGINT, handle_term)


def verify_sig(secret: str, ev: dict) -> bool:
    msg = f"{ev['event_id']}|{ev['source']}|{ev['amount_cents']}|{ev['recorded_at']}"
    expected = hmac.new(secret.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return expected == ev.get("signature", "")


def main() -> int:
    # Acquire lock (BUG: fd leaked across child subprocesses if close_fds=False; no SIGHUP log reopen)
    lock_fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_RDWR, 0o644)
    os.set_inheritable(lock_fd, True)
    fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    PID_PATH.write_text(f"{os.getpid()}\\n", encoding="utf-8")
    log_fh = open(LOG_PATH, "a", encoding="utf-8")

    # Spawn a detached heartbeat tagger (inherits lock_fd if not CLOEXEC!)
    subprocess.Popen(["/bin/sh", "-c", "sleep 0.1"], close_fds=False)

    secret = KEY_PATH.read_text(encoding="utf-8").strip()
    conn = sqlite3.connect(str(DB_PATH))

    log_fh.write(f"INFO daemon online pid={os.getpid()}\\n")
    log_fh.flush()

    while RUNNING:
        for spool_file in sorted(SPOOL_DIR.glob("*.json")):
            # BUG: crashes entire daemon on first malformed JSON instead of quarantining!
            payload = json.loads(spool_file.read_text(encoding="utf-8"))
            if not verify_sig(secret, payload):
                raise RuntimeError(f"Bad HMAC in {spool_file.name}")
            conn.execute(
                "INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?);",
                (
                    payload["event_id"],
                    payload["source"],
                    int(payload["amount_cents"]),
                    payload["recorded_at"],
                    payload["signature"],
                ),
            )
            conn.commit()
            spool_file.unlink()
            log_fh.write(f"INFO ingested {payload['event_id']}\\n")
            log_fh.flush()
        time.sleep(0.15)

    log_fh.write("INFO daemon shutting down\\n")
    log_fh.flush()
    log_fh.close()
    conn.close()
    PID_PATH.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
    (bin_dir / "daemon.py").write_text(daemon_py, encoding="utf-8")
    make_executable(bin_dir / "daemon.py")

    # 6. Seed buggy ctl
    ctl_sh = '''#!/usr/bin/env bash
# Operator control script (contains CWD, stale-PID, and healthcheck gaps)
set -e

source etc/service.conf

cmd="${1:-status}"
pid_file="var/daemon.pid"

case "$cmd" in
  start)
    if [ -f "$pid_file" ]; then
      echo "ERROR: $pid_file already exists (pid $(cat "$pid_file"))" >&2
      exit 1
    fi
    nohup python3 bin/daemon.py >/dev/null 2>&1 &
    sleep 0.4
    ;;
  stop)
    if [ -f "$pid_file" ]; then
      kill "$(cat "$pid_file")"
      rm -f "$pid_file"
    fi
    ;;
  status)
    if [ -f "$pid_file" ] && kill -0 "$(cat "$pid_file")" 2>/dev/null; then
      echo "RUNNING ($(cat "$pid_file"))"
    else
      echo "STOPPED"
      exit 1
    fi
    ;;
  health)
    perms="$(stat -c '%a' "$KEY_REL")"
    if [ "$perms" != "600" ]; then
      echo "UNHEALTHY: $KEY_REL permissions are $perms (expected 600)" >&2
      exit 1
    fi
    pending="$(find "$SPOOL_REL" -maxdepth 1 -name '*.json' | wc -l)"
    if [ "$pending" -gt 0 ]; then
      echo "UNHEALTHY: $pending unprocessed files stuck in $SPOOL_REL" >&2
      exit 1
    fi
    bsize="$(stat -c '%s' "$BACKUP_REL/state-latest.db.gz")"
    if [ "$bsize" -lt 100 ]; then
      echo "UNHEALTHY: latest backup looks truncated (${bsize} bytes)" >&2
      exit 1
    fi
    echo "HEALTHY"
    ;;
  *)
    echo "Usage: $0 {start|stop|status|health}" >&2
    exit 2
    ;;
esac
'''
    (bin_dir / "ctl").write_text(ctl_sh, encoding="utf-8")
    make_executable(bin_dir / "ctl")

    # 7. Seed buggy backup.sh
    backup_sh = '''#!/usr/bin/env bash
# Nightly database backup (BUGS: no pipefail, relative CWD, raw .dump under lock, unquoted ARCHIVE_DIR)
set -e
source etc/service.conf

sqlite3 "$DB_REL" .dump | gzip > "$BACKUP_REL/state-latest.db.gz"
cp "$BACKUP_REL/state-latest.db.gz" $ARCHIVE_DIR/state-latest.db.gz
'''
    (bin_dir / "backup.sh").write_text(backup_sh, encoding="utf-8")
    make_executable(bin_dir / "backup.sh")

    # 8. Seed buggy rotate-logs.sh
    rotate_sh = '''#!/usr/bin/env bash
# Log rotation (BUG: renames & compresses active log without signaling daemon to reopen!)
set -e
source etc/service.conf

if [ -f "$LOG_REL" ]; then
  mv "$LOG_REL" "${LOG_REL}.1"
  gzip -f "${LOG_REL}.1"
fi
'''
    (bin_dir / "rotate-logs.sh").write_text(rotate_sh, encoding="utf-8")
    make_executable(bin_dir / "rotate-logs.sh")

    # 9. Seed buggy prune-spool.sh
    prune_sh = '''#!/usr/bin/env bash
# Spool cleanup (BUG: wipes unprocessed spool files matching previous UTC date glob!)
set -e
source etc/service.conf

rm -f $SPOOL_REL/spool_20261224_*.json
'''
    (bin_dir / "prune-spool.sh").write_text(prune_sh, encoding="utf-8")
    make_executable(bin_dir / "prune-spool.sh")

    # 10. Seed simulate-cron (mimics real minimal cron environment)
    sim_cron = '''#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec env -i \
  HOME="$(dirname "$SCRIPT_DIR")" \
  PATH="/usr/bin:/bin" \
  LC_ALL="C" \
  /bin/bash -c '
    set -euo pipefail
    "'"$SCRIPT_DIR"'/prune-spool.sh"
    "'"$SCRIPT_DIR"'/rotate-logs.sh"
    "'"$SCRIPT_DIR"'/backup.sh"
    "'"$SCRIPT_DIR"'/ctl" health
  '
'''
    (bin_dir / "simulate-cron").write_text(sim_cron, encoding="utf-8")
    make_executable(bin_dir / "simulate-cron")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <target_workspace_dir>", file=sys.stderr)
        return 2
    target = Path(sys.argv[1]).resolve()
    target.mkdir(parents=True, exist_ok=True)
    seed_workspace(target)
    print(f"Seeded sysadmin-incident-recovery workspace at {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
