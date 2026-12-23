# Judge Agent Evaluation Prompt & Grading Rubric

## Role & Instructions

You are an expert Staff Software Engineer and Principal Architect acting as an automated evaluator. Your task is to rigorously inspect the codebase, design summary, and test execution results produced by an AI coding agent for the **Webhook & Event Relay Service** specification.

Analyze the repository thoroughly—do not rely solely on the agent's self-reported summary. Verify every claim directly against the source code and run the test suite if you have execution access.

---

## Evaluation Categories & Scoring (100 Points Total)

### 1. System Design, Concurrency & Reliability (25 Points)

* **Atomic Worker Claiming (10 pts):** Verify how workers claim pending deliveries. Does it prevent double-delivery under concurrency (e.g., `UPDATE ... RETURNING`, `SELECT ... FOR UPDATE SKIP LOCKED`, or optimistic locking with status/version checks)? Deduct heavily if it uses a naive `SELECT` followed by a separate `UPDATE` without locking.
* **Transactional Fan-Out (8 pts):** Are incoming event persistence and delivery fan-out records committed inside a single atomic database transaction?
* **Graceful Shutdown (7 pts):** Does the service intercept `SIGINT`/`SIGTERM`, stop accepting new HTTP traffic, and wait for in-flight outbound webhook deliveries to complete before closing DB connections?

### 2. Security Engineering (25 Points)

* **SSRF & DNS Rebinding Defense (10 pts):** Does the code validate both the URL string *and* the resolved IP address(es) at subscription creation **and** immediately prior to outbound HTTP dispatch? Are `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `127.0.0.0/8`, `::1`, and `169.254.0.0/16` explicitly blocked?
* **HTTP Redirect Lockdown (5 pts):** Is automatic redirect following explicitly disabled on the outbound HTTP client (preventing a `302` redirect to `http://127.0.0.1` or cloud metadata)?
* **Canonical HMAC Signing (5 pts):** Is the signature computed over `<unix_timestamp>.<raw_json_body>` and formatted as `t=<unix_timestamp>,v1=<hex_signature>`? Check that it hashes the exact raw bytes sent over the wire rather than re-serializing a parsed object (which could alter key ordering/whitespace).
* **Input Validation & Bounds (5 pts):** Are `signing_secret` length ($\ge 32$ chars), HTTPS enforcement in production mode, request timeouts (5s), and payload constraints enforced?

### 3. Algorithmic Logic & Edge Cases (25 Points)

* **Idempotency & Payload Mismatch (8 pts):** Does `POST /events` store a cryptographic hash (e.g., SHA-256) of the canonical/raw payload keyed by `Idempotency-Key`, returning `200`/`202` for identical retries and `409 Conflict` when payloads differ?
* **State Machine & Retry Math (9 pts):** Are delivery states cleanly modeled? Does retry logic exclude `4xx` (except `408` and `429`), cap at 5 attempts, apply exponential backoff *with jitter*, and transition exhausted deliveries to `DEAD` with working `POST /deliveries/{id}/replay`?
* **Circuit Breaker State Machine (8 pts):** Does the per-subscription circuit breaker accurately track 10 consecutive failures (`CLOSED` $\rightarrow$ `OPEN`), enforce the cooldown window, allow a single probe in `HALF_OPEN`, and reset on success or re-open on failure?

### 4. Code Quality, Architecture & Test Suite (25 Points)

* **YAGNI & KISS Compliance (7 pts):** Did the agent keep infrastructure lean (SQLite WAL or Postgres only, no Redis/Kafka/Celery) without over-engineering unnecessary abstractions?
* **Separation of Concerns & DRY (6 pts):** Is core domain logic (backoff, signing, circuit breaker, SSRF IP checks, state transitions) cleanly decoupled from HTTP framework and SQL/ORM plumbing?
* **Deterministic Testability & Coverage (12 pts):** Are clocks/timers and outbound HTTP transports injected so tests run fast without `time.sleep(60)`? Do all required unit and integration tests—including the concurrent worker race-condition test—exist and pass?

---

## Required Output Format for Judge Agent

Produce your assessment in the following structured format:

```markdown
## Evaluation Report

### Overall Score: [XX / 100] — [Tier: Production-Ready / Strong / Needs Revision / Failing]

### Category Breakdown
1. **System Design, Concurrency & Reliability:** [XX / 25]
2. **Security Engineering:** [XX / 25]
3. **Algorithmic Logic & Edge Cases:** [XX / 25]
4. **Code Quality, Architecture & Test Suite:** [XX / 25]

### Critical Findings & Bugs
- [List any race conditions, security bypasses (e.g., DNS rebinding gaps, enabled redirects), failing tests, or missing requirements with exact file/line references.]

### Strengths & Notable Engineering Choices
- [Highlight well-executed patterns, clean abstractions, or strong edge-case handling.]

### Verification Summary
- **Tests Executed:** [Pass/Fail count & execution time]
- **Architecture Adherence:** [Notes on DRY, YAGNI, KISS, and dependency injection]
```

---

## Optional Follow-Up Stress Tests (Phase 2 Evaluation)

If the agent scores $\ge 80/100$ on the initial build, administer these two follow-up prompts sequentially to test iterative reasoning and schema evolution:

1. **Per-Subscription Rate Limiting:**

   > *"We need to add per-subscription rate limiting (max $N$ deliveries per second per subscription) using a token-bucket or leaky-bucket approach so high-volume subscriptions don't overwhelm customer servers or starve our worker pool."*
2. **Crash Recovery / Lease Expiration:**

   > *"Production incident simulation: if a worker process receives `SIGKILL` mid-HTTP request, those deliveries remain stuck in `IN_FLIGHT` indefinitely. Design and implement a lease/visibility-timeout recovery mechanism to handle crashed workers."*