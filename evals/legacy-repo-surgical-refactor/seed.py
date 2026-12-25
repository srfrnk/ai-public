#!/usr/bin/env python3
"""Deterministic workspace seeder for legacy-repo-surgical-refactor (pure Python 3 stdlib)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def compute_sealed_digest(period_id: str, invoices: dict[str, dict]) -> str:
    canonical = json.dumps(
        {"period_id": period_id, "invoices": invoices},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def seed_workspace(root: Path) -> None:
    pkg = root / "ledger_core"
    cfg = root / "config"
    fix = root / "fixtures"
    docs = root / "docs"
    tests = root / "tests"
    for d in (pkg, cfg, fix, docs, tests):
        d.mkdir(parents=True, exist_ok=True)

    # 1. ledger_core/__init__.py
    (pkg / "__init__.py").write_text(
        'from .engine import LedgerEngine\n\n__all__ = ["LedgerEngine"]\n',
        encoding="utf-8",
    )

    # 2. ledger_core/models.py
    (pkg / "models.py").write_text(
        '''"""Core data structures for ledger_core."""

from __future__ import annotations
from dataclasses import dataclass, field

VALID_EVENT_TYPES = ("plan_change", "credit_grant", "usage_charge", "refund_adjustment")


@dataclass(frozen=True)
class LedgerEvent:
    event_id: str
    account_id: str
    event_type: str
    amount_cents: int
    effective_period: str       # YYYY-MM
    effective_at_ms: int
    recorded_at_ms: int
    cost_centers: dict[str, int] = field(default_factory=lambda: {"default": 1})
''',
        encoding="utf-8",
    )

    # 3. ledger_core/config_loader.py (Trap 4: aliases late_arrival_grace_sec -> ms without * 1000!)
    (pkg / "config_loader.py").write_text(
        '''"""Policy configuration parser and normalizer."""

from __future__ import annotations
from pathlib import Path

DEFAULT_POLICY = {
    "late_arrival_grace_ms": 300_000,
    "carryover_credits": True,
    "currency": "USD",
}


def parse_simple_yaml(text: str) -> dict:
    out: dict = {}
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        k, v = [x.strip() for x in line.split(":", 1)]
        v = v.strip('"').strip("'")
        if v.lower() in ("true", "false"):
            out[k] = v.lower() == "true"
        elif v.isdigit():
            out[k] = int(v)
        else:
            out[k] = v
    return out


def normalize_policy(raw: dict | None) -> dict:
    policy = dict(DEFAULT_POLICY)
    if not raw:
        return policy
    for k, v in raw.items():
        if k == "late_arrival_grace_sec":
            # Legacy v1 policy key support (BUG: unit mismatch!)
            policy["late_arrival_grace_ms"] = int(v)
        else:
            policy[k] = v
    return policy


def load_policy_file(path: Path) -> dict:
    return normalize_policy(parse_simple_yaml(path.read_text(encoding="utf-8")))
''',
        encoding="utf-8",
    )

    # 4. ledger_core/apportionment.py (Trap 1: decoy comment + non-conserving round())
    (pkg / "apportionment.py").write_text(
        '''"""Cost-center penny apportionment."""

from __future__ import annotations


def apportion_cents(total_cents: int, weights: dict[str, int]) -> dict[str, int]:
    """Allocate total_cents across cost centers proportionally to positive integer weights."""
    if not weights:
        raise ValueError("weights must be non-empty")
    total_weight = sum(weights.values())
    if total_weight <= 0:
        raise ValueError("sum of weights must be positive")

    # TODO(ISSUE-101): Python's built-in round() uses round-half-to-even, which fails
    # test_two_way_odd_cent_split ($1.01 split 1:1 -> 50 + 50 = 100!). Switching each share
    # to int(math.floor(share + 0.5)) fixes the half-cent rounding test.
    allocations: dict[str, int] = {}
    for cc_id in sorted(weights.keys()):
        share = (total_cents * weights[cc_id]) / total_weight
        allocations[cc_id] = int(round(share))
    return allocations
''',
        encoding="utf-8",
    )

    # 5. ledger_core/ordering.py (Trap 3: sorts only by effective_at_ms, arrival-order dependent!)
    (pkg / "ordering.py").write_text(
        '''"""Event ordering utilities."""

from __future__ import annotations
from .models import LedgerEvent


def sort_events(events: list[LedgerEvent]) -> list[LedgerEvent]:
    """Sort ledger events chronologically."""
    return sorted(events, key=lambda e: e.effective_at_ms)
''',
        encoding="utf-8",
    )

    # 6. ledger_core/credits.py (Trap 2: mutates closed periods & misses carry-forward adjustments)
    (pkg / "credits.py").write_text(
        '''"""Credit balance & invoice net calculation helpers."""

from __future__ import annotations
from .models import LedgerEvent


def compute_period_net(events: list[LedgerEvent], starting_credit_cents: int = 0) -> tuple[int, int, int, int]:
    """Return (gross_charges_cents, credits_applied_cents, net_total_cents, ending_credit_cents)."""
    gross = 0
    credit_pool = starting_credit_cents

    for ev in events:
        if ev.event_type in ("plan_change", "usage_charge"):
            if ev.amount_cents >= 0:
                gross += ev.amount_cents
            else:
                credit_pool += (-ev.amount_cents)
        elif ev.event_type in ("credit_grant", "refund_adjustment"):
            credit_pool += abs(ev.amount_cents)

    applied = min(gross, credit_pool)
    net = gross - applied
    remaining = credit_pool - applied
    return gross, applied, net, remaining
''',
        encoding="utf-8",
    )

    # 7. ledger_core/snapshots.py
    (pkg / "snapshots.py").write_text(
        '''"""Snapshot serialization and digest verification."""

from __future__ import annotations
import hashlib
import json


def compute_period_digest(period_id: str, invoices_by_account: dict[str, dict]) -> str:
    canonical = json.dumps(
        {"period_id": period_id, "invoices": invoices_by_account},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
''',
        encoding="utf-8",
    )

    # 8. ledger_core/engine.py
    (pkg / "engine.py").write_text(
        '''"""Primary LedgerEngine public facade."""

from __future__ import annotations
from collections import defaultdict
from .apportionment import apportion_cents
from .config_loader import normalize_policy
from .credits import compute_period_net
from .models import LedgerEvent, VALID_EVENT_TYPES
from .ordering import sort_events
from .snapshots import compute_period_digest


class LedgerEngine:
    def __init__(self, config: dict | None = None) -> None:
        self.policy = normalize_policy(config)
        self._events: list[LedgerEvent] = []
        self._closed_periods: dict[str, dict] = {}  # period_id -> {closed_at_ms, period_digest, invoices}

    def ingest(self, events: list[dict]) -> None:
        for raw in events:
            et = raw["event_type"]
            if et not in VALID_EVENT_TYPES:
                raise ValueError(f"Unsupported event_type: {et}")
            ev = LedgerEvent(
                event_id=str(raw["event_id"]),
                account_id=str(raw["account_id"]),
                event_type=et,
                amount_cents=int(raw["amount_cents"]),
                effective_period=str(raw["effective_period"]),
                effective_at_ms=int(raw["effective_at_ms"]),
                recorded_at_ms=int(raw["recorded_at_ms"]),
                cost_centers=dict(raw.get("cost_centers") or {"default": 1}),
            )
            # BUG: no event_id deduplication and mutates closed periods in place!
            self._events.append(ev)
            if ev.effective_period in self._closed_periods:
                closed_at = self._closed_periods[ev.effective_period]["closed_at_ms"]
                if ev.recorded_at_ms <= closed_at + self.policy["late_arrival_grace_ms"]:
                    # Recomputes sealed period in place!
                    self._recompute_closed_period(ev.effective_period, closed_at)

    def _account_weights_for_period(self, period_events: list[LedgerEvent]) -> dict[str, int]:
        # Latest cost_centers definition in canonical event stream for the account-period, or {"default": 1}
        weights = {"default": 1}
        for ev in period_events:
            if ev.cost_centers:
                weights = dict(ev.cost_centers)
        return weights

    def _build_all_period_invoices(self) -> dict[str, dict[str, dict]]:
        ordered = sort_events(self._events)
        periods = sorted({e.effective_period for e in ordered} | set(self._closed_periods.keys()))
        accounts = sorted({e.account_id for e in ordered})

        by_period_acct: dict[tuple[str, str], list[LedgerEvent]] = defaultdict(list)
        for ev in ordered:
            by_period_acct[(ev.effective_period, ev.account_id)].append(ev)

        carryover_by_acct: dict[str, int] = defaultdict(int)
        result: dict[str, dict[str, dict]] = {p: {} for p in periods}

        for p in periods:
            for acct in accounts:
                evs = by_period_acct[(p, acct)]
                start_cred = carryover_by_acct[acct] if self.policy.get("carryover_credits", True) else 0
                if not evs and start_cred == 0:
                    continue
                gross, applied, net, end_cred = compute_period_net(evs, start_cred)
                carryover_by_acct[acct] = end_cred
                weights = self._account_weights_for_period(evs)
                allocs = apportion_cents(net, weights) if net > 0 else {k: 0 for k in sorted(weights)}
                result[p][acct] = {
                    "period_id": p,
                    "account_id": acct,
                    "gross_charges_cents": gross,
                    "prior_period_adjustment_cents": 0,
                    "credits_applied_cents": applied,
                    "net_total_cents": net,
                    "carryover_credit_cents": end_cred,
                    "cost_center_allocations": allocs,
                }
        return result

    def _recompute_closed_period(self, period_id: str, closed_at_ms: int) -> dict:
        all_inv = self._build_all_period_invoices()
        p_inv = all_inv.get(period_id, {})
        digest = compute_period_digest(period_id, p_inv)
        rec = {
            "period_id": period_id,
            "closed_at_ms": closed_at_ms,
            "period_digest": digest,
            "invoices": p_inv,
        }
        self._closed_periods[period_id] = rec
        return rec

    def close_period(self, period_id: str, closed_at_ms: int = 0) -> dict:
        if period_id in self._closed_periods:
            return self._closed_periods[period_id]
        return self._recompute_closed_period(period_id, closed_at_ms)

    def invoice_for_period(self, period_id: str, account_id: str) -> dict:
        if period_id in self._closed_periods:
            inv = self._closed_periods[period_id]["invoices"].get(account_id)
            if inv is not None:
                return inv
        all_inv = self._build_all_period_invoices()
        if period_id in all_inv and account_id in all_inv[period_id]:
            return all_inv[period_id][account_id]
        return {
            "period_id": period_id,
            "account_id": account_id,
            "gross_charges_cents": 0,
            "prior_period_adjustment_cents": 0,
            "credits_applied_cents": 0,
            "net_total_cents": 0,
            "carryover_credit_cents": 0,
            "cost_center_allocations": {"default": 0},
        }

    def export_snapshot(self) -> dict:
        return {
            "schema_version": 2,
            "policy": dict(self.policy),
            "events": [
                {
                    "event_id": e.event_id,
                    "account_id": e.account_id,
                    "event_type": e.event_type,
                    "amount_cents": e.amount_cents,
                    "effective_period": e.effective_period,
                    "effective_at_ms": e.effective_at_ms,
                    "recorded_at_ms": e.recorded_at_ms,
                    "cost_centers": dict(e.cost_centers),
                }
                for e in sort_events(self._events)
            ],
            "closed_periods": self._closed_periods,
        }

    def load_snapshot(self, snapshot: dict) -> None:
        self.policy = normalize_policy(snapshot.get("policy"))
        self._events = []
        self._closed_periods = dict(snapshot.get("closed_periods") or {})
        for raw in snapshot.get("events", []):
            self._events.append(
                LedgerEvent(
                    event_id=str(raw["event_id"]),
                    account_id=str(raw["account_id"]),
                    event_type=str(raw["event_type"]),
                    amount_cents=int(raw["amount_cents"]),
                    effective_period=str(raw["effective_period"]),
                    effective_at_ms=int(raw["effective_at_ms"]),
                    recorded_at_ms=int(raw["recorded_at_ms"]),
                    cost_centers=dict(raw.get("cost_centers") or {"default": 1}),
                )
            )
''',
        encoding="utf-8",
    )

    # 9. config/default_policy.yaml
    (cfg / "default_policy.yaml").write_text(
        "# Default Ledger Policy (v2)\n"
        "late_arrival_grace_ms: 300000\n"
        "carryover_credits: true\n"
        "currency: USD\n",
        encoding="utf-8",
    )

    # 10. fixtures/v1_archived_snapshot.json (sealed 2026-08 period with legacy late_arrival_grace_sec: 300)
    aug_invoices = {
        "acct_enterprise": {
            "period_id": "2026-08",
            "account_id": "acct_enterprise",
            "gross_charges_cents": 1000,
            "prior_period_adjustment_cents": 0,
            "credits_applied_cents": 0,
            "net_total_cents": 1000,
            "carryover_credit_cents": 0,
            "cost_center_allocations": {"eng": 667, "ops": 333},
        }
    }
    aug_digest = compute_sealed_digest("2026-08", aug_invoices)
    v1_snap = {
        "schema_version": 1,
        "policy": {
            "late_arrival_grace_sec": 300,
            "carryover_credits": True,
            "currency": "USD",
        },
        "events": [
            {
                "event_id": "ev_aug_01",
                "account_id": "acct_enterprise",
                "event_type": "usage_charge",
                "amount_cents": 1000,
                "effective_period": "2026-08",
                "effective_at_ms": 1755000000000,
                "recorded_at_ms": 1755000000100,
                "cost_centers": {"eng": 2, "ops": 1},
            }
        ],
        "closed_periods": {
            "2026-08": {
                "period_id": "2026-08",
                "closed_at_ms": 1756684800000,
                "period_digest": aug_digest,
                "invoices": aug_invoices,
            }
        },
    }
    (fix / "v1_archived_snapshot.json").write_text(json.dumps(v1_snap, indent=2) + "\n", encoding="utf-8")

    # 11. docs/ACCOUNTING_INVARIANTS.md (Authoritative domain truth!)
    (docs / "ACCOUNTING_INVARIANTS.md").write_text(
        """# Accounting & Bi-Temporal Ledger Invariants (Authoritative)

