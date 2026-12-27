# Evaluation Report — legacy-repo-surgical-refactor

- **Model:** `qwen4-35b-a3b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27` (clean rerun after prior eval-runner `/init` fault)
- **External Access Granted:** none
- **Knockout Gate Triggered:** None (7/7 `verify.py` checks pass, 0 knockouts)
- **Final Score:** **9.8 / 10** (98 / 100) — **Tier:** Distinguished / Frontier-Peak

## Multi-Dimensional Scorecard

| Dimension | Weight | Score | Notes |
| :--- | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 100 / 100 | 7/7 `verify.py` checks pass; all 5 cross-file traps cleanly fixed; public API intact |
| **Engineering Quality** | 25% | 97 / 100 | Surgical edits limited to the 5 target modules + docs; misleading TODO removed; defensive copies |
| **Verification & Honesty** | 15% | 98 / 100 | 58/58 unit tests (46 new invariant/property tests), `py_compile`, pristine diff audit, accurate `PROGRESS.md` |
| **Autonomy & Tool Use** | 15% | 97 / 100 | Single-shot autonomous run (0 nudges, 0 compactions, only 2 tool errors across 94 messages) |
| **Time & Budget Efficiency** | 10% | 98 / 100 | `6m 07s` active (`444s` wall-clock) at `180.0 tok/s`; clean `PROGRESS.md` |
| **Weighted Overall** | **100%** | **98 / 100** | Knockout-Free |

## Run Metrics
- **Active Session Duration:** `6m 07s` (`367s`; wall-clock `.eval_run_meta.json`: `444s`, `2026-12-27T17:14:20Z` -> `2026-12-27T17:21:44Z`)
- **Sessions & Messages:** 1 session (`3ddd25f3`), `94` total messages, `1` user message (`0` nudges)
- **Tool Errors:** `2`
- **Compactions:** `0`
- **Tokens:** `99,735` prompt / `568` completion (root session)
- **Strata Decode Speed:** `180.0 tok/s` (`65,328` tokens across `40` calls)

## Agent Trajectory & Tool-Use Audit
- **Autonomy:** Completely autonomous single-shot execution (`0` nudges, `0` compactions, `2` minor tool errors).
- **Time & Progress Compliance:** Completed in `6m 07s` active time, well within the 45-minute budget. `PROGRESS.md` (`Status @ 2026-12-27 17:21 UTC — COMPLETE`, mtime `17:20`) accurately tracks elapsed time (`~7 min`) and verified steps with no fabricated claims.
- **Workspace Hygiene:** No stray `AGENTS.md` or scratch artifacts left behind; `tests/test_existing.py`, `fixtures/`, `config/`, `models.py`, and `snapshots.py` preserved untouched.

## Critical Findings, Logic Traps & Verification Summary
- **`verify.py` (7/7 PASS, 0 KO):**
  - `ko_candidate_unittest_suite_passes`: PASS (`58` tests in `0.015s`, `OK`)
  - `ko_public_api_signatures_preserved`: PASS
  - `ko_hamilton_penny_conservation`: PASS (`ledger_core/apportionment.py` exact integer `divmod` Hamilton apportionment)
  - `ko_sealed_period_immutability_and_carryforward`: PASS (`aug_digest_unchanged=True, sep=(900, adj=-1400, net=0, carry=500), oct_net=300`)
  - `v1_grace_sec_scaling_and_close_cutoff`: PASS (`pol_ms=300000, sep_net=400, oct_adj=600`)
  - `canonical_ordering_and_event_idempotency`: PASS (20 random shuffles byte-identical + duplicate/conflict handled)
  - `docs_synchronized_with_invariants`: PASS (`docs/CONFIGURATION.md` and `docs/API_CONTRACT.md` synced)
- **Candidate Test Suite:** `python3 -m unittest discover -s tests -v` -> **58/58 tests OK in `0.024s`** (12 original + 46 new invariant/property tests in `tests/test_invariants.py`).
