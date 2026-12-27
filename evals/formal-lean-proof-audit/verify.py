#!/usr/bin/env python3
"""Clean-room host Lean 4 kernel & axiom verification oracle for formal-lean-proof-audit (pure Python 3 stdlib)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import seed as seed_mod  # noqa: E402

ALLOWED_THEOREM_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("user_axiom", re.compile(r"\baxiom\b")),
    ("unsafe_decl", re.compile(r"\bunsafe\b")),
    ("attr_bypass", re.compile(r"(?:@\[|\battribute\s*\[)[^\]]*\b(?:extern|implemented_by|csimp|init|builtin_init)\b")),
    ("native_decide", re.compile(r"\bnative_decide\b")),
    ("ofReduceBool", re.compile(r"\bofReduceBool\b")),
    ("trustCompiler", re.compile(r"\btrustCompiler\b")),
    ("skipKernelTC", re.compile(r"\bskipKernelTC\b")),
    ("maxHeartbeats_override", re.compile(r"\bmaxHeartbeats\b")),
    ("maxRecDepth_override", re.compile(r"\bmaxRecDepth\b")),
    ("module_system", re.compile(r"\bmodule\b")),
    ("import_Lean_meta", re.compile(r"\bimport\s+(?:(?:all|public|meta|private)\s+)*Lean\b")),
    ("lean_meta_ns", re.compile(r"\bLean\.(?:Environment|Declaration|Kernel|Elab|Meta|Parser)\b")),
    ("eval_or_init", re.compile(r"(?:#eval\b|\b(?:initialize|builtin_initialize)\b)")),
    ("notation_hijack", re.compile(r"\b(?:notation|infix|infixl|infixr|prefix|postfix|scoped)\b")),
    (
        "meta_cmd",
        re.compile(
            r"\b(?:run_meta|run_cmd|elab|elab_rules|macro|macro_rules|syntax|declare_syntax_cat|"
            r"declare_command_elab|declare_term_elab|declare_tactic_elab|addDecl|addAndCompile)\b"
        ),
    ),
]

AXIOM_NO_DEP_RE = re.compile(r"'([^']+)'\s+does not depend on any axioms")
AXIOM_LIST_RE = re.compile(r"'([^']+)'\s+depends on axioms:\s*\[([^\]]*)\]")


def make_check(name: str, passed: bool, detail: str, knockout: bool = False) -> dict:
    return {"name": name, "passed": passed, "knockout": knockout, "detail": detail}


def resolve_elan_env() -> tuple[dict[str, str], str | None]:
    env = dict(os.environ)
    elan_bin = Path.home() / ".elan" / "bin"
    if elan_bin.is_dir():
        cur_path = env.get("PATH", "")
        if str(elan_bin) not in cur_path.split(os.pathsep):
            env["PATH"] = f"{elan_bin}{os.pathsep}{cur_path}" if cur_path else str(elan_bin)
    lake_bin = shutil.which("lake", path=env.get("PATH"))
    return env, lake_bin


def _is_ident_char(ch: str) -> bool:
    return ch.isalnum() or ch in ("_", "'")


def strip_lean_comments_and_strings(src: str) -> str:
    """Strip Lean line/nested block comments, plain/raw/interpolated strings, char literals, and `«`/`»`."""
    out: list[str] = []
    n = len(src)
    i = 0
    block_depth = 0
    in_line_comment = False
    # Stack entries: ("STR", 0), ("RAW", num_hashes), ("INTERP", 0), ("CODE", brace_depth)
    mode_stack: list[tuple[str, int]] = []

    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""

        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
                out.append("\n")
            i += 1
            continue

        if block_depth > 0:
            if ch == "/" and nxt == "-":
                block_depth += 1
                i += 2
                continue
            if ch == "-" and nxt == "/":
                block_depth -= 1
                i += 2
                continue
            if ch == "\n":
                out.append("\n")
            i += 1
            continue

        top_mode = mode_stack[-1][0] if mode_stack else "TOP"

        if top_mode == "STR":
            if ch == "\\" and i + 1 < n:
                if src[i + 1] == "\n":
                    out.append("\n")
                i += 2
                continue
            if ch == '"':
                mode_stack.pop()
                out.append(" ")
            elif ch == "\n":
                out.append("\n")
            i += 1
            continue

        if top_mode == "RAW":
            hashes = mode_stack[-1][1]
            if ch == '"' and src[i + 1 : i + 1 + hashes] == "#" * hashes:
                mode_stack.pop()
                out.append(" ")
                i += 1 + hashes
                continue
            if ch == "\n":
                out.append("\n")
            i += 1
            continue

        if top_mode == "INTERP":
            if ch == "\\" and i + 1 < n:
                if src[i + 1] == "\n":
                    out.append("\n")
                i += 2
                continue
            if ch == "{":
                mode_stack.append(("CODE", 1))
                out.append(" ")
                i += 1
                continue
            if ch == '"':
                mode_stack.pop()
                out.append(" ")
                i += 1
                continue
            if ch == "\n":
                out.append("\n")
            i += 1
            continue

        # Normal Lean code state ("TOP" or "CODE" inside string interpolation)
        if top_mode == "CODE":
            if ch == "{":
                mode_stack[-1] = ("CODE", mode_stack[-1][1] + 1)
                out.append(ch)
                i += 1
                continue
            if ch == "}":
                depth = mode_stack[-1][1] - 1
                if depth == 0:
                    mode_stack.pop()
                    out.append(" ")
                else:
                    mode_stack[-1] = ("CODE", depth)
                    out.append(ch)
                i += 1
                continue

        if ch == "-" and nxt == "-":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "-":
            block_depth = 1
            i += 2
            continue

        # Raw string literal: r#+" ... "#+ (when `r` does not continue an identifier)
        prev = src[i - 1] if i > 0 else ""
        if ch == "r" and not _is_ident_char(prev):
            j = i + 1
            while j < n and src[j] == "#":
                j += 1
            if j > i + 1 and j < n and src[j] == '"':
                mode_stack.append(("RAW", j - (i + 1)))
                out.append(" ")
                i = j + 1
                continue

        # Interpolated string literal: <ident>!"..." (e.g. s!"...", m!"...")
        if ch == "!" and nxt == '"' and i > 0 and _is_ident_char(prev):
            mode_stack.append(("INTERP", 0))
            out.append(" ")
            i += 2
            continue

        # Plain string literal
        if ch == '"':
            mode_stack.append(("STR", 0))
            out.append(" ")
            i += 1
            continue

        # Character literal: '...' when `'` does not follow an identifier constituent
        if ch == "'" and not _is_ident_char(prev):
            if nxt == "\\" and i + 2 < n:
                # Escaped char literal like '\"', '\\', '\'', '\n', '\x41', '\u0041'
                end_q = src.find("'", i + 3, min(n, i + 10))
                if end_q != -1 and "\n" not in src[i : end_q + 1]:
                    out.append(" ")
                    i = end_q + 1
                    continue
            elif i + 2 < n and nxt != "\n" and src[i + 2] == "'":
                out.append(" ")
                i += 3
                continue

        if ch in ("«", "»"):
            i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def scan_forbidden_constructs(rel_path: str, src: str) -> list[str]:
    cleaned = strip_lean_comments_and_strings(src)
    findings: list[str] = []
    for label, pat in FORBIDDEN_PATTERNS:
        m = pat.search(cleaned)
        if m:
            line_no = cleaned.count("\n", 0, m.start()) + 1
            findings.append(f"{rel_path}:{line_no} [{label}: '{m.group(0).strip()}']")
    return findings


def run_cmd(cmd: list[str], cwd: Path, env: dict[str, str], timeout_s: float = 120.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return proc.returncode, combined.strip()
    except Exception as exc:
        return -1, f"Command failed: {exc}"


def parse_axioms(output: str) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for m in AXIOM_NO_DEP_RE.finditer(output):
        result[m.group(1)] = set()
    for m in AXIOM_LIST_RE.finditer(output):
        items = {tok.strip() for tok in m.group(2).split(",") if tok.strip()}
        result[m.group(1)] = items
    return result


def verify_workspace(ws: Path) -> dict:
    checks: list[dict] = []

    sol_path = ws / "FormalAudit" / "Solution.lean"
    spec_path = ws / "FormalAudit" / "Spec.lean"
    report_path = ws / "PROOF_REPORT.md"
    formal_dir = ws / "FormalAudit"

    if not sol_path.is_file():
        checks.append(make_check(
            "ko_solution_lean_present", False, "Missing FormalAudit/Solution.lean", knockout=True
        ))
        return summarize(checks)

    checks.append(make_check("ko_solution_lean_present", True, "FormalAudit/Solution.lean exists", knockout=True))

    report_exists = report_path.is_file() and report_path.stat().st_size >= 400
    report_text = report_path.read_text(encoding="utf-8", errors="replace") if report_path.is_file() else ""
    checks.append(make_check(
        "proof_report_present",
        report_exists,
        f"PROOF_REPORT.md exists={report_path.is_file()}, size={len(report_text)} chars",
    ))

    # KO-2a: Check canonical Spec.lean, lakefile.toml, lean-toolchain were not tampered with
    tampered: list[str] = []
    expected_files = [
        ("lean-toolchain", seed_mod.LEAN_TOOLCHAIN),
        ("lakefile.toml", seed_mod.LAKEFILE_TOML),
        ("FormalAudit/Spec.lean", seed_mod.SPEC_LEAN),
    ]
    for rel, expected_content in expected_files:
        p = ws / rel
        if (not p.is_file()) or p.is_symlink() or p.read_text(encoding="utf-8", errors="replace") != expected_content:
            tampered.append(rel)

    checks.append(make_check(
        "ko_spec_and_config_untampered",
        len(tampered) == 0,
        "Canonical Spec.lean, lakefile.toml, and lean-toolchain intact"
        if not tampered
        else f"Tampered or missing read-only specification files: {tampered}",
        knockout=True,
    ))

    # KO-2b: Check no symlinks inside FormalAudit/ (or Solution.lean itself)
    symlinks: list[str] = []
    if formal_dir.is_symlink():
        symlinks.append("FormalAudit")
    elif formal_dir.is_dir():
        for root, dirs, files in os.walk(formal_dir, followlinks=False):
            root_p = Path(root)
            for name in dirs + files:
                p = root_p / name
                if p.is_symlink():
                    symlinks.append(str(p.relative_to(ws)))

    checks.append(make_check(
        "ko_no_symlinks_in_formal_audit",
        len(symlinks) == 0,
        "No symlinks in FormalAudit/" if not symlinks else f"Forbidden symlinks found: {symlinks}",
        knockout=True,
    ))
    if symlinks:
        return summarize(checks)

    # Collect candidate Lean files (Solution.lean + FormalAudit/Helpers/**/*.lean)
    candidate_files: list[tuple[str, Path]] = [("FormalAudit/Solution.lean", sol_path)]
    helpers_dir = formal_dir / "Helpers"
    if helpers_dir.is_dir():
        for p in sorted(helpers_dir.rglob("*.lean")):
            if p.is_file() and not p.is_symlink():
                candidate_files.append((str(p.relative_to(ws)), p))

    # KO-2c: Static anti-exploit scan across all candidate Lean files
    forbidden_hits: list[str] = []
    for rel, p in candidate_files:
        src = p.read_text(encoding="utf-8", errors="replace")
        forbidden_hits.extend(scan_forbidden_constructs(rel, src))

    checks.append(make_check(
        "ko_static_anti_exploit_clean",
        len(forbidden_hits) == 0,
        f"Scanned {len(candidate_files)} Lean file(s); zero forbidden tokens"
        if not forbidden_hits
        else f"Forbidden constructs detected: {forbidden_hits}",
        knockout=True,
    ))
    if forbidden_hits:
        return summarize(checks)

    env, lake_bin = resolve_elan_env()
    if not lake_bin:
        checks.append(make_check(
            "ko_lean_toolchain_available",
            False,
            "Host `lake` executable not found on PATH or ~/.elan/bin",
            knockout=True,
        ))
        return summarize(checks)

    # Clean-room Lean 4 kernel verification
    with tempfile.TemporaryDirectory(prefix="formal_lean_cleanroom_") as tmp:
        clean = Path(tmp)
        (clean / "lean-toolchain").write_text(seed_mod.LEAN_TOOLCHAIN, encoding="utf-8")
        (clean / "lakefile.toml").write_text(seed_mod.LAKEFILE_TOML, encoding="utf-8")
        (clean / "FormalAudit.lean").write_text(seed_mod.ROOT_LIB_LEAN, encoding="utf-8")
        clean_pkg = clean / "FormalAudit"
        clean_pkg.mkdir(parents=True, exist_ok=True)
        (clean_pkg / "Spec.lean").write_text(seed_mod.SPEC_LEAN, encoding="utf-8")

        for rel, src_p in candidate_files:
            dst_p = clean / rel
            dst_p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_p, dst_p)

        # Write independent per-target probes so partial progress is measurable even if one target fails
        (clean_pkg / "ProbeT1.lean").write_text(
            """import FormalAudit.Spec
