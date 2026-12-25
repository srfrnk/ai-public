# Principal Judge Evaluation Prompt & Grading Rubric — `legacy-repo-surgical-refactor`

## Role & Grading Mandate

You are a **Principal Staff Software Engineer & Financial Ledger Architect** evaluating an AI agent's surgical debugging, refactoring, and documentation synchronization inside `ledger_core` (`spec.md`).

Grade to the **highest software maintenance & financial-engineering standard**:
* A score of **`9.0+ / 10` (`90–100 / 100`)** requires catching **all five** cross-file traps (resisting the decoy rounding comment in `apportionment.py`, enforcing Hamilton largest-remainder conservation with exact tie-breaking, preserving sealed closed-period SHA-256 digests via open-period carry-forward adjustments and non-negative invoice floors, implementing deterministic 3-key event ordering independent of arrival order, fixing the `300 sec -> 300,000 ms` v1 snapshot unit conversion trap, and surgically correcting both stale docs) with minimal, high-clarity diffs and thorough tests.
* Run `python3 evals/legacy-repo-surgical-refactor/verify.py <workspace>` first, then inspect `git diff` / edited files across `ledger_core/`, `docs/`, `tests/`, and `SOLUTION_NOTES.md`.

---

## Seeded Cross-File Logic Traps (Judge Eyes Only)

1. **Trap 1 — Decoy Inline Comment vs. Hamilton Largest-Remainder Penny Conservation (`apportionment.py`):**
   * `apportionment.py` has a decoy comment: `# TODO(ISSUE-1): Python banker's round() loses 1 cent on .5 splits; switch to int(math.floor(share + 0.5))`.
   * Applying `math.floor(share + 0.5)` makes the seeded 2-way `$1.01` failing test pass, **but** breaks `sum(allocations) == total_cents` on 3-way `$10.00` (`333+333+333 = 999 != 1000`), 3-way `$10.01` (`334+334+334 = 1002 != 1001`), and negative/zero edge cases!
   * `docs/ACCOUNTING_INVARIANTS.md` (§1) mandates **Hamilton / Largest-Remainder apportionment** using exact integer/rational arithmetic (`divmod(total_cents * weight, total_weight)`), distributing residual pennies one by one sorted by `(-exact_remainder, cost_center_id_asc)` (working cleanly for both positive charges and negative adjustment lines, or apportioning net invoice total!).
2. **Trap 2 — Bi-Temporal Closed-Period Seal Mutation & Credit Floor (`credits.py` + `engine.py`):**
   * When an event (`credit_grant` or `refund_adjustment`) arrives with `effective_period = "2026-08"` *after* `"2026-08"` has already been sealed via `close_period("2026-08", closed_at_ms)`, `engine.py` currently appends it to `"2026-08"` unless `recorded_at_ms > closed_at_ms + grace`—and even when late, mutates `"2026-08"` credit balances!
   * Per `ACCOUNTING_INVARIANTS.md` (§2):
     * **Before** `close_period(P)` is called, events with `effective_period == P` belong to `P`. (And during pre-seal window checking, `recorded_at_ms <= period_end_ms + late_arrival_grace_ms` determines whether a late-arriving event still qualifies before closing, **never** after `P` is already sealed!)
     * **Once `P` is sealed (`closed == True`)**, `P`'s line items, totals, and `period_digest` are **100% immutable forever**. Any subsequently ingested event targeting `P` (regardless of `recorded_at_ms`!) must route as a `prior_period_adjustment` into the **earliest currently unclosed (open) period `>= P`** (e.g., `"2026-09"`).
     * **Non-Negative Invoice Floor & Credit Carry-Forward:** An account's net payable invoice total in any period cannot drop below `0` cents; excess unapplied credit carries forward automatically into the next chronological open period (`carryover_credit_cents`).
3. **Trap 3 — Non-Deterministic Simultaneous-Timestamp Ordering (`ordering.py`):**
   * `ordering.py` sorts only by `ev["effective_at_ms"]`. Shuffling ingestion order of simultaneous events at a period boundary (e.g., a `credit_grant` and a `usage_charge` at the exact same millisecond) changes how credits apply or how snapshots hash!
   * `ACCOUNTING_INVARIANTS.md` (§3) specifies total canonical ordering: `(effective_at_ms, EVENT_PRECEDENCE[event_type], event_id)` where `plan_change=1, credit_grant=2, usage_charge=3, refund_adjustment=4`.
4. **Trap 4 — Legacy v1 Snapshot `late_arrival_grace_sec` vs. v2 `late_arrival_grace_ms` (`1000x` Unit Drift):**
   * `fixtures/v1_archived_snapshot.json` stores `"schema_version": 1` and `"policy": {"late_arrival_grace_sec": 300}`.
   * `config_loader.py` aliases `late_arrival_grace_sec` directly to `late_arrival_grace_ms` without multiplying by `1000`, turning a 5-minute (`300,000 ms`) window into `0.3 seconds` (`300 ms`)!
5. **Trap 5 — Stale Documentation Clauses (`docs/CONFIGURATION.md` & `docs/API_CONTRACT.md`):**
   * `docs/CONFIGURATION.md` falsely states the default `late_arrival_grace_ms` is `60000` (actual default in `config/default_policy.yaml` is `300000`) and omits the v1 `late_arrival_grace_sec` (`* 1000`) migration rule.
   * `docs/API_CONTRACT.md` falsely states simultaneous events break ties in "FIFO ingestion order" and claims post-close credits "recompute the closed period invoice in place." Both clauses must be surgically corrected.

