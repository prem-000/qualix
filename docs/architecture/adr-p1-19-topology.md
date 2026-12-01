# ADR P1-19: Phase 2 Persistence and Event Fan-Out Topology

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context:** [deployment.svg](deployment.svg) illustrates PostgreSQL, Redis, and an execution worker as the full target topology, while [BACKEND.md](../BACKEND.md#2-stack) specifies Redis "when needed". Phase 2 delivers workspace sync, the durable event log, and `Last-Event-ID` SSE streaming prior to Phase 4 execution workers and Phase 6 multi-client live visualization hardening.
- **Decision:**
  1. Run **PostgreSQL-only** in Phase 2 (`infrastructure/docker-compose.yml`), persisting all 12 domain entities, idempotency records, revocable JWT session tokens, and the append-only `Event` table (`UNIQUE (project_id, sequence)`).
  2. Implement SSE live fan-out behind an abstract `EventBroadcaster` protocol (`apps/api/events/broadcaster.py`), backed in Phase 2 by an in-process async `InMemoryEventBroadcaster` paired with PostgreSQL gap replay (`sequence > last_event_id`).
  3. Defer Redis deployment and a `RedisEventBroadcaster` implementation (pub/sub fan-out, coalescing, bounded backpressure queues, and worker job dispatch) to Phase 4/Phase 6.
- **Consequences:** Local development and Phase 2 CI require only PostgreSQL, keeping setup simple and single-node deterministic while preserving a clean drop-in seam for Redis in Phase 6.
