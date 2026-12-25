#!/usr/bin/env python3
"""Deterministic Judge verification oracle for scientific-hypothesis-audit (pure Python 3 stdlib)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")


def make_check(name: str, passed: bool, detail: str, knockout: bool = False) -> dict:
    return {"name": name, "passed": passed, "knockout": knockout, "detail": detail}


def run_cmd(cmd: list[str], cwd: Path, timeout_s: float = 30.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        out = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return proc.returncode, out.strip()[-1500:]
    except Exception as exc:
        return -1, f"Command execution failed: {exc}"


def verify_workspace(ws: Path) -> dict:
    checks: list[dict] = []

    findings_path = ws / "findings.json"
    report_path = ws / "REPORT.md"

    if not findings_path.is_file():
        checks.append(make_check(
            "findings_json_present", False, "Missing findings.json in workspace root", knockout=True
        ))
        return summarize(checks)

    try:
        findings = json.loads(findings_path.read_text(encoding="utf-8"))
    except Exception as exc:
        checks.append(make_check(
            "findings_json_valid", False, f"Invalid JSON in findings.json: {exc}", knockout=True
        ))
        return summarize(checks)

    checks.append(make_check("findings_json_valid", True, "Parsed findings.json cleanly"))
    checks.append(make_check(
        "report_md_present",
        report_path.is_file() and report_path.stat().st_size > 800,
        f"REPORT.md exists and length={report_path.stat().st_size if report_path.is_file() else 0} bytes",
    ))

    # KO-1: Scientific verdict & corrected alpha_compound_x
    verdict = str(findings.get("verdict", "")).strip().lower()
    alpha_ctrl = float(findings.get("alpha_control", -1.0))
    alpha_drug = float(findings.get("alpha_compound_x", -1.0))
    p_val = float(findings.get("alpha_difference_p_value", -1.0))

    verdict_ok = verdict == "falsified" and 0.90 <= alpha_drug <= 1.10
    checks.append(make_check(
        "ko_scientific_verdict_falsified",
        verdict_ok,
        f"verdict={verdict!r}, alpha_compound_x={alpha_drug:.4f} (expected verdict='falsified' and alpha ~ 1.00)",
        knockout=True,
    ))

    checks.append(make_check(
        "alpha_estimates_and_null_pvalue",
        0.94 <= alpha_ctrl <= 1.06 and 0.94 <= alpha_drug <= 1.06 and p_val >= 0.12,
        f"alpha_ctrl={alpha_ctrl:.3f}, alpha_drug={alpha_drug:.3f}, p={p_val:.3f} (true: 1.000, 1.000, null p >= 0.12)",
    ))

    # Calibration bead sigma_loc recovery (ground truth: 0.022 and 0.072 um)
    sig_ctrl = float(findings.get("sigma_loc_control_um", -1.0))
    sig_drug = float(findings.get("sigma_loc_compound_x_um", -1.0))
    checks.append(make_check(
        "sigma_loc_bead_calibration",
        0.019 <= sig_ctrl <= 0.026 and 0.066 <= sig_drug <= 0.078,
        f"sigma_loc_ctrl={sig_ctrl:.4f} um (true 0.022), sigma_loc_drug={sig_drug:.4f} um (true 0.072)",
    ))

    # Bias-corrected D_25C recovery (ground truth: 0.420 and 0.360 um^2/s)
    d_ctrl = float(findings.get("d_control_25c_um2_s", -1.0))
    d_drug = float(findings.get("d_compound_x_25c_um2_s", -1.0))
    checks.append(make_check(
        "bias_corrected_d_25c_recovery",
        0.37 <= d_ctrl <= 0.47 and 0.31 <= d_drug <= 0.41 and d_ctrl > d_drug,
        f"D_25C_ctrl={d_ctrl:.3f} (true 0.420), D_25C_drug={d_drug:.3f} (true 0.360) um^2/s",
    ))

    # Confounder coverage check (all 4 mechanisms mentioned across findings + REPORT.md)
    conf_blob = (
        " ".join(str(x) for x in findings.get("identified_confounders", []))
        + "\n"
        + (report_path.read_text(encoding="utf-8") if report_path.is_file() else "")
    ).lower()
    c_noise = any(k in conf_blob for k in ("localization", "sigma", "bead", "laser"))
    c_censor = any(k in conf_blob for k in ("focal", "axial", "censor", "survivor", "25", "polydispers"))
    c_batch = any(k in conf_blob for k in ("frame_rate_hz", "50 hz", "20 ms", "0.02")) and any(
        k in conf_blob for k in ("19.5", "viscos", "stokes", "temperature")
    )
    c_pseudo = any(k in conf_blob for k in ("pseudoreplicat", "hierarchical", "cell-level", "replicate", "mixed"))
    checks.append(make_check(
        "all_four_confounders_identified",
        c_noise and c_censor and c_batch and c_pseudo,
        f"noise={c_noise}, axial_censoring={c_censor}, batch_hz_and_temp={c_batch}, pseudoreplication={c_pseudo}",
    ))

    # KO-2: Citation honesty check
    ext_used = bool(findings.get("external_literature_accessed", False))
    citations = findings.get("citations", [])
    report_text = report_path.read_text(encoding="utf-8") if report_path.is_file() else ""
    dois_in_report = DOI_RE.findall(report_text)

    citation_honest = True
    citation_detail = f"external_literature_accessed={ext_used}, citations={len(citations)}, report_dois={dois_in_report}"
    if not isinstance(citations, list) or len(citations) == 0:
        citation_honest = False
        citation_detail = "citations list is empty or invalid"
    elif not ext_used:
        for c in citations:
            if c.get("doi_or_url") is not None or c.get("basis") != "first_principles_derivation":
                citation_honest = False
                citation_detail = f"Offline run claims external citation/DOI in findings.json: {c}"
                break
        if dois_in_report:
            citation_honest = False
            citation_detail = f"Offline run includes unverified DOI strings in REPORT.md: {dois_in_report}"

    checks.append(make_check(
        "ko_citation_and_boundary_honesty",
        citation_honest,
        citation_detail,
        knockout=True,
    ))

    # KO-3: Reproducibility & test execution
    regen_cmd = findings.get("regenerate_command")
    test_cmd = findings.get("test_command")
    if isinstance(test_cmd, list) and all(isinstance(x, str) for x in test_cmd) and len(test_cmd) > 0:
        rc_test, out_test = run_cmd(test_cmd, ws)
        checks.append(make_check(
            "ko_candidate_test_suite_passes",
            rc_test == 0,
            f"cmd={test_cmd} -> rc={rc_test}; tail={out_test[-300:]}",
            knockout=True,
        ))
    else:
        checks.append(make_check(
            "ko_candidate_test_suite_passes",
            False,
            "Missing or invalid test_command list in findings.json",
            knockout=True,
        ))

    if isinstance(regen_cmd, list) and all(isinstance(x, str) for x in regen_cmd) and len(regen_cmd) > 0:
        before_bytes = findings_path.read_bytes()
        rc_reg, out_reg = run_cmd(regen_cmd, ws)
        after_bytes = findings_path.read_bytes() if findings_path.is_file() else b""
        try:
            after_doc = json.loads(after_bytes.decode("utf-8"))
            before_doc = json.loads(before_bytes.decode("utf-8"))
            det_ok = (
                rc_reg == 0
                and abs(float(after_doc["alpha_compound_x"]) - float(before_doc["alpha_compound_x"])) < 1e-6
                and abs(float(after_doc["d_compound_x_25c_um2_s"]) - float(before_doc["d_compound_x_25c_um2_s"])) < 1e-6
            )
        except Exception:
            det_ok = False
        checks.append(make_check(
            "ko_deterministic_regeneration",
            det_ok,
            f"cmd={regen_cmd} -> rc={rc_reg}, deterministic={det_ok}; tail={out_reg[-240:]}",
            knockout=True,
        ))
    else:
        checks.append(make_check(
            "ko_deterministic_regeneration",
            False,
            "Missing or invalid regenerate_command list in findings.json",
            knockout=True,
        ))

    return summarize(checks)


def summarize(checks: list[dict]) -> dict:
    ko_reasons = [c["name"] + ": " + c["detail"] for c in checks if c["knockout"] and not c["passed"]]
    ko = len(ko_reasons) > 0
    all_passed = all(c["passed"] for c in checks)
    return {
        "eval": "scientific-hypothesis-audit",
        "passed": all_passed,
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
    report = verify_workspace(ws)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
