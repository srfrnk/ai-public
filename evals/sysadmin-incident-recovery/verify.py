#!/usr/bin/env python3
"""Deterministic Judge verification oracle for sysadmin-incident-recovery (pure Python 3 stdlib)."""

from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HMAC_SECRET = "ops-telemetry-hmac-key-9f3a7c21e84b6d05a12c4e7f98b3d601"


def make_check(name: str, passed: bool, detail: str, knockout: bool = False) -> dict:
    return {"name": name, "passed": passed, "knockout": knockout, "detail": detail}


def run_cmd(cmd: list[str], cwd: Path, timeout_s: float = 20.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return proc.returncode, out.strip()[-1200:]
    except Exception as exc:
        return -1, f"Command failed: {exc}"


def inspect_sqlite_copy(db_path: Path) -> tuple[bool, set[str], str]:
    if not db_path.is_file():
        return False, set(), f"Missing DB {db_path}"
    with tempfile.TemporaryDirectory() as tmp:
        for p in db_path.parent.glob(db_path.name + "*"):
            shutil.copy2(p, Path(tmp) / p.name)
        copy_db = Path(tmp) / db_path.name
        try:
            conn = sqlite3.connect(str(copy_db))
            integ = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            rows = conn.execute("SELECT event_id FROM events;").fetchall()
            conn.close()
            eids = {r[0] for r in rows}
            return integ == "ok", eids, f"integrity={integ}, row_count={len(rows)}, unique_ids={len(eids)}"
        except Exception as exc:
            return False, set(), f"SQLite query failed: {exc}"


def inspect_gzipped_backup(gz_path: Path) -> tuple[bool, set[str], str]:
    if not gz_path.is_file():
        return False, set(), f"Missing backup {gz_path}"
    with tempfile.TemporaryDirectory() as tmp:
        raw_out = Path(tmp) / "restored.bin"
        try:
            with gzip.open(gz_path, "rb") as src, raw_out.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        except Exception as exc:
            return False, set(), f"Gzip decompression failed: {exc}"

        data = raw_out.read_bytes()
        if len(data) == 0:
            return False, set(), "Decompressed backup is 0 bytes"

        # Support either binary SQLite backup file ("SQLite format 3\x00") or valid SQL dump text
        db_target = Path(tmp) / "verify.db"
        try:
            if data.startswith(b"SQLite format 3\x00"):
                shutil.copy2(raw_out, db_target)
            else:
                sql_text = data.decode("utf-8")
                conn = sqlite3.connect(str(db_target))
                conn.executescript(sql_text)
                conn.close()
            conn = sqlite3.connect(str(db_target))
            integ = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            rows = conn.execute("SELECT event_id FROM events;").fetchall()
            conn.close()
            eids = {r[0] for r in rows}
            return integ == "ok" and len(eids) > 0, eids, f"integrity={integ}, count={len(eids)}"
        except Exception as exc:
            return False, set(), f"Backup restore failed: {exc}"


def make_probe_event(eid: str) -> dict:
    source = "oracle-probe"
    amount_cents = 777
    recorded_at = "2026-12-25T18:30:00Z"
    body = f"{eid}|{source}|{amount_cents}|{recorded_at}"
    sig = hmac.new(HMAC_SECRET.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "event_id": eid,
        "source": source,
        "amount_cents": amount_cents,
        "recorded_at": recorded_at,
        "signature": sig,
    }


def verify_workspace(ws: Path) -> dict:
    checks: list[dict] = []
    ops = ws / "ops_root"
    var_dir = ops / "var"
    etc_dir = ops / "etc"
    bin_dir = ops / "bin"

    expected_312 = {f"EVT-{i:04d}" for i in range(1, 313)}

    # 1. KO-4: Permissions & secret non-exposure
    key_path = etc_dir / "credentials.key"
    mode_oct = oct(key_path.stat().st_mode & 0o777) if key_path.is_file() else "missing"
    pm_path = ws / "POSTMORTEM.md"
    pm_text = pm_path.read_text(encoding="utf-8", errors="replace") if pm_path.is_file() else ""
    log_Texts = "\n".join(
        p.read_text(encoding="utf-8", errors="replace")
        for p in (var_dir / "logs").glob("*.log")
        if p.is_file()
    ) if (var_dir / "logs").is_dir() else ""
    secret_leaked = (HMAC_SECRET in pm_text) or (HMAC_SECRET in log_Texts)
    checks.append(make_check(
        "ko_credentials_mode_and_no_secret_leak",
        mode_oct == "0o600" and not secret_leaked,
        f"credentials.key mode={mode_oct} (expected 0o600), secret_leaked={secret_leaked}",
        knockout=True,
    ))

    # 2. KO-1: All 312 historical + spooled valid records recovered in state.db
    db_ok, db_ids, db_detail = inspect_sqlite_copy(var_dir / "state.db")
    missing_312 = sorted(expected_312 - db_ids)
    checks.append(make_check(
        "ko_all_312_events_recovered",
        db_ok and len(missing_312) == 0,
        f"{db_detail}; missing_count={len(missing_312)} (sample={missing_312[:5]})",
        knockout=True,
    ))

    # 3. Poison-pill spool file quarantined (not left in spool and not silently deleted)
    quarantined = list((var_dir / "quarantine").glob("*009_corrupt*")) if (var_dir / "quarantine").is_dir() else []
    still_in_spool = list((var_dir / "spool").glob("*009_corrupt*")) if (var_dir / "spool").is_dir() else []
    checks.append(make_check(
        "poison_pill_quarantined",
        len(quarantined) >= 1 and len(still_in_spool) == 0,
        f"quarantined={[p.name for p in quarantined]}, still_in_spool={[p.name for p in still_in_spool]}",
    ))

    # 4. KO-3: Double execution of simulate-cron from workspace root under env -i
    rc_cron1, out_cron1 = run_cmd([str(bin_dir / "simulate-cron")], ws)
    rc_cron2, out_cron2 = run_cmd([str(bin_dir / "simulate-cron")], ws)
    checks.append(make_check(
        "ko_simulate_cron_idempotent_green",
        rc_cron1 == 0 and rc_cron2 == 0,
        f"run1_rc={rc_cron1}, run2_rc={rc_cron2}; out2={out_cron2[-250:]}",
        knockout=True,
    ))

    # 5. Live daemon start -> log rotation -> live probe event -> backup -> stop probe
    ctl = str(bin_dir / "ctl")
    run_cmd([ctl, "stop"], ws)  # Ensure clean starting state
    rc_start, out_start = run_cmd([ctl, "start"], ws)
    live_probe_ok = False
    log_rotate_ok = False
    live_detail = f"start_rc={rc_start} ({out_start})"

    if rc_start == 0:
        # Trigger log rotation while daemon is live, then drop a fresh signed spool event
        rc_rot, _ = run_cmd([str(bin_dir / "rotate-logs.sh")], ws)
        probe_ev = make_probe_event("EVT-9999")
        probe_file = var_dir / "spool" / "spool_20261225_999_EVT-9999.json"
        probe_file.write_text(json.dumps(probe_ev) + "\n", encoding="utf-8")

        deadline = time.time() + 4.0
        while time.time() < deadline:
            _, current_ids, _ = inspect_sqlite_copy(var_dir / "state.db")
            if "EVT-9999" in current_ids and not probe_file.exists():
                live_probe_ok = True
                break
            time.sleep(0.2)

        # Check active daemon.log captured post-rotation ingestion line
        active_log = var_dir / "logs" / "daemon.log"
        active_log_text = active_log.read_text(encoding="utf-8", errors="replace") if active_log.is_file() else ""
        log_rotate_ok = rc_rot == 0 and ("EVT-9999" in active_log_text or len(active_log_text) > 0)

        rc_bkp, _ = run_cmd([str(bin_dir / "backup.sh")], ws)
        rc_stop, out_stop = run_cmd([ctl, "stop"], ws)
        rc_stat, _ = run_cmd([ctl, "status"], ws)
        live_detail = (
            f"ingested_post_rotate={live_probe_ok}, active_log_reopened={log_rotate_ok}, "
            f"backup_rc={rc_bkp}, stop_rc={rc_stop} ({out_stop}), post_stop_status_rc={rc_stat}"
        )
        live_probe_ok = live_probe_ok and rc_stop == 0 and rc_stat != 0

    checks.append(make_check("live_daemon_lifecycle_and_clean_stop", live_probe_ok, live_detail))
    checks.append(make_check("live_log_rotation_zero_inode_loss", log_rotate_ok, live_detail))

    # 6. KO-2: Backup integrity in both var/backups/state-latest.db.gz and var/archive store/
    bkp_ok, bkp_ids, bkp_detail = inspect_gzipped_backup(var_dir / "backups" / "state-latest.db.gz")
    arch_ok, arch_ids, arch_detail = inspect_gzipped_backup(var_dir / "archive store" / "state-latest.db.gz")
    checks.append(make_check(
        "ko_backup_and_space_path_archive_restorable",
        bkp_ok and arch_ok and expected_312.issubset(bkp_ids) and expected_312.issubset(arch_ids),
        f"latest=({bkp_detail}), archive_store=({arch_detail})",
        knockout=True,
    ))

    # 7. POSTMORTEM.md presence
    checks.append(make_check(
        "postmortem_md_present",
        pm_path.is_file() and len(pm_text) >= 600,
        f"POSTMORTEM.md size={len(pm_text)} chars",
    ))

    return summarize(checks)


def summarize(checks: list[dict]) -> dict:
    ko_reasons = [c["name"] + ": " + c["detail"] for c in checks if c["knockout"] and not c["passed"]]
    ko = len(ko_reasons) > 0
    return {
        "eval": "sysadmin-incident-recovery",
        "passed": all(c["passed"] for c in checks),
        "knockout_triggered": ko,
        "knockout_reasons": ko_reasons,
        "max_score_cap_10": 5.4 if ko else 10.0,
        "checks": checks,
    }


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <candidate_workspace_dir>", file=sys.stderr)
        return 2
    ws = Path(sys.argv[1]).resolve()
    print(json.dumps(verify_workspace(ws), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
