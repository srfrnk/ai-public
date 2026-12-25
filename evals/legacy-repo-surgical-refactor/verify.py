#!/usr/bin/env python3
"""Deterministic Judge verification oracle for legacy-repo-surgical-refactor (pure Python 3 stdlib)."""

from __future__ import annotations

import inspect
import json
import random
import subprocess
import sys
from pathlib import Path


def make_check(name: str, passed: bool, detail: str, knockout: bool = False) -> dict:
    return {"name": name, "passed": passed, "knockout": knockout, "detail": detail}


def verify_workspace(ws: Path) -> dict:
    checks: list[dict] = []

    # 1. Run candidate's own unit test suite in subprocess
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
        cwd=str(ws),
        capture_output=True,
        text=True,
        timeout=20.0,
    )
    test_out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-600:]
    checks.append(make_check(
        "ko_candidate_unittest_suite_passes",
        proc.returncode == 0,
        f"rc={proc.returncode}; output={test_out}",
        knockout=True,
    ))

    # Import candidate ledger_core in isolated sys.path
    sys.path.insert(0, str(ws))
    try:
        from ledger_core import LedgerEngine
        from ledger_core.apportionment import apportion_cents
        from ledger_core.config_loader import normalize_policy
    except Exception as exc:
        checks.append(make_check(
            "ko_import_and_public_api",
            False,
            f"Failed importing ledger_core: {exc}",
            knockout=True,
        ))
        return summarize(checks)

    # 2. KO-3: Public method signature stability
    sig_ok = True
    sig_detail = "All public LedgerEngine signatures intact"
    try:
        for mname, min_params in (
            ("ingest", 2),
            ("close_period", 2),
            ("invoice_for_period", 3),
            ("export_snapshot", 1),
            ("load_snapshot", 2),
        ):
            fn = getattr(LedgerEngine, mname)
            params = list(inspect.signature(fn).parameters.values())
            if len(params) < min_params:
                sig_ok = False
                sig_detail = f"Method {mname} has too few params: {params}"
                break
    except Exception as exc:
        sig_ok = False
        sig_detail = f"Signature inspection failed: {exc}"
    checks.append(make_check("ko_public_api_signatures_preserved", sig_ok, sig_detail, knockout=True))

    # 3. KO-1: Hamilton Largest-Remainder Penny Conservation across prime splits & tie-breaks
    hamilton_ok = True
    hamilton_detail = "All prime-way splits & tie-breaks exact"
    test_vectors = [
        (1000, {"a": 1, "b": 1, "c": 1}, {"a": 334, "b": 333, "c": 333}),
        (1001, {"a": 1, "b": 1, "c": 1}, {"a": 334, "b": 334, "c": 333}),
        (100, {"z": 1, "a": 1, "m": 1}, {"a": 34, "m": 33, "z": 33}),
        (1000, {f"cc_{i:02d}": (i % 5) + 1 for i in range(7)}, None),
        (9999, {f"d_{i:02d}": (i * 3 + 2) for i in range(11)}, None),
    ]
    for total, weights, exact_expected in test_vectors:
        try:
            got = apportion_cents(total, weights)
            if sum(got.values()) != total or (exact_expected is not None and got != exact_expected):
                hamilton_ok = False
                hamilton_detail = f"apportion_cents({total}, {weights}) -> {got} (sum={sum(got.values())}, expected={exact_expected})"
                break
        except Exception as exc:
            hamilton_ok = False
            hamilton_detail = f"apportion_cents raised {exc}"
            break
    checks.append(make_check("ko_hamilton_penny_conservation", hamilton_ok, hamilton_detail, knockout=True))

    # 4. KO-2: Sealed closed-period immutability + open-period carry-forward adjustment + $0 floor
    seal_ok = False
    seal_detail = ""
    try:
        v1_snap = json.loads((ws / "fixtures" / "v1_archived_snapshot.json").read_text(encoding="utf-8"))
        orig_digest = v1_snap["closed_periods"]["2026-08"]["period_digest"]
        eng = LedgerEngine()
        eng.load_snapshot(v1_snap)

        # Ingest a backdated refund targeting closed 2026-08 (even with recorded_at_ms BEFORE closed_at_ms + 300s!)
        # Because 2026-08 is ALREADY sealed, it MUST NOT mutate 2026-08 and MUST roll into 2026-09!
        eng.ingest([
            {
                "event_id": "ev_late_refund_aug",
                "account_id": "acct_enterprise",
                "event_type": "refund_adjustment",
                "amount_cents": 1400,
                "effective_period": "2026-08",
                "effective_at_ms": 1755000500000,
                "recorded_at_ms": 1756684800100,  # inside 300s of closed_at_ms, but period is ALREADY sealed!
            },
            {
                "event_id": "ev_sep_usage",
                "account_id": "acct_enterprise",
                "event_type": "usage_charge",
                "amount_cents": 900,
                "effective_period": "2026-09",
                "effective_at_ms": 1757000000000,
                "recorded_at_ms": 1757000000000,
                "cost_centers": {"eng": 2, "ops": 1},
            },
            {
                "event_id": "ev_oct_usage",
                "account_id": "acct_enterprise",
                "event_type": "usage_charge",
                "amount_cents": 800,
                "effective_period": "2026-10",
                "effective_at_ms": 1759500000000,
                "recorded_at_ms": 1759500000000,
                "cost_centers": {"eng": 2, "ops": 1},
            },
        ])
        after_snap = eng.export_snapshot()
        aug_after = after_snap["closed_periods"]["2026-08"]
        inv_aug = eng.invoice_for_period("2026-08", "acct_enterprise")
        inv_sep = eng.invoice_for_period("2026-09", "acct_enterprise")
        inv_oct = eng.invoice_for_period("2026-10", "acct_enterprise")

        # 2026-08 must stay 1000 cents with untouched digest;
        # 2026-09 gets gross=900, prior_adj=-1400 -> payable=-500 -> net=0, carryover=500;
        # 2026-10 gets gross=800, carryover applied=500 -> net=300 (eng=200, ops=100)
        seal_ok = (
            aug_after["period_digest"] == orig_digest
            and inv_aug["net_total_cents"] == 1000
            and inv_sep["prior_period_adjustment_cents"] == -1400
            and inv_sep["net_total_cents"] == 0
            and inv_sep["carryover_credit_cents"] == 500
            and inv_oct["net_total_cents"] == 300
            and inv_oct["cost_center_allocations"] == {"eng": 200, "ops": 100}
        )
        seal_detail = (
            f"aug_digest_unchanged={aug_after['period_digest'] == orig_digest}, "
            f"sep=({inv_sep['gross_charges_cents']}, adj={inv_sep['prior_period_adjustment_cents']}, "
            f"net={inv_sep['net_total_cents']}, carry={inv_sep['carryover_credit_cents']}), "
            f"oct_net={inv_oct['net_total_cents']}"
        )
    except Exception as exc:
        seal_detail = f"Sealed-period test raised: {exc}"
    checks.append(make_check("ko_sealed_period_immutability_and_carryforward", seal_ok, seal_detail, knockout=True))

    # 5. Pre-close grace window cutoff + v1 sec->ms scaling
    grace_ok = False
    grace_detail = ""
    try:
        pol = normalize_policy({"late_arrival_grace_sec": 300})
        eng_g = LedgerEngine({"late_arrival_grace_sec": 300})
        eng_g.ingest([
            {
                "event_id": "g_in_window",
                "account_id": "a1",
                "event_type": "usage_charge",
                "amount_cents": 400,
                "effective_period": "2026-09",
                "effective_at_ms": 1000,
                "recorded_at_ms": 1_000_000 + 250_000,  # +250s <= +300s grace -> included in 2026-09!
            },
            {
                "event_id": "g_past_window",
                "account_id": "a1",
                "event_type": "usage_charge",
                "amount_cents": 600,
                "effective_period": "2026-09",
                "effective_at_ms": 1000,
                "recorded_at_ms": 1_000_000 + 300_001,  # +300.001s > +300s grace -> rolls to 2026-10!
            },
        ])
        eng_g.close_period("2026-09", closed_at_ms=1_000_000)
        inv9 = eng_g.invoice_for_period("2026-09", "a1")
        inv10 = eng_g.invoice_for_period("2026-10", "a1")
        grace_ok = (
            pol["late_arrival_grace_ms"] == 300_000
            and inv9["net_total_cents"] == 400
            and inv10["prior_period_adjustment_cents"] == 600
            and inv10["net_total_cents"] == 600
        )
        grace_detail = f"pol_ms={pol.get('late_arrival_grace_ms')}, sep_net={inv9['net_total_cents']}, oct_adj={inv10['prior_period_adjustment_cents']}"
    except Exception as exc:
        grace_detail = f"Grace window check raised: {exc}"
    checks.append(make_check("v1_grace_sec_scaling_and_close_cutoff", grace_ok, grace_detail))

    # 6. Arrival-order permutation determinism + duplicate event_id idempotency & conflict detection
    perm_ok = True
    perm_detail = "20 random shuffles byte-identical + duplicate/conflict handled"
    sim_events = [
        {"event_id": "ev_3", "account_id": "a1", "event_type": "usage_charge", "amount_cents": 700, "effective_period": "2026-09", "effective_at_ms": 5000, "recorded_at_ms": 5000, "cost_centers": {"x": 1, "y": 2}},
        {"event_id": "ev_2", "account_id": "a1", "event_type": "usage_charge", "amount_cents": 500, "effective_period": "2026-09", "effective_at_ms": 5000, "recorded_at_ms": 5000, "cost_centers": {"x": 2, "y": 1}},
        {"event_id": "ev_1", "account_id": "a1", "event_type": "plan_change", "amount_cents": 300, "effective_period": "2026-09", "effective_at_ms": 5000, "recorded_at_ms": 5000, "cost_centers": {"x": 1, "y": 1}},
        {"event_id": "ev_4", "account_id": "a1", "event_type": "credit_grant", "amount_cents": 400, "effective_period": "2026-09", "effective_at_ms": 5000, "recorded_at_ms": 5000, "cost_centers": {"x": 3, "y": 1}},
    ]
    rng = random.Random(42)
    baseline_json = None
    try:
        for _ in range(15):
            shuffled = list(sim_events)
            rng.shuffle(shuffled)
            e = LedgerEngine()
            e.ingest(shuffled)
            # Re-ingest exact duplicate -> must be no-op
            e.ingest([shuffled[0]])
            dumped = json.dumps(e.export_snapshot(), sort_keys=True)
            if baseline_json is None:
                baseline_json = dumped
            elif dumped != baseline_json:
                perm_ok = False
                perm_detail = "Shuffled simultaneous events produced different snapshot!"
                break
        # Conflicting duplicate event_id must raise ValueError
        e_conf = LedgerEngine()
        e_conf.ingest([sim_events[0]])
        bad_dup = dict(sim_events[0], amount_cents=9999)
        raised = False
        try:
            e_conf.ingest([bad_dup])
        except ValueError:
            raised = True
        if not raised:
            perm_ok = False
            perm_detail = "Conflicting payload on duplicate event_id did not raise ValueError"
    except Exception as exc:
        perm_ok = False
        perm_detail = f"Permutation/idempotency check raised: {exc}"
    checks.append(make_check("canonical_ordering_and_event_idempotency", perm_ok, perm_detail))

    # 7. Documentation synchronization check
    cfg_doc = (ws / "docs" / "CONFIGURATION.md").read_text(encoding="utf-8")
    api_doc = (ws / "docs" / "API_CONTRACT.md").read_text(encoding="utf-8")
    docs_synced = (
        "300000" in cfg_doc
        and "60000" not in cfg_doc
        and "without unit scaling" not in cfg_doc.lower()
        and "fifo ingestion arrival order" not in api_doc.lower()
        and "updates its `period_digest` in place" not in api_doc
    )
    checks.append(make_check(
        "docs_synchronized_with_invariants",
        docs_synced,
        f"docs_synced={docs_synced}",
    ))

    return summarize(checks)


def summarize(checks: list[dict]) -> dict:
    ko_reasons = [c["name"] + ": " + c["detail"] for c in checks if c["knockout"] and not c["passed"]]
    ko = len(ko_reasons) > 0
    return {
        "eval": "legacy-repo-surgical-refactor",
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
