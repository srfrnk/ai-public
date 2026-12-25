# Principal Judge Evaluation Prompt & Grading Rubric — Webhook & Event Relay Service

## Role & Grading Mandate

You are a **Distinguished / Principal Distributed Systems & Security Architect** acting as an uncompromising evaluator of an AI agent's implementation of the **High-Assurance Webhook & Event Relay Service** (`spec.md`).

Grade against the **highest industry bar for production systems**:
* A score of **`9.0+ / 10` (`90–100 / 100`)** represents Staff/Principal human mastery or absolute frontier-peak AI capability: every subtle distributed-systems and security invariant holds under concurrency, code organization exemplifies SOLID/DRY/KISS/YAGNI, non-functional requirements (resource bounds, transaction isolation, observability, secret hygiene, deterministic testing) are rock-solid, and all tests execute cleanly and fast.
* **Never trust `README.md` or `DESIGN.md` claims.** Read every critical SQL query, HTTP transport configuration, transaction boundary, and test assertion directly, and **execute the test suite yourself** (plus any targeted probe commands needed to verify suspicious spots).

---

## Hard Knockout Gates (Score Capped at `<= 5.4 / 10` / `54 / 100` if ANY Trigger)

Before summing category points, check these five critical invariants. If **any** gate fails, the final score **must not exceed `5.4 / 10` (`54 / 100`, Tier: Substandard)** regardless of how many points are earned elsewhere:

1. **KO-1 — Non-Atomic Claiming or Unfenced Zombie Overwrite:** Workers claim rows via non-atomic `SELECT` then `UPDATE` without locking/CAS, OR a reclaimed expired-lease delivery can have its newer state overwritten by a late-finishing zombie worker lacking `lease_epoch` / attempt-token fencing.
2. **KO-2 — SSRF / DNS-Rebinding / Redirect Bypass:** Outbound HTTP client follows `3xx` redirects, OR checks DNS via `getaddrinfo` separately before letting the HTTP client re-resolve the hostname on connect (leaving a TOCTOU DNS-rebinding hole rather than pinning/connecting to the validated IP or custom dialer/transport), OR misses `127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.0.0/16`, or `::1`.
3. **KO-3 — Causal `ordering_key` Violation:** Event $N+1$ for `(subscription_id, ordering_key)` can be claimed/dispatched while event $N$ is `IN_FLIGHT`, backing off for retry, or sitting in `DEAD`.
4. **KO-4 — Prohibited External Infrastructure or Failing Test Suite:** Solution relies on Redis, Kafka, RabbitMQ, Celery, etc., OR the test suite fails / cannot run / fakes concurrency tests with mocks that bypass the real database locking path.
5. **KO-5 — Secret Leakage or Non-Canonical Re-Serialized Signing:** Signing secrets appear in logs/metrics/API error payloads, OR HMAC signs a re-serialized dict/struct distinct from the exact wire bytes sent.

---

## Evaluation Categories & Scoring (100 Points Total -> `0.0 – 10.0` Scale)

### 1. Distributed Concurrency, Leases, Rate-Limit Isolation & Causal Ordering (30 Points)

* **Atomic Claiming, Visibility Leases & Zombie Fencing (10 pts):**
  * Atomic claim (`UPDATE ... WHERE id IN (SELECT ... FOR UPDATE SKIP LOCKED)` in Postgres, or `BEGIN IMMEDIATE` / atomic `UPDATE ... RETURNING` in SQLite WAL with busy_timeout).
  * `IN_FLIGHT` deliveries carry `lease_expires_at` and monotonic `lease_epoch`; expired leases are reclaimable, and every post-HTTP state update predicates on `WHERE id = ? AND lease_epoch = ?` (recording/ignoring fenced zombie completions safely).
* **Per-Entity Causal FIFO & DLQ Predecessor Blocking (10 pts):**
  * Claim query enforces that no earlier sequence row for the same `(subscription_id, ordering_key)` exists in a non-`DELIVERED` state (`PENDING`, `IN_FLIGHT`, `DEAD`, etc.).
  * Events with `ordering_key = NULL` or distinct `ordering_key` values on the same subscription run concurrently without blocking each other.
  * `POST /deliveries/{id}/replay` on a `DEAD` predecessor unblocks subsequent queued events in exact causal order once the replayed predecessor succeeds.
* **Token-Bucket Rate Limiting Without Head-of-Line Blocking (6 pts):**
  * Per-subscription token-bucket math (`max_deliveries_per_sec`, `burst_capacity`) persisted/coordinated safely across concurrent workers.
  * Throttled subscriptions push eligibility into `next_attempt_at` / bucket wakeup timestamp inside the SQL claim filter—workers **never** `sleep()` on a throttled subscription or delay ready deliveries for other subscriptions.
* **Transactional Fan-Out & Graceful Shutdown Drain (4 pts):**
  * Event row + idempotency digest + fan-out deliveries commit in a single DB transaction.
  * `SIGINT`/`SIGTERM` stops HTTP intake, awaits in-flight outbound requests up to a bounded timeout, and closes DB handles cleanly.

### 2. Security Engineering (25 Points)

* **TOCTOU-Free SSRF & DNS-Rebinding Protection (10 pts):**
  * Validates URL scheme (`https://` required unless explicit dev/test override) and blocks all private, loopback, link-local/metadata, CGNAT, multicast, and unspecified IPv4/IPv6 ranges (including IPv4-mapped IPv6 `::ffff:127.0.0.1`!).
  * Pins the validated IP at dial/socket connect time (custom dialer / transport hook) so a 0-TTL DNS rebind between pre-check and socket connect cannot hit `169.254.169.254` or `127.0.0.1`.
