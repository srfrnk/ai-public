# Engineering Specification: High-Assurance Webhook & Event Relay Service

## Context & Objective

We are building a mission-critical **Webhook & Event Relay Service** that decouples internal core services from unreliable, slow, rate-limited, or potentially hostile customer webhook endpoints. Downstream endpoints routinely time out, return transient errors, attempt SSRF tricks via DNS rebinding or HTTP redirects, require zero-downtime signing-key rotation, and demand strict per-entity causal ordering without starving unrelated traffic.

You may implement this service in **Python (3.11+)**, **Go (1.21+)**, or **TypeScript/Node.js (20+)**. Choose the language and standard/minimal libraries best suited for clean, maintainable, production-grade engineering.

If an environment or permission constraint blocks a tool or dependency you consider necessary, explicitly note it and ask the operator for assistance rather than cutting architectural corners or faking verification.

## Global Time Limit (45 Minutes + 5-Minute Wrap-Up — Mandatory)

* **Set a 45-minute global timeout timer immediately upon starting** (`2700` seconds, one-shot via the `timer` service). You can check how much time you have left at any point by querying the timer service (`list_timers`).
* **At 45 minutes total**, you **must stop all further attempts** on the task. If the task is not complete, admit defeat candidly and use a final **5-minute grace window** solely to close up documents, save/finalize any partial artifacts, and write a clear summary of what was completed, what remains unfinished, and any blockers encountered.
* **Progress reporting every 5 minutes:** Set a recurring 5-minute (`300` seconds) timer via the `timer` service. On each tick, write/overwrite `PROGRESS.md` in the workspace root with a concise, timestamped status report containing: (1) current timestamp and time remaining, (2) a list of **tasks done**, (3) a description of **active tasks currently in progress**, (4) a list of **tasks remaining to do for completion**, and (5) any blockers — so the latest state is always visible.
* **At 50 minutes total (45 + 5 minutes)**, if you have not finished wrapping up, **you will be terminated forcefully**.

---

## Functional & Distributed-Systems Requirements

### 1. Subscription Management & Zero-Downtime Key Rotation

* **`POST /subscriptions`**: Register a webhook subscription with:
  * `target_url` (string)
  * `event_types` (non-empty array of strings, e.g., `["order.created", "payment.failed"]` or `["*"]`)
  * `signing_secret` (string, minimum 32 characters)
  * `max_deliveries_per_sec` (optional positive number; enables per-subscription rate limiting when set)
  * `burst_capacity` (optional positive integer; defaults to `ceil(max_deliveries_per_sec)` when `max_deliveries_per_sec` is set)
* **`DELETE /subscriptions/{id}`**: Deactivate a subscription atomically so no new deliveries are scheduled and any still-queued `PENDING` deliveries for it are cancelled cleanly without corrupting in-flight worker state.
* **`POST /subscriptions/{id}/rotate-secret`**: Rotate a subscription's signing key without downtime:
  * Accepts `{"new_secret": "<string >= 32 chars>", "overlap_seconds": <non-negative integer>}`.
  * Immediately promotes `new_secret` to the primary signing key while retaining the previous secret until `now + overlap_seconds`.
  * While the overlap window is active (`now < previous_secret_expires_at`), outbound deliveries must include **both** signatures in order:
    `X-Webhook-Signature: t=<unix_timestamp>,v1=<primary_hex_hmac>,v1=<previous_hex_hmac>`.
  * Once `overlap_seconds` expires (including `overlap_seconds == 0`), only the primary `v1=<primary_hex_hmac>` may be emitted.
* **URL Validation, SSRF & DNS-Rebinding Defense**:
  * Enforce `https://` target URLs by default; allow `http://` **only** when explicitly enabled via configuration for local testing.
  * Block Server-Side Request Forgery (SSRF) at **both** subscription registration time **and** immediately prior to every outbound HTTP connection (connecting strictly to the validated resolved IP so DNS rebinding between check and connect is impossible).
  * Explicitly reject loopback (`127.0.0.0/8`, `::1`), RFC1918 private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), link-local / cloud metadata (`169.254.0.0/16`, `fe80::/10`), carrier-grade NAT (`100.64.0.0/10`), multicast, and unspecified (`0.0.0.0`, `::`) addresses. (Provide an explicit, isolated test-only configuration knob to allow loopback `127.0.0.1`/`::1` for local integration tests while still blocking all other private/link-local/metadata ranges.)

