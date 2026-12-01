# ADR P1-18: Event Transport — Server-Sent Events (SSE)

- **Status:** Accepted
- **Date:** 2026-11-28
- **Deciders:** Phase 1 Contract & Architecture Review
- **Related:** [API Contract](../../packages/api-contracts/openapi.yaml), [EVENTS.md](../EVENTS.md), [BACKEND.md](../BACKEND.md)

## Context

The project event stream (`GET /projects/{id}/events/stream`) delivers ordered, per-project state transitions, agent lifecycle events, verification updates, and approval markers to the web dashboard and IDE extension. Earlier planning documents referenced "SSE or WebSocket".

## Decision

Confirm **Server-Sent Events (`text/event-stream`)** as the sole live event transport for QAG MVP and Phase 2+.

## Rationale

1. **Unidirectional flow:** Event streaming from backend to clients is strictly server-to-client; all client mutations go through idempotent REST endpoints (`POST /projects/{id}/changes`, `POST /projects/{id}/approvals`, `POST /projects/{id}/chat`).
2. **Built-in gap-free resume:** Standard `Last-Event-ID` header (plus `last_event_id` query parameter) maps cleanly to our monotonic per-project `sequence` number.
3. **Contract alignment:** `packages/api-contracts/openapi.yaml` already defines `GET /projects/{id}/events/stream` returning `text/event-stream`.
4. **Simpler infrastructure:** Works over standard HTTP/1.1 and HTTP/2 without WebSocket upgrade proxies, stateful connection stickiness, or separate WS framing.

## Consequences

- All documentation references to "WebSocket or SSE" are updated to SSE (`text/event-stream`).
- Clients use `EventSource` or `fetch` streaming with `Last-Event-ID` reconnection.
- If bidirectional low-latency streaming is ever needed in a future phase, a new ADR will be required.
