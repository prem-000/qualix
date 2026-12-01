# Phase 6: Event Pipeline Hardening and Live Graph

> The graph is a pure function of the ordered event log and reflects only real activity.

Part of the [phase plan](README.md) · Contract: [EVENT_CONTRACT](../contracts/EVENT_CONTRACT.md) · Docs: [Events](../EVENTS.md) · Diagram: [event-flow](../architecture/diagrams/event-flow.svg)

---

## Objective

Phase 2 delivered the basic stream and replay. This phase makes it scale and builds the graph. The pipeline follows the event-flow diagram: persist atomically, publish live, replay missed events, stream in real time.

## A. Pipeline hardening

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P6-01 | Live fan-out: Redis pub/sub if chosen in ADR P1-19, otherwise in-process fan-out behind the same interface | M | G4 | Fan-out | MVP |
| P6-02 | Backpressure: coalesce high-frequency events; bounded per-connection queue; slow-consumer handling | M | P6-01 | Limits | MVP |
| P6-03 | **Event coverage test:** each of the 16 event types has a real emitter, a validated payload, a timeline handler, and a graph-reducer handler ([matrix](TRACEABILITY.md#3-event-type-coverage-matrix)) | M | G4 | Test | MVP |
| P6-04 | Shared stream client library used by web and extension (dedupe, order, resume, status model: connected, catching up, disconnected, stale) | M | P5-05 | Package | MVP |
| P6-05 | Load test: many projects and clients; measure gap-free resume under churn | M | P6-02 | Report | MVP |

## B. Graph

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P6-06 | Graph reducer: `Graph = f(ordered Event Log)` over all 16 types (engine, agents, tools, verifier, tasks; assignment, tool, handoff, dependency edges) | L | P6-03 | Pure function and tests | MVP |
| P6-07 | React Flow graph: node types, layout | L | P6-06 | `agent-visualization` | MVP |
| P6-08 | Event-to-animation mapping per the [event catalog](../contracts/EVENT_CONTRACT.md#3-event-catalog-16-event-types); animate only on real events | M | P6-07 | Animations | MVP |
| P6-09 | Motion principles: restrained transitions, subtle pulse, `prefers-reduced-motion` | M | P6-08 | Polish | MVP |
| P6-10 | Failure, retry, and verification-failed states (`attempt.retry` badge, `finding_ids`) | M | P6-08 | States | MVP |

## C. Later

| ID | Task | Size | MVP |
|---|---|---|---|
| P6-11 | Filters by task, agent, status | M | Later |
| P6-12 | Historical playback from the stored log (needs an event-history endpoint, gap G-02) | M | Later |
| P6-13 | Large-graph performance | M | Later |

## D. Tests

| ID | Task | Size | Depends on | MVP |
|---|---|---|---|---|
| P6-14 | Replay tests using **event logs captured from real Phase 4 runs**, not hand-made ones | M | P6-06 | MVP |
| P6-15 | Duplicate, out-of-order, and missing-event tests | M | P6-04 | MVP |
| P6-16 | Assertion that no animation fires without a corresponding event; idle agents never shown running | M | P6-08 | MVP |
| P6-17 | Reconnect and resume tests, including long disconnects | M | P6-04 | MVP |

## Exit Criteria (G6)

- [x] Replaying a captured real event log reproduces the expected graph.
- [x] All 16 event types are emitted, validated, and handled by timeline and graph.
- [x] No animation without a real event (tested).
- [x] Disconnect shows stale or catching-up, then recovers with no gaps.
- [x] Duplicates and out-of-order events do not corrupt the graph.
- [x] Reduced-motion preference respected.
- [x] Slow consumers do not affect other clients or the backend.

## Risks

| Risk | Mitigation |
|---|---|
| Visuals drift from reality | Graph derived only from the log; replay tests on real logs |
| High event rates | Coalescing, bounded queues, memoized rendering |
| Polish over accuracy | Accuracy first; Later items stay out of MVP |