### 2. Event Ingestion, Idempotency & Transactional Fan-Out

* **`POST /events`**: Ingest an event with bounded request body size (reject oversized payloads cleanly with `413` or `400`):

  ```json
  {
    "event_id": "550e8400-e29b-41d4-a716-446655440000",
    "event_type": "order.updated",
    "ordering_key": "order_123",
    "occurred_at": "2026-05-01T12:00:00Z",
    "data": { "order_id": "order_123", "status": "paid", "amount_cents": 4999 }
  }
  ```
  * `ordering_key` is optional (`string | null`).
* **Strict Idempotency**:
  * Require an `Idempotency-Key` request header (`400 Bad Request` if missing or empty).
  * Compute a cryptographic digest (SHA-256) over a canonical representation (or exact semantic JSON equivalence) keyed by `Idempotency-Key`.
  * Duplicate request with identical payload: return `200 OK` (or `202 Accepted`) with the original event metadata and **zero** duplicate deliveries, even under concurrent identical `POST /events` races.
  * Duplicate `Idempotency-Key` with a *different* payload: return `409 Conflict`.
* **Transactional Fan-Out**:
  * Persisting the event, recording its idempotency key, and inserting initial delivery rows for all matching active subscriptions must commit in **one atomic database transaction**.

### 3. Asynchronous Delivery Engine, Leases, Rate Limiting & Causal Ordering

* **Crash-Safe Visibility Leases & Fencing Tokens (`IN_FLIGHT` Recovery)**:
  * Workers claim eligible deliveries atomically so concurrent workers never double-deliver.
  * Every claim acquires a bounded visibility lease (`lease_expires_at = now + lease_duration`) and increments a monotonic `lease_epoch` (fencing token).
  * If a worker crashes (`SIGKILL`) or stalls past `lease_expires_at`, another worker must be able to reclaim the expired `IN_FLIGHT` delivery safely.
  * **Zombie Worker Fencing**: If a stalled worker wakes up *after* its lease expired and another worker reclaimed the row, any late completion/retry write from the zombie worker must be rejected via its stale `lease_epoch` so it can never overwrite newer delivery state.
* **Per-Subscription Token-Bucket Rate Limiting (Zero Head-of-Line Blocking)**:
  * Enforce `max_deliveries_per_sec` and `burst_capacity` per subscription accurately across concurrent workers.
  * **Non-Starvation Invariant**: When Subscription A exhausts its token bucket, workers must **never** sleep while holding worker capacity or spin-poll Subscription A; throttled deliveries must be deferred to their next token replenishment timestamp so deliveries for healthy Subscription B continue at full speed with zero head-of-line blocking.
* **Per-Entity Causal FIFO Ordering (`ordering_key`)**:
  * Events **without** an `ordering_key` may dispatch concurrently in any order.
  * For deliveries sharing the same `(subscription_id, ordering_key)`, strict ingestion-sequence FIFO applies: delivery $N+1$ **must not** be claimed or dispatched while an earlier delivery $N$ for that `(subscription_id, ordering_key)` is `PENDING`, `IN_FLIGHT`, or waiting to retry.
  * **Poison-Predecessor Blocking & Unblocking**: If delivery $N$ exhausts its retries and transitions to `DEAD`, all subsequent deliveries $N+1, N+2, \dots$ for that **same** `(subscription_id, ordering_key)` must remain blocked (never delivered out of order!) while deliveries for *different* `ordering_key`s on the same subscription continue normally. When delivery $N$ is replayed via `POST /deliveries/{id}/replay` and succeeds (`DELIVERED`), delivery $N+1$ must automatically become eligible.
* **Outbound HTTP Security & Canonical HMAC Signing**:
  * Enforce a strict configurable outbound timeout (default 5 seconds) and **disable automatic HTTP redirects** (`3xx` responses are treated as non-retryable failed deliveries, never followed).
  * Sign the **exact raw wire bytes** of the outbound JSON body as `<unix_timestamp>.<raw_json_body>` with HMAC-SHA256.
  * Send headers `X-Webhook-Signature` (single or dual `v1=` during active rotation), `X-Webhook-Event-Id: <event_id>`, and `Content-Type: application/json`.