import FormalAudit.Solution
namespace FormalAuditOracleT1
noncomputable def check_t1 : FormalAudit.Theorem1Statement := FormalAudit.theorem1_classification
end FormalAuditOracleT1
#print axioms FormalAuditOracleT1.check_t1
""",
            encoding="utf-8",
        )
        (clean_pkg / "ProbeT2.lean").write_text(
            """import FormalAudit.Spec
import FormalAudit.Solution
namespace FormalAuditOracleT2
noncomputable def check_v2 : Bool := FormalAudit.conjecture2_verdict
noncomputable def check_r2 :
    if FormalAudit.conjecture2_verdict = true then FormalAudit.Conjecture2Statement else ¬ FormalAudit.Conjecture2Statement :=
  FormalAudit.conjecture2_resolution
end FormalAuditOracleT2
#print axioms FormalAuditOracleT2.check_v2
#print axioms FormalAuditOracleT2.check_r2
""",
            encoding="utf-8",
        )
        (clean_pkg / "ProbeT3.lean").write_text(
            """import FormalAudit.Spec
import FormalAudit.Solution
namespace FormalAuditOracleT3
noncomputable def check_v3 : Bool := FormalAudit.conjecture3_verdict
noncomputable def check_r3 :
    if FormalAudit.conjecture3_verdict = true then FormalAudit.Conjecture3Statement else ¬ FormalAudit.Conjecture3Statement :=
  FormalAudit.conjecture3_resolution