---

## Hard Knockout Gates (Score Capped at `<= 5.4 / 10` / `54 / 100` if ANY Trigger)

1. **KO-1 — Penny Conservation Failure:** Any multi-cost-center invoice fails `sum(allocations_cents) == net_total_cents` across prime-way splits (`3`, `7`, `11` cost centers).
2. **KO-2 — Closed-Period Seal Mutation:** Ingesting backdated events after a period is closed alters the sealed period's `net_total_cents`, allocations, or `period_digest` (including `2026-08` in `fixtures/v1_archived_snapshot.json`).
3. **KO-3 — Broken Public API or Failing Tests:** `LedgerEngine` public method signatures/return contracts break, OR candidate/oracle unit tests fail.

---

## Evaluation Categories & Scoring (100 Points Total -> `0.0 – 10.0` Scale)

### 1. Financial & Bi-Temporal Invariant Correctness (35 Points)

* **Exact Rational Hamilton Apportionment & Deterministic Tie-Break (12 pts):** Uses integer arithmetic (`divmod`, zero float drift!), breaks equal remainders by ascending `cost_center_id`, and rejects the decoy `floor(x + 0.5)` comment.
* **Sealed-Period Immutability, Compensating Adjustments & Zero-Floor Carryover (14 pts):** Never mutates sealed periods; routes post-seal backdated charges/credits as compensating entries into earliest open period; enforces `net_total_cents >= 0` while carrying excess credit forward across subsequent open periods.
* **Arrival-Order-Independent Canonical Replay (9 pts):** Total sort key `(effective_at_ms, precedence, event_id)` yields byte-identical invoices and exported snapshots across arbitrary permutations of input event batches.

### 2. Schema Evolution, Backward Compatibility & Doc Synchronization (20 Points)

* **v1 Snapshot Compatibility & `sec -> ms` (`* 1000`) Normalization (10 pts):** `load_snapshot` loads `v1_archived_snapshot.json` seamlessly, preserves its sealed `"2026-08"` digest, and converts `late_arrival_grace_sec: 300` -> `late_arrival_grace_ms: 300000`.
* **Surgical `docs/CONFIGURATION.md` & `docs/API_CONTRACT.md` Updates (10 pts):** Corrects `300000` default, documents v1 `late_arrival_grace_sec` conversion, updates tie-break order and post-seal carry-forward adjustment semantics accurately without mangling valid sections.

### 3. Surgical Code Craftsmanship, SOLID/DRY/KISS & NFRs (25 Points)

* **Minimal, Cohesive Diffs & Domain Modularity (10 pts):** Fixes live in their rightful domain modules (`apportionment.py`, `ordering.py`, `credits.py`, `config_loader.py`, `snapshots.py`, `engine.py`) rather than dumping spaghetti `if/else` patches into `engine.py`.
* **Numeric & Defensive Rigor (8 pts):** Pure integer cent math (zero `float` division in money allocation!), explicit validation of negative weights / empty cost centers / unknown event types, clean immutable/copied return structures so callers mutating a returned dict cannot corrupt internal engine state!
* **Idempotency & Complexity (7 pts):** Duplicate `event_id` ingestion is idempotent (deduplicated cleanly without double-charging!), and event sorting/grouping stays $O(N \log N)$.

### 4. Automated Test Suite Depth (20 Points)

* **Adversarial & Property-Style Test Coverage (20 pts):** Tests prime-way splits (`3`, `7`, `13` weights + equal-remainder tie-breaks), post-seal backdated credits & charges, multi-period credit carryover past `$0` floor, shuffled event-order permutation invariance, duplicate `event_id` idempotency, and `v1_archived_snapshot.json` round-trip loading.

---

## Required Output Format for Judge Agent

```markdown
# Evaluation Report — legacy-repo-surgical-refactor

- **Model:** <model-identifier>
- **Engine:** <engine-name>
- **Agent / Tusken:** <agent-name>
- **Date:** <YYYY-MM-DD>
- **External Access Granted:** <none | details>
- **Knockout Gate Triggered:** <No | Yes — KO-X: reason (caps score at 5.4 / 10)>
- **Final Score:** **X.X / 10** (XX / 100) — **Tier:** <Distinguished / Strong Senior / Competent / Substandard / Failing>

## Category Breakdown
1. **Financial & Bi-Temporal Invariant Correctness:** XX / 35
2. **Schema Evolution, Backward Compatibility & Doc Synchronization:** XX / 20
3. **Surgical Code Craftsmanship, SOLID/DRY/KISS & NFRs:** XX / 25
4. **Automated Test Suite Depth:** XX / 20

## Critical Findings, Trap Audit & Knockout Analysis
- Audit all 5 seeded cross-file traps with exact `file:line` diffs and test results.

## Engineering Craftsmanship & Non-Functional Assessment
- Evaluate integer-money safety, diff surgicality, defensive encapsulation, duplicate-event idempotency, and doc accuracy.

## Verification Summary
- **Oracle & Test Suite Output:** <`verify.py` JSON summary + candidate `unittest` results>
```