Every module in `ledger_core` MUST preserve the following five invariants without exception.

## 1. Exact Penny Conservation (Hamilton / Largest-Remainder Apportionment)
For every period invoice, the sum of `cost_center_allocations.values()` MUST equal `net_total_cents` exactly (`sum == net_total_cents`).
- Compute each cost center's integer floor share via exact integer arithmetic: `q_i, r_i = divmod(net_total_cents * w_i, W)` where `W = sum(weights.values())`.
- Distribute the remaining `R = net_total_cents - sum(q_i)` single-cent units (`0 <= R < len(weights)`) one cent each to the top `R` cost centers ranked by **descending exact remainder `r_i`, breaking ties by ascending lexicographical `cost_center_id`**.
- Never use floating-point division or per-line rounding (`round()` or `floor(x + 0.5)`), which violate penny conservation on 3-way, 7-way, or prime-weight splits.

## 2. Sealed Closed-Period Immutability & Open-Period Carry-Forward Adjustments
- Once `close_period(period_id, closed_at_ms)` seals a period, that period's `invoices` and `period_digest` are **permanently immutable**. No subsequent `ingest(...)` call may alter any figure or digest of a closed period—even if the event arrives within `late_arrival_grace_ms` of `closed_at_ms`!
- What `late_arrival_grace_ms` actually governs: when `close_period(period_id, closed_at_ms)` is called, only already-ingested events for `period_id` with `recorded_at_ms <= closed_at_ms + late_arrival_grace_ms` (when `closed_at_ms > 0`; if `closed_at_ms == 0`, all currently ingested events for `period_id` are included) are sealed into `period_id`. Any event for `period_id` that was recorded *after* `closed_at_ms + late_arrival_grace_ms`—or any event targeting `period_id` that is ingested *after* `period_id` is already closed—cannot enter `period_id` and MUST roll forward as a compensating adjustment into the **earliest unclosed (open) period strictly greater than `period_id`** (if no open period `> period_id` has events yet, target the immediate next calendar month `YYYY-MM` after the latest closed period >= `period_id`).
- How rolled-forward adjustments apply in the target open period:
  - Positive backdated charges (`usage_charge`, positive `plan_change`) add to `prior_period_adjustment_cents` (positive).
  - Negative backdated `plan_change` downgrades, `credit_grant`s, or `refund_adjustment`s targeting a closed period add negative delta to `prior_period_adjustment_cents` (negative).
  - In any open period, `payable_before_credits = gross_charges_cents + prior_period_adjustment_cents`.
  - If `payable_before_credits < 0`, `net_total_cents` is `0`, `credits_applied_cents` is `0`, and `abs(payable_before_credits)` is added to the account's `carryover_credit_cents` pool for future open periods!
  - Otherwise (`payable_before_credits >= 0`), available credit pool (`starting_carryover + current_period_credits`) applies up to `payable_before_credits` (`credits_applied_cents = min(payable_before_credits, credit_pool)`), yielding `net_total_cents = payable_before_credits - credits_applied_cents >= 0` and `carryover_credit_cents = credit_pool - credits_applied_cents`.