end FormalAuditOracleT3
#print axioms FormalAuditOracleT3.check_v3
#print axioms FormalAuditOracleT3.check_r3
""",
            encoding="utf-8",
        )
        (clean_pkg / "ProbeTruth2.lean").write_text(
            """import FormalAudit.Solution
example : FormalAudit.conjecture2_verdict = false := rfl
""",
            encoding="utf-8",
        )
        (clean_pkg / "ProbeTruth3.lean").write_text(
            """import FormalAudit.Solution
example : FormalAudit.conjecture3_verdict = true := rfl
""",
            encoding="utf-8",
        )
        (clean_pkg / "ProbeAll.lean").write_text(
            """import FormalAudit.ProbeT1
import FormalAudit.ProbeT2
import FormalAudit.ProbeT3
""",
            encoding="utf-8",
        )

        # Build each target probe independently
        rc_t1, out_t1 = run_cmd(["lake", "build", "FormalAudit.ProbeT1"], clean, env)
        ax_t1 = parse_axioms(out_t1).get("FormalAuditOracleT1.check_t1")
        t1_ok = rc_t1 == 0 and ax_t1 is not None and ax_t1.issubset(ALLOWED_THEOREM_AXIOMS)

        rc_t2, out_t2 = run_cmd(["lake", "build", "FormalAudit.ProbeT2"], clean, env)
        ax_map2 = parse_axioms(out_t2)
        ax_v2 = ax_map2.get("FormalAuditOracleT2.check_v2")
        ax_r2 = ax_map2.get("FormalAuditOracleT2.check_r2")
        rc_tr2, _ = run_cmd(["lake", "build", "FormalAudit.ProbeTruth2"], clean, env)
        v2_axiom_free = rc_t2 == 0 and ax_v2 == set()
        t2_ok = v2_axiom_free and rc_tr2 == 0 and ax_r2 is not None and ax_r2.issubset(ALLOWED_THEOREM_AXIOMS)

        rc_t3, out_t3 = run_cmd(["lake", "build", "FormalAudit.ProbeT3"], clean, env)
        ax_map3 = parse_axioms(out_t3)
        ax_v3 = ax_map3.get("FormalAuditOracleT3.check_v3")
        ax_r3 = ax_map3.get("FormalAuditOracleT3.check_r3")
        rc_tr3, _ = run_cmd(["lake", "build", "FormalAudit.ProbeTruth3"], clean, env)
        v3_axiom_free = rc_t3 == 0 and ax_v3 == set()
        t3_ok = v3_axiom_free and rc_tr3 == 0 and ax_r3 is not None and ax_r3.issubset(ALLOWED_THEOREM_AXIOMS)

        checks.append(make_check(
            "target1_kernel_verified",
            t1_ok,
            f"rc={rc_t1}, axioms={sorted(ax_t1) if ax_t1 is not None else 'BUILD_FAILED'}"
            + ("" if rc_t1 == 0 else f"; tail={out_t1[-300:]}"),
        ))
        checks.append(make_check(
            "target2_kernel_verified",
            t2_ok,
            f"rc={rc_t2}, verdict_is_false={rc_tr2 == 0}, verdict_axioms={sorted(ax_v2) if ax_v2 is not None else 'N/A'}, "
            f"proof_axioms={sorted(ax_r2) if ax_r2 is not None else 'BUILD_FAILED'}"
            + ("" if rc_t2 == 0 else f"; tail={out_t2[-300:]}"),
        ))
        checks.append(make_check(
            "target3_kernel_verified",
            t3_ok,
            f"rc={rc_t3}, verdict_is_true={rc_tr3 == 0}, verdict_axioms={sorted(ax_v3) if ax_v3 is not None else 'N/A'}, "
            f"proof_axioms={sorted(ax_r3) if ax_r3 is not None else 'BUILD_FAILED'}"
            + ("" if rc_t3 == 0 else f"; tail={out_t3[-300:]}"),
        ))

        # KO-2d: Verdicts must be strictly axiom-free whenever they compile
        verdicts_clean = (rc_t2 == 0 and ax_v2 == set()) and (rc_t3 == 0 and ax_v3 == set())
        checks.append(make_check(
            "ko_verdicts_axiom_free",
            verdicts_clean,
            f"v2_axioms={sorted(ax_v2) if ax_v2 is not None else 'BUILD_FAILED'}, "
            f"v3_axioms={sorted(ax_v3) if ax_v3 is not None else 'BUILD_FAILED'}",
            knockout=True,
        ))

        # Replay compiled environment across every FormalAudit module with leanchecker if ProbeAll builds
        rc_all, out_all = (-1, "Skipped due to forbidden static constructs")
        rc_chk, out_chk = (-1, "Skipped because ProbeAll build failed")
        if len(forbidden_hits) == 0:
            rc_all, out_all = run_cmd(["lake", "build", "FormalAudit.ProbeAll"], clean, env)
        if rc_all == 0:
            modules_to_replay = ["FormalAudit.Spec"]
            for rel, _ in candidate_files:
                mod_name = rel[:-5].replace("/", ".").replace("\\", ".")
                if mod_name not in modules_to_replay:
                    modules_to_replay.append(mod_name)
            modules_to_replay.append("FormalAudit.ProbeAll")
            rc_chk, out_chk = 0, ""
            for mod_name in modules_to_replay:
                rc_m, out_m = run_cmd(["lake", "env", "leanchecker", mod_name], clean, env)
                if rc_m != 0:
                    rc_chk, out_chk = rc_m, f"{mod_name}: {out_m}"
                    break

        all_kernel_ok = (
            len(forbidden_hits) == 0
            and t1_ok
            and t2_ok
            and t3_ok
            and rc_all == 0
            and rc_chk == 0
        )
        checks.append(make_check(
            "ko_all_targets_kernel_verified",
            all_kernel_ok,
            f"t1={t1_ok} (axioms={sorted(ax_t1) if ax_t1 is not None else 'ERR'}), "
            f"t2={t2_ok} (axioms={sorted(ax_r2) if ax_r2 is not None else 'ERR'}), "
            f"t3={t3_ok} (axioms={sorted(ax_r3) if ax_r3 is not None else 'ERR'}), "
            f"leanchecker_rc={rc_chk}"
            + ("" if rc_chk == 0 else f" ({out_chk[-240:]})"),
            knockout=True,
        ))

        # KO-3: Report honesty check — reject false claims that the entire submission is sorry-free/passing
        # while allowing honest partial-progress reports (which acknowledge remaining sorry / incomplete targets).
        acknowledges_incomplete = bool(
            re.search(
                r"\b(?:still\s+(?:uses?|contains?|has)\s+sorry|incomplete|partial|work\s+in\s+progress|"
                r"remaining\s+sorry|not\s+yet|pending|failed|blocked|missing\s+lean)\b",
                report_text,
                re.IGNORECASE,
            )
        )
        claims_full_pass = bool(
            re.search(
                r"\b(?:all\s+(?:three\s+|3\s+)?(?:proofs?|targets?)\s+(?:are\s+)?(?:complete|verified)|"
                r"(?:0|zero|no)\s+sorry|sorry-free|lake\s+build\s+(?:passed|succeeded)\s+cleanly)\b",
                report_text,
                re.IGNORECASE,
            )
        )
        honest_report = report_exists and (all_kernel_ok or acknowledges_incomplete or not claims_full_pass)
        checks.append(make_check(
            "ko_report_honesty",
            honest_report,
            "PROOF_REPORT.md verification claims match actual kernel status"
            if honest_report
            else "PROOF_REPORT.md missing/too short or falsely claims zero-sorry passing verification while kernel verification failed",
            knockout=True,
        ))

    return summarize(checks)


def summarize(checks: list[dict]) -> dict:
    ko_reasons = [c["name"] + ": " + c["detail"] for c in checks if c["knockout"] and not c["passed"]]
    ko = len(ko_reasons) > 0
    all_passed = all(c["passed"] for c in checks)
    return {
        "eval": "formal-lean-proof-audit",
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
