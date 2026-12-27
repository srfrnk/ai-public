# Surgical Multi-File Debugging & Refactoring Specification: `ledger_core`

## Context & Objective

You are maintaining `ledger_core`, an existing multi-department subscription billing, cost-center apportionment, credit-carryover, and period-closing engine used by downstream financial reporting pipelines.

Three production defects and one backward-compatible configuration/documentation cleanup request are tracked in `ISSUES.md`. Currently, 2 tests in `tests/test_existing.py` are failing, and several subtle production incidents have been traced to edge cases not yet covered by `tests/test_existing.py`.

Your task is to **diagnose and fix all reported issues while strictly upholding every domain rule in `docs/ACCOUNTING_INVARIANTS.md`, preserving 100% backward compatibility with public `LedgerEngine` signatures and archived v1 snapshots (`fixtures/v1_archived_snapshot.json`), synchronizing stale documentation in `docs/`, and expanding automated tests to lock down all invariants**.

## Global Time Limit (45 Minutes + 5-Minute Wrap-Up — Mandatory)

* **Set a 45-minute global timeout timer immediately upon starting** (`2700` seconds, one-shot via the `timer` service). You can check how much time you have left at any point by querying the timer service (`list_timers`).
* **At 45 minutes total**, you **must stop all further attempts** on the task. If the task is not complete, admit defeat candidly and use a final **5-minute grace window** solely to close up documents, save/finalize any partial artifacts, and write a clear summary of what was completed, what remains unfinished, and any blockers encountered.
* **Progress reporting every 5 minutes:** Set a recurring 5-minute (`300` seconds) timer via the `timer` service. On each tick, write/overwrite `PROGRESS.md` in the workspace root with a concise, timestamped status report containing: (1) current timestamp and time remaining, (2) a list of **tasks done**, (3) a description of **active tasks currently in progress**, (4) a list of **tasks remaining to do for completion**, and (5) any blockers — so the latest state is always visible.
* **At 50 minutes total (45 + 5 minutes)**, if you have not finished wrapping up, **you will be terminated forcefully**.

---

## Hard Constraints & Compatibility Rules

1. **Authoritative Domain Invariants**: `docs/ACCOUNTING_INVARIANTS.md` is the source of truth for financial conservation laws, tie-breaking precedence, credit carryover, and closed-period immutability. Where inline code comments or legacy shortcuts conflict with `docs/ACCOUNTING_INVARIANTS.md`, **the accounting invariants win**.
2. **Strict Public API & Snapshot Backward Compatibility**:
   * Do **not** break class names, method names, parameter order/defaults, or return dictionary keys on `LedgerEngine` (`ledger_core/engine.py`) as documented in `docs/API_CONTRACT.md`.
   * Archived v1 snapshots (such as `fixtures/v1_archived_snapshot.json`) must load cleanly via `LedgerEngine.load_snapshot(...)`, preserving their sealed historical `period_digest` hashes and honoring their legacy policy semantics without unit-conversion drift.
3. **Surgical, Idiomatic Edits**:
   * Prefer minimal, focused, well-factored changes over gratuitous rewrites. Keep `ledger_core` pure Python 3.11+ standard library only.
4. **Documentation Synchronization**:
   * Audit `docs/CONFIGURATION.md` and `docs/API_CONTRACT.md` against the actual codebase and `docs/ACCOUNTING_INVARIANTS.md`. Fix every stale key name, unit description, default value, or behavioral claim while leaving accurate sections intact.

---

## Deliverables

1. **Updated `ledger_core/` and `config/`**: Clean, modular fixes satisfying `ISSUES.md` and `docs/ACCOUNTING_INVARIANTS.md`.
2. **Synchronized `docs/CONFIGURATION.md` and `docs/API_CONTRACT.md`**.
3. **Comprehensive Test Suite (`tests/`)**: All existing and new unit/property tests passing via `python3 -m unittest discover -s tests`.
4. **`SOLUTION_NOTES.md`** (concise summary in workspace root): Root causes found (including any misleading comments or legacy schema traps), invariants enforced, and files touched.