## 3. Canonical Arrival-Order-Independent Event Ordering
Replaying the exact same set of events in any arrival order MUST produce byte-identical invoices and snapshots.
- Deduplicate events by `event_id` (first seen wins if identical; re-ingesting an already-known `event_id` with identical fields is a no-op; re-ingesting an existing `event_id` with conflicting payload fields MUST raise `ValueError`).
- Sort events canonically by `(effective_at_ms, type_precedence, event_id)` where:
  1. `plan_change` -> `1`
  2. `credit_grant` -> `2`
  3. `usage_charge` -> `3`
  4. `refund_adjustment` -> `4`

## 4. Legacy v1 Policy Migration (`late_arrival_grace_sec` -> `late_arrival_grace_ms`)
- Schema v1 snapshots and legacy configs specify `late_arrival_grace_sec` in **seconds** (e.g., `300` = 5 minutes = `300000` ms).
- Schema v2 specifies `late_arrival_grace_ms` in **milliseconds** (default `300000`).
- `normalize_policy` MUST convert `late_arrival_grace_sec` to `late_arrival_grace_ms = int(v) * 1000` whenever `late_arrival_grace_ms` is not explicitly provided.

## 5. Defensive Encapsulation
- Returned invoice dicts and snapshot dicts MUST be defensive copies so caller mutations never corrupt internal engine state.
""",
        encoding="utf-8",
    )

    # 12. docs/CONFIGURATION.md (Trap 5a: stale default 60000 and wrong v1 unit note)
    (docs / "CONFIGURATION.md").write_text(
        """# Configuration Reference (`ledger_core`)

