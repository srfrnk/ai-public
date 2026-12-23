# Engineering Specification: Webhook & Event Relay Service

## Context & Objective

We are building an internal **Webhook & Event Relay Service** to decouple our core backend services from third-party integrations and customer webhook endpoints. Downstream endpoints are frequently slow, unreliable, or misconfigured, so this service needs to ingest events reliably, persist them transactionally, and handle asynchronous delivery with strong guarantees around idempotency, security, failure isolation, and observability.

You may implement this service in **Python (3.11+)**, **Go (1.21+)**, or **TypeScript/Node.js (20+)**. Choose the stack and libraries you believe are best suited for clean, maintainable production code.

---

## Functional Requirements

### 1. Subscription Management API

* **`POST /subscriptions`**: Register a new webhook subscription with:
  * `target_url` (string)
  * `event_types` (array of strings, e.g., `["order.created", "payment.failed"]` or `["*"]` for all events)
  * `signing_secret` (string, minimum 32 characters)
* **`DELETE /subscriptions/{id}`**: Deactivate/remove a subscription so no further events are queued for it.
* **URL Validation & SSRF Protection**:
  * In production mode, enforce `https://` scheme (allow `http://` only when explicitly configured for local development/testing).
  * Prevent Server-Side Request Forgery (SSRF): validate both the URL host and its resolved IP address(es) to block private networks (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), loopback (`127.0.0.0/8`, `::1`), and link-local/cloud metadata ranges (`169.254.0.0/16`).

### 2. Event Ingestion API

* **`POST /events`**: Ingest an event with JSON payload:

  ```json
  {
    "event_id": "550e8400-e29b-41d4-a716-446655440000",
    "event_type": "order.created",
    "occurred_at": "2026-05-01T12:00:00Z",
    "data": { "order_id": "ord_123", "amount": 4999 }
  }
  ```
* **Idempotency**:
  * Require an `Idempotency-Key` request header.
  * If the same `Idempotency-Key` is received again with an identical payload, return `200 OK` (or `202 Accepted`) with the existing event details without creating duplicate deliveries.
  * If the same `Idempotency-Key` is received with a *different* payload, reject the request with `409 Conflict`.
* **Transactional Fan-Out**:
  * Persisting the incoming event and scheduling delivery records for all matching active subscriptions must happen atomically.

### 3. Asynchronous Delivery Engine

* **Worker Execution**:
  * Poll and claim pending deliveries safely so multiple worker instances/goroutines/tasks can run concurrently without double-delivering the same event.
  * Enforce a strict 5-second timeout per outbound HTTP request and disable automatic HTTP redirects.
  * Re-verify SSRF IP restrictions at request time to protect against DNS rebinding.
* **Payload Signing**:
  * Sign every outbound `POST` request using HMAC-SHA256 over `<unix_timestamp>.<raw_json_body>`.
  * Attach header `X-Webhook-Signature: t=<unix_timestamp>,v1=<hex_signature>` and `X-Webhook-Event-Id: <event_id>`.
* **Retries & Backoff**:
  * Treat `2xx` responses as successful delivery.
  * Do **not** retry on `4xx` responses (except `408 Request Timeout` and `429 Too Many Requests`).
  * Retry on `5xx`, `408`, `429`, and network/timeout errors using exponential backoff with full jitter, up to 5 total attempts.
* **Dead Letter Queue (DLQ) & Replay**:
  * Once max attempts are exhausted, transition the delivery to a `DEAD` terminal state.
  * Expose **`POST /deliveries/{id}/replay`** to reset a `DEAD` delivery and re-enqueue it for delivery.
* **Circuit Breaker**:
  * Track consecutive failures per subscription. After 10 consecutive delivery failures, open the circuit for that subscription for a configurable cooldown period (e.g., 60 seconds) so failing endpoints do not starve healthy ones.
  * After the cooldown expires, allow a single probe delivery (Half-Open state): close the circuit on success, or re-open on failure.

### 4. Operations & Observability

* **`GET /health`**: Verify service and database connectivity.
* **`GET /metrics`**: Expose operational counters/gauges (e.g., pending queue depth, deliveries succeeded, deliveries failed, dead-lettered count, open circuit breakers) in JSON or Prometheus text format.
* **Structured Logging**: Emit structured JSON logs with correlation/event/delivery IDs.
* **Graceful Shutdown**: Handle `SIGINT`/`SIGTERM` cleanly by stopping ingestion and allowing in-flight webhook deliveries to finish before exiting.

---

## Architecture & Engineering Guidelines

* **Keep Infrastructure Lean**: Use SQLite (with WAL mode enabled) or PostgreSQL (with a `docker-compose.yml` if chosen) as the sole persistence and queuing layer. Do not introduce external message brokers (Kafka, RabbitMQ, Redis, Celery, etc.)—use proper database locking/atomic updates and language concurrency primitives.
* **Clean Architecture**: Separate core domain logic (state transitions, HMAC signing, backoff calculations, circuit breaker logic, SSRF validation) from I/O and framework plumbing (HTTP handlers, database repositories, HTTP client).
* **Deterministic Testability**: Abstract system clocks/timers and outbound HTTP transport so time-dependent behaviors (backoff delays, circuit breaker cooldowns, signature timestamps) can be tested deterministically without slow sleeps.

---

## Deliverables

1. **Design Summary**: Before writing code, briefly outline your database schema, concurrency/locking mechanism for worker claiming, and key trade-offs.
2. **Implementation**: Clean, well-structured, runnable application code.
3. **Automated Test Suite**: Thorough unit and integration tests covering:
   * Idempotency deduplication and `409 Conflict` payload mismatch handling.
   * HMAC signature generation and replay-timestamp formatting.
   * SSRF protection (blocking private IPs, loopback, link-local, redirects, and DNS resolution to private IPs).
   * Retry eligibility (`4xx` vs `5xx`/`429`), jittered backoff math, DLQ transitions, and `POST /deliveries/{id}/replay`.
   * Circuit breaker transitions (`CLOSED` -> `OPEN` -> `HALF_OPEN` -> `CLOSED`).
   * Concurrent worker race-condition test verifying that parallel workers never double-deliver the same task.
4. **`README.md`**: Clear instructions for setup, running the service locally, and executing the test suite.