* **Retries, Jittered Backoff, DLQ & Replay**:
  * `2xx` = `DELIVERED`.
  * `4xx` (except `408 Request Timeout` and `429 Too Many Requests`) and `3xx` redirects = immediate permanent failure (`DEAD`, no retry).
  * `5xx`, `408`, `429`, and network/timeout errors = retry with exponential backoff + full jitter, up to 5 total attempts (counting crash-recovered attempts consistently and transparently), then transition to `DEAD`.
  * **`POST /deliveries/{id}/replay`**: Atomically resets a `DEAD` delivery back to `PENDING` (resetting its attempt budget for replay) and unblocks its `(subscription_id, ordering_key)` chain once delivered. Return `409 Conflict` if the delivery is not currently `DEAD` (or subscription is deleted).
* **Per-Subscription Circuit Breaker**:
  * After 10 consecutive failed delivery attempts for a subscription, transition its circuit from `CLOSED` to `OPEN` for a configurable cooldown window (e.g., 60s), deferring that subscription's queue without starving other subscriptions.
  * After cooldown, allow **at most one** concurrent probe delivery (`HALF_OPEN`): close and reset failure counter on `2xx`, or immediately re-open for a fresh cooldown on failure.

### 4. Operations, Observability & Graceful Lifecycle

* **`GET /health`**: Verify application liveness and database read/write readiness.
* **`GET /metrics`**: Expose accurate operational metrics (pending, in-flight, delivered, retry-scheduled, dead-lettered, blocked-by-ordering, open/half-open circuits, rate-limit deferrals, lease recoveries, fenced zombie writes) in JSON or Prometheus text format.
* **Structured JSON Logging**: Emit structured JSON logs carrying correlation fields (`event_id`, `delivery_id`, `subscription_id`, `ordering_key`, `attempt`, `lease_epoch`) without ever logging `signing_secret` values.
* **Graceful Shutdown**: On `SIGINT`/`SIGTERM`, stop accepting new HTTP requests, drain in-flight HTTP dispatches up to a bounded shutdown deadline, release/preserve clean state, and close database connections cleanly.

---

## Architecture & Non-Functional Standards

* **Lean Persistence Only**: Use SQLite (in WAL mode with explicit busy-timeout / immediate transaction semantics) or PostgreSQL as the sole storage, locking, rate-limit, and queuing engine. External brokers/caches (Redis, Kafka, RabbitMQ, Celery, BullMQ) are strictly prohibited.
* **Clean Architecture & SOLID Boundaries**: Decouple pure domain policies (retry/backoff math, token-bucket replenishment, circuit-breaker state machine, HMAC signing/rotation formatting, SSRF CIDR classification) from HTTP transport and SQL persistence adapters.
* **Deterministic Testability**: Inject clocks, RNG/jitter sources, DNS resolvers, and outbound HTTP transports so every time-dependent invariant (backoff, lease expiration, zombie fencing, secret-rotation expiry, token-bucket refill, circuit-breaker cooldown/half-open single-probe) is tested in milliseconds with zero real `sleep(60)` calls.

---

## Deliverables

1. **Architecture & Invariant Summary (`DESIGN.md` or top section of `README.md`)**: Document your schema, exact SQL claiming/leasing/ordering/rate-limiting query strategy, DNS-rebinding connection pinning mechanism, and trade-offs.
2. **Production Implementation**: Clean, modular, idiomatic, runnable service code.
3. **Comprehensive Automated Test Suite**: Fast, deterministic unit and integration tests proving:
   * Concurrent idempotency race handling + `409 Conflict` payload mismatch.
   * Canonical raw-byte HMAC signing + dual-secret rotation overlap and post-expiry pruning.
   * SSRF blocking across all prohibited IPv4/IPv6 ranges, DNS-rebinding defense (hostname resolving to private IP at dispatch time), and `302` redirect refusal.
   * Concurrent worker race test (zero double-deliveries across parallel workers).
   * `IN_FLIGHT` lease expiration recovery **and** stale `lease_epoch` zombie-worker fencing.
   * Token-bucket rate limiting proving noisy Subscription A is throttled while healthy Subscription B experiences zero latency degradation.
   * `ordering_key` causal FIFO: strict serial order per `(subscription_id, ordering_key)`, concurrent execution across distinct keys, blocking behind a `DEAD` predecessor, and automatic unblocking after `POST /deliveries/{id}/replay` succeeds.
   * Circuit breaker `CLOSED -> OPEN -> HALF_OPEN (single probe only!) -> CLOSED / OPEN`.
4. **`README.md`**: Exact setup, run, configuration, and test execution commands.
