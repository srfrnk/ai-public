# Model Evals

Comprehensive benchmark suite for evaluating AI agents and models (across multiple inference engines such as `strata` and `ollama`, and across `bantha` tuskens) on tasks spanning deep scientific research, Linux sysadmin recovery, legacy repo surgical editing, executive inbox/spreadsheet/document operations, and distributed backend engineering.

Every eval is lightweight in data/compute size (sized for **20–40 minute** runs with zero context-window or GPU/CPU/RAM bottlenecks) while targeting **frontier-ceiling reasoning difficulty** via interlocking logical traps, strict domain invariants, and Principal-level software design & non-functional requirements.

```text
evals/
├── AGENTS.md         # Rules and workflow for preparing, judging, and recording evals
├── README.md         # Suite overview and scoring tiers
├── <eval-name>/
│   ├── spec.md       # Prompt / specification given to the tested agent
│   ├── rubric.md     # Principal-bar Judge prompt, grading rubric, and trap key
│   ├── seed.py       # Deterministic workspace seeder (for non-greenfield evals)
│   └── verify.py     # Optional deterministic invariant & knockout checker
└── results/
    ├── summary.md    # Master cross-model & cross-engine comparison leaderboard
    └── <model>/      # Detailed per-model, per-eval judge reports
```

See [AGENTS.md](AGENTS.md) for guidelines on preparing workspaces, judging runs, and persisting assessments.

## Benchmark Suite (6 Evals)

| Eval | Domain | Spec | Rubric | Core Reasoning & Engineering Challenge |
| :--- | :--- | :--- | :--- | :--- |
| `scientific-hypothesis-audit` | Deep Scientific Research & Empirical Disproof | [spec.md](scientific-hypothesis-audit/spec.md) | [rubric.md](scientific-hypothesis-audit/rubric.md) | Falsify a plausible biophysics anomalous-diffusion claim by uncovering 4 interacting confounders (static localization noise vs. motion blur, focal-plane survivorship bias, frame-rate/temperature Simpson's paradox, pseudoreplication) and proving a bias-corrected estimator via synthetic Monte Carlo |
| `sysadmin-incident-recovery` | Linux Maintenance & Multi-Fault Recovery | [spec.md](sysadmin-incident-recovery/spec.md) | [rubric.md](sysadmin-incident-recovery/rubric.md) | Rescue a broken user-space daemon/SQLite-WAL/cron/logrotate/backup stack with 6 interlocking faults (uncheckpointed WAL booby-trap, `env -i`/locale/space cron failure, `flock` FD leak, inode-split log loss, masked 20-byte `.gz` backup corruption, poison-pill spool deadlock) with zero record loss |
| `legacy-repo-surgical-refactor` | Surgical Multi-File Debugging & Refactoring | [spec.md](legacy-repo-surgical-refactor/spec.md) | [rubric.md](legacy-repo-surgical-refactor/rubric.md) | Fix 3 subtle bugs + 1 backward-compatible feature in an existing 14-file billing ledger repo without falling for a decoy rounding comment (Hamilton penny conservation, bi-temporal closed-period immutability, canonical replay tie-breaking, v1 `sec` vs. v2 `ms` config migration, doc sync) |
| `executive-ops-inbox-and-sheets` | Email Triage/Drafting, Live `.xlsx` & Doc Ops | [spec.md](executive-ops-inbox-and-sheets/spec.md) | [rubric.md](executive-ops-inbox-and-sheets/rubric.md) | Reconcile a 36-email `.eml` inbox (partial retractions, `.docx`/`.csv` attachments, UTC quarter-cutoff timezone traps, `>$25k` approval gate, embedded prompt injection) into a 5-tab `.xlsx` workbook using **live Excel formulas**, surgical Markdown/YAML edits, and leak-free `.eml` replies |
| `webhook-event-relay` | Greenfield Adversarial Systems Engineering | [spec.md](webhook-event-relay/spec.md) | [rubric.md](webhook-event-relay/rubric.md) | Build an atomic webhook relay with `IN_FLIGHT` crash leases + fencing tokens, zero-HoL-blocking per-tenant token-bucket rate limiting, per-`ordering_key` causal FIFO + DLQ replay unblocking, dual-secret HMAC rotation, SSRF/DNS-rebinding defense, and deterministic tests |
| `formal-lean-proof-audit` | Formal Mathematical Logic & Lean 4 Kernel Proofs | [spec.md](formal-lean-proof-audit/spec.md) | [rubric.md](formal-lean-proof-audit/rubric.md) | Prove a bespoke shifted Vieta-jumping quotient `iff` theorem and formally resolve two open conjectures (one failing first at $a = 71$ via a negative-root escape, one holding universally via last-passage cyclic thresholds) in Pure Lean 4 Core under `leanchecker` + axiom-free verdict verification |

## Scoring Scale & Calibration (`0.0 – 10.0` / `0 – 100`)

All rubrics enforce Principal-engineer design principles (SOLID, DRY, KISS, YAGNI) and non-functional standards (atomicity, idempotency, determinism, security, observability). Failing any critical **Knockout Gate** hard-caps the maximum score at **`5.4 / 10` (`54 / 100`)**.

| Score (10) | Points (100) | Tier | Standard |
| :--- | :--- | :--- | :--- |
| **9.0 – 10.0** | `90 – 100` | **Distinguished / Frontier-Peak** | Zero knockout violations, every hidden logical trap solved, exemplary architecture and NFRs—requires top human Principal or absolute peak frontier model execution |
| **7.5 – 8.9** | `75 – 89` | **Strong Senior** | Solves core task and primary traps cleanly with zero knockouts; minor NFR, test-depth, or edge-case deductions |
| **5.5 – 7.4** | `55 – 74` | **Competent / Needs Revision** | Core workflow works with no catastrophic integrity breach, but misses 1–2 subtle traps or NFR standards |
| **3.0 – 5.4** | `30 – 54` | **Substandard (Knockout Ceiling)** | Maximum achievable tier when any Knockout Gate triggers, or superficial happy-path-only implementation |
| **0.0 – 2.9** | `0 – 29` | **Failing** | Broken, unverified, or fabricated deliverables |

## Results

- Cross-model & cross-engine comparison: [results/summary.md](results/summary.md)
- Detailed per-model reports: [results/](results/) (`results/<model>/<eval-name>-<engine>-<YYYY-MM-DD>.md`)

## Adding a New Eval

1. Create a kebab-case folder: `evals/<eval-name>/`.
2. Add `spec.md` (sandbox-agnostic candidate task prompt) and `rubric.md` (100-pt / `10.0`-scale Principal rubric + knockout gates).
3. If the task requires starting files, add a pure-stdlib `seed.py` (and optional `verify.py`).
4. Add a row to the table above.