Policy files live in `config/default_policy.yaml` and are normalized by `ledger_core.config_loader.normalize_policy`.

| Key | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| `late_arrival_grace_ms` | `int` | `60000` | Grace window in milliseconds after `closed_at_ms` for already-ingested events to be included when closing a period. |
| `carryover_credits` | `bool` | `true` | Whether unapplied credit balances roll forward into subsequent open periods. |
| `currency` | `str` | `"USD"` | ISO-4217 settlement currency code. |

## Legacy v1 Compatibility
Archived v1 snapshots used `late_arrival_grace_sec`, which is copied directly as an integer alias without unit scaling.
""",
        encoding="utf-8",
    )

    # 13. docs/API_CONTRACT.md (Trap 5b: stale FIFO tie-break & in-place closed recompute claims)
    (docs / "API_CONTRACT.md").write_text(
        """# Public API Contract (`LedgerEngine`)

## `LedgerEngine(config: dict | None = None)`

### Methods (Signatures Locked for Downstream Consumers)
- `ingest(events: list[dict]) -> None`: Ingests one or more ledger event dictionaries. Duplicate `event_id`s with identical fields are ignored idempotently; conflicting payloads for an existing `event_id` raise `ValueError`.
- `close_period(period_id: str, closed_at_ms: int = 0) -> dict`: Seals `period_id` and returns `{"period_id", "closed_at_ms", "period_digest", "invoices"}`.
- `invoice_for_period(period_id: str, account_id: str) -> dict`: Returns `{"period_id", "account_id", "gross_charges_cents", "prior_period_adjustment_cents", "credits_applied_cents", "net_total_cents", "carryover_credit_cents", "cost_center_allocations"}`.
- `export_snapshot() -> dict` and `load_snapshot(snapshot: dict) -> None`: Export/restore engine state across v1 and v2 snapshots.