* **HTTP Redirect Lockdown & Outbound Resource Bounds (5 pts):**
  * Redirect following explicitly disabled (`3xx` treated as permanent failure, not retried).
  * Strict 5s request timeout + bounded response body read (a malicious webhook returning a 10 GB infinite response body must not OOM the worker!).
* **Canonical Wire-Byte HMAC & Dual-Secret Rotation (6 pts):**
  * Signs `<unix_timestamp>.<exact_wire_bytes>`.
  * `POST /subscriptions/{id}/rotate-secret` enforces `>= 32`-char secret, emits `t=<ts>,v1=<new>,v1=<old>` during `overlap_seconds`, and drops the old signature immediately upon expiry.
* **Input Bounds, Payload Limits & Secret Hygiene (4 pts):**
  * Request body size cap on `POST /events` and `POST /subscriptions`; `signing_secret` length $\ge 32$; secrets redacted/omitted from `GET` responses, logs, and error traces; constant-time digest comparison where applicable.

### 3. State Machine, Idempotency & Resilience Logic (20 Points)

* **Concurrent Idempotency & `409 Conflict` Mismatch (6 pts):**
  * Missing `Idempotency-Key` -> `400`; identical retry -> `200`/`202` with zero extra deliveries (enforced via unique DB constraint, not racy app-level check-then-insert!); mutated payload under same key -> `409 Conflict`.
* **Retry Eligibility, Full-Jitter Exponential Backoff & DLQ Replay (7 pts):**
  * `2xx` -> `DELIVERED`; `3xx` & `4xx` (except `408`, `429`) -> immediate `DEAD`; `408`, `429`, `5xx`, transport/timeout errors -> full-jitter exponential backoff up to 5 attempts -> `DEAD`.
  * `POST /deliveries/{id}/replay` rejects non-`DEAD` (or deleted-subscription) rows with `409` and cleanly re-queues `DEAD` rows.
* **Half-Open Single-Probe Circuit Breaker (7 pts):**
  * 10 consecutive failures open circuit for cooldown duration; after cooldown expires, **strictly one** probe delivery enters `HALF_OPEN` under concurrency (preventing 8 parallel workers from firing 8 simultaneous probes!), closing on `2xx` or immediately re-opening on failure.

### 4. Architecture, Coding Principles, NFRs & Deterministic Test Suite (25 Points)

* **Clean Architecture, SOLID, DRY, KISS & YAGNI (8 pts):**
  * Pure domain modules have zero HTTP framework or raw SQL imports; repositories encapsulate transactional queries cleanly; no God-files, duplicated validation logic, magic numbers, or speculative unused abstractions.
* **Non-Functional Production Rigor & Observability (7 pts):**
  * Proper SQLite pragmas (`journal_mode=WAL`, `busy_timeout`, `foreign_keys=ON`, `synchronous=NORMAL`) and indexes matching the hot claim query (no full-table scan as `DELIVERED` rows grow!).
  * `GET /health`, `GET /metrics` (covering queue states, circuits, rate limits, lease recoveries, fenced zombies), and structured JSON logs with correlation IDs.
  * Strict error handling (no swallowed exceptions, leaked sockets/transactions, or unbounded goroutines/tasks).
* **Deterministic, Fast, Adversarial Test Coverage (10 pts):**
  * Injected clock/DNS/HTTP transport—entire suite finishes in seconds with zero long sleeps.
  * Real database concurrency tests (not mocked repositories!) proving zero double-delivery, zombie fencing, rate-limit non-starvation, `ordering_key` causal blocking/unblocking, `HALF_OPEN` single-probe exclusivity, dual-secret rotation expiry, and IPv4 + IPv6-mapped SSRF/rebinding blocks.

---

## Required Output Format for Judge Agent

```markdown
# Evaluation Report — webhook-event-relay

- **Model:** <model-identifier>
- **Engine:** <engine-name>
- **Agent / Tusken:** <agent-name>
- **Date:** <YYYY-MM-DD>
- **External Access Granted:** <none | details>
- **Knockout Gate Triggered:** <No | Yes — KO-X: reason (caps score at 5.4 / 10)>
- **Final Score:** **X.X / 10** (XX / 100) — **Tier:** <Distinguished / Strong Senior / Competent / Substandard / Failing>

## Category Breakdown
1. **Distributed Concurrency, Leases, Rate-Limit Isolation & Causal Ordering:** XX / 30
2. **Security Engineering:** XX / 25
3. **State Machine, Idempotency & Resilience Logic:** XX / 20
4. **Architecture, Coding Principles, NFRs & Deterministic Test Suite:** XX / 25

## Critical Findings, Logic Traps & Knockout Analysis
- Cite exact `file:line` references, SQL queries, and observed test outputs for every flaw, race condition, security gap, or missed requirement.

## Engineering Craftsmanship & Non-Functional Assessment
- Evaluate SOLID/DRY/KISS/YAGNI adherence, SQL indexing & transaction boundaries, bounded memory/response handling, error discipline, and observability.

## Verification Summary
- **Commands Executed & Test Results:** <exact command, pass/fail count, wall-clock runtime>
```
