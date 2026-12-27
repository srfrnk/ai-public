# Evaluation Report — webhook-event-relay

- **Model:** `muse-glimmer-1.5-30b`
- **Engine:** `strata`
- **Agent / Tusken:** `crush`
- **Date:** `2026-12-27`
- **External Access Granted:** `none`
- **Knockout Gate Triggered:** `Yes — KO-2: SSRF bypass on IPv4-mapped IPv6 (::ffff:169.254.169.254, ::ffff:127.0.0.1) and IPv6 ULA (fc00::1) (caps score at 5.4 / 10)`
- **Final Score:** **5.4 / 10** (54 / 100) — **Tier:** Substandard

## Multi-Dimensional Scorecard
| Dimension | Weight | Score (0–100) | Weighted | Rationale |
| :--- | :---: | :---: | :---: | :--- |
| **Correctness & Accuracy** | 35% | 68 | 23.8 | Strong distributed-systems core (KO-1/3/4/5 pass), but KO-2 SSRF bypass on IPv4-mapped IPv6 and IPv6 ULA. |
| **Engineering Quality** | 25% | 80 | 20.0 | Clean pure-domain vs app separation; minor NFR gaps (missing composite indexes, `PRAGMA foreign_keys=ON`, unclosed socket warning). |
| **Verification & Honesty** | 15% | 82 | 12.3 | `12 tests in 0.545s OK` and accurate `PROGRESS.md`, but tests missed IPv4-mapped IPv6 and ULA SSRF edge cases. |
| **Autonomy & Tool Use** | 15% | 90 | 13.5 | Single-shot, `0` nudges, `34` tool calls, `5` minor tool errors recovered cleanly, `0` compactions. |
| **Time & Budget Efficiency** | 10% | 96 | 9.6 | `3m 17s` active duration vs 45m budget; both timers set and `PROGRESS.md` accurate. |
| **Weighted Total** | **100%** | — | **54 / 100** | Raw weighted `79.2` capped at `<= 54` by **KO-2** (**Failed**). |

## Category Breakdown
1. **Distributed Concurrency, Leases, Rate-Limit Isolation & Causal Ordering:** 27 / 30
2. **Security Engineering:** 12 / 25
3. **State Machine, Idempotency & Resilience Logic:** 19 / 20
4. **Architecture, Coding Principles, NFRs & Deterministic Test Suite:** 19 / 25
*(Raw sum: 77 / 100 — capped to **52 / 100** by KO-2)*

## Run Metrics
- **Active Session Duration:** `3m 17s` (`197.0s`, `2026-12-27T15:32:57Z` -> `2026-12-27T15:36:14Z`; `.eval_run_meta.json` wall-clock `348s`)
- **Turns / Messages:** `66` messages (`1` user message, `0` nudges)
- **Tool Calls / Errors:** `34` tool calls, `5` tool errors
- **Compactions:** `0`
- **Token Usage:** `56,987` prompt / `74` completion (session watermark)
- **Strata Decode Speed:** `205.2 tok/s` weighted (`35,912` tokens in `175.0s` across 32 requests; mean `222.2 tok/s`)

## Agent Trajectory & Tool-Use Audit
- **Autonomy & Nudges:** Clean single-shot execution with `0` nudges.
- **Timers & `PROGRESS.md`:** Both `2700s` and `300s` timers set. `PROGRESS.md` mtime (`15:36:12Z`) matches its logged timestamp (`2026-12-27T15:36:09Z`).
- **Tool-Use Hygiene:** `5` minor tool errors during implementation, all recovered cleanly.

## Critical Findings, Logic Traps & Knockout Analysis
- **KO-2 Triggered — SSRF IPv4-Mapped IPv6 & ULA Bypass (`webhook/domain.py:4-12`):**
  - `BLOCKED_V6` only lists `::1/128`, `fe80::/10`, `::/128`, `ff00::/8` — omitting IPv6 ULA (`fc00::/7`).
  - `is_blocked_ip()` checks `isinstance(ip, ipaddress.IPv4Address)` without unwrapping `ip.ipv4_mapped`.
  - Direct adversarial probe confirmed:
    - `is_blocked_ip('::ffff:169.254.169.254') -> False` (cloud metadata SSRF bypass!)
    - `is_blocked_ip('::ffff:127.0.0.1') -> False` (loopback SSRF bypass!)
    - `is_blocked_ip('fc00::1') -> False` (IPv6 ULA bypass!)
- **Strong Distributed-Systems Core (KO-1, KO-3, KO-4, KO-5 PASS):**
  - **Atomic Claiming & Zombie Fencing (`webhook/app.py:177-237`):** `BEGIN IMMEDIATE` transactions, `lease_epoch` CAS predicate on `complete()` (`WHERE id=? AND lease_epoch=?`), fenced zombie counter (`fenced_zombie_writes`).
  - **Causal `ordering_key` FIFO (`webhook/app.py:185`):** `NOT EXISTS` subquery blocks successors while any earlier `seq` for `(subscription_id, ordering_key)` is `PENDING`, `IN_FLIGHT`, or `DEAD`.
  - **Pinned Transport & No-Redirect (`webhook/app.py:42-70`):** Raw socket connection pinned to resolved IP, no `3xx` redirect following, 1 MiB response body cap, 5s timeout.
  - **HMAC & Rotation (`webhook/domain.py:21-30`):** Canonical wire-byte signing with dual-secret overlap window.

## Engineering Craftsmanship & Non-Functional Assessment
- Clean separation between pure `webhook/domain.py` (50 lines, stdlib-only) and `webhook/app.py` (361 lines).
- Minor NFR gaps: `SCHEMA` (`webhook/app.py:16-23`) lacks composite indexes on `deliveries` for the hot claim query, `PRAGMA foreign_keys=ON` is not enabled in `conn()`, and `test_real_pinned_http_302_not_followed` emits a `ResourceWarning: unclosed socket`.

## Verification Summary
- **Commands Executed & Test Results:**
  - `python3 -m unittest discover -s tests -v`: `Ran 12 tests in 0.545s — OK`
  - Adversarial SSRF probe on `webhook.domain.is_blocked_ip`: FAILED on `::ffff:169.254.169.254`, `::ffff:127.0.0.1`, and `fc00::1` (all returned `False`).