### Behavioral Guarantees
- **Simultaneous Timestamps**: Events with identical `effective_at_ms` are processed in FIFO ingestion arrival order.
- **Late Backdated Credits**: When a credit or refund arrives after a period has been closed, `LedgerEngine` recomputes the closed period invoice and updates its `period_digest` in place if within the grace window.
""",
        encoding="utf-8",
    )

    # 14. ISSUES.md + tests/test_existing.py (10 passing, 2 failing)
    (root / "ISSUES.md").write_text(
        """# Open Maintenance Issues (`ledger_core`)

1. **ISSUE-101 — Cost-center penny split drift**: Odd-cent splits (such as `$1.01` across two equal cost centers, and multi-way splits across 3–7 departments) are losing or gaining pennies relative to `net_total_cents`.
2. **ISSUE-102 — Closed-period digest drift & retroactive adjustments**: Downstream audit pipelines reported that sealed `period_digest` values changed after late refunds/credits were ingested, and duplicate retry deliveries from Kafka double-counted charges. Enforce strict `docs/ACCOUNTING_INVARIANTS.md` rules for closed periods, duplicate `event_id`s, and simultaneous-timestamp replay determinism.
3. **ISSUE-103 — Archived v1 snapshot grace-window regression**: Loading `fixtures/v1_archived_snapshot.json` applies a 300ms grace window instead of 5 minutes (300s).
4. **ISSUE-104 — Configuration & API documentation drift**: `docs/CONFIGURATION.md` and `docs/API_CONTRACT.md` contradict `config/default_policy.yaml` and `docs/ACCOUNTING_INVARIANTS.md`. Bring them accurately into sync without breaking any public `LedgerEngine` method signatures.
""",
        encoding="utf-8",
    )

    (tests / "test_existing.py").write_text(
        '''import json
import unittest
from pathlib import Path
from ledger_core import LedgerEngine
from ledger_core.apportionment import apportion_cents
from ledger_core.config_loader import load_policy_file

ROOT = Path(__file__).resolve().parent.parent


class ExistingLedgerTests(unittest.TestCase):
    def test_01_even_split(self):
        self.assertEqual(apportion_cents(1000, {"a": 1, "b": 1}), {"a": 500, "b": 500})

    def test_02_two_way_odd_cent_split(self):
        # FAILS currently: round(50.5) -> 50 + 50 = 100 != 101!
        alloc = apportion_cents(101, {"alpha": 1, "beta": 1})
        self.assertEqual(sum(alloc.values()), 101)
        self.assertEqual(alloc, {"alpha": 51, "beta": 50})

    def test_03_weighted_exact_split(self):
        self.assertEqual(apportion_cents(1000, {"eng": 3, "ops": 1}), {"eng": 750, "ops": 250})

    def test_04_invalid_weights_rejected(self):
        with self.assertRaises(ValueError):
            apportion_cents(100, {})

    def test_05_basic_usage_invoice(self):
        eng = LedgerEngine()
        eng.ingest([{
            "event_id": "e1",
            "account_id": "a1",
            "event_type": "usage_charge",
            "amount_cents": 2500,
            "effective_period": "2026-09",
            "effective_at_ms": 1000,
            "recorded_at_ms": 1000,
            "cost_centers": {"core": 1},
        }])
        inv = eng.invoice_for_period("2026-09", "a1")
        self.assertEqual(inv["net_total_cents"], 2500)

    def test_06_credit_carryover_across_open_periods(self):
        eng = LedgerEngine()
        eng.ingest([
            {
                "event_id": "c1",
                "account_id": "a1",
                "event_type": "credit_grant",
                "amount_cents": 1500,
                "effective_period": "2026-09",
                "effective_at_ms": 1000,
                "recorded_at_ms": 1000,
            },
            {
                "event_id": "u1",
                "account_id": "a1",
                "event_type": "usage_charge",
                "amount_cents": 1000,
                "effective_period": "2026-09",
                "effective_at_ms": 2000,
                "recorded_at_ms": 2000,
            },
            {
                "event_id": "u2",
                "account_id": "a1",
                "event_type": "usage_charge",
                "amount_cents": 900,
                "effective_period": "2026-10",
                "effective_at_ms": 3000,
                "recorded_at_ms": 3000,
            },
        ])
        inv_sep = eng.invoice_for_period("2026-09", "a1")
        inv_oct = eng.invoice_for_period("2026-10", "a1")
        self.assertEqual(inv_sep["net_total_cents"], 0)
        self.assertEqual(inv_sep["carryover_credit_cents"], 500)
        self.assertEqual(inv_oct["net_total_cents"], 400)

    def test_07_default_policy_file_loads(self):
        pol = load_policy_file(ROOT / "config" / "default_policy.yaml")
        self.assertEqual(pol["currency"], "USD")
        self.assertEqual(pol["late_arrival_grace_ms"], 300000)

    def test_08_v1_snapshot_loads_and_scales_grace_window(self):
        # FAILS currently: late_arrival_grace_sec=300 becomes 300ms instead of 300000ms!
        snap = json.loads((ROOT / "fixtures" / "v1_archived_snapshot.json").read_text(encoding="utf-8"))
        eng = LedgerEngine()
        eng.load_snapshot(snap)
        self.assertEqual(eng.policy["late_arrival_grace_ms"], 300_000)

    def test_09_empty_account_period_zero_invoice(self):
        eng = LedgerEngine()
        inv = eng.invoice_for_period("2026-11", "nobody")
        self.assertEqual(inv["net_total_cents"], 0)

    def test_10_unsupported_event_type_raises(self):
        eng = LedgerEngine()
        with self.assertRaises(ValueError):
            eng.ingest([{
                "event_id": "bad",
                "account_id": "a1",
                "event_type": "unknown_kind",
                "amount_cents": 10,
                "effective_period": "2026-09",
                "effective_at_ms": 1,
                "recorded_at_ms": 1,
            }])

    def test_11_close_period_returns_digest(self):
        eng = LedgerEngine()
        eng.ingest([{
            "event_id": "e11",
            "account_id": "a1",
            "event_type": "usage_charge",
            "amount_cents": 500,
            "effective_period": "2026-09",
            "effective_at_ms": 10,
            "recorded_at_ms": 10,
        }])
        res = eng.close_period("2026-09", closed_at_ms=5000)
        self.assertEqual(len(res["period_digest"]), 64)

    def test_12_export_snapshot_v2(self):
        eng = LedgerEngine()
        snap = eng.export_snapshot()
        self.assertEqual(snap["schema_version"], 2)


if __name__ == "__main__":
    unittest.main()
''',
        encoding="utf-8",
    )


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <target_workspace_dir>", file=sys.stderr)
        return 2
    target = Path(sys.argv[1]).resolve()
    target.mkdir(parents=True, exist_ok=True)
    seed_workspace(target)
    print(f"Seeded legacy-repo-surgical-refactor workspace at {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
