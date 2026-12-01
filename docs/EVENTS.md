# Events and Live Visualization

> The event contract connecting backend activity to the extension, website, and Live Agent Activity Graph.

Part of the [QAG documentation](../README.md). See also: [Backend](BACKEND.md) · [Agents](AGENTS.md) · [Website](WEBSITE.md).

---

## 1. Principle

The graph shows **real backend events only**. Never fabricate activity or imply an idle agent is running. If the stream is disconnected or stale, the UI must say so.

## 2. Event Envelope

All events share one envelope (illustrative; finalize in `packages/event-schemas`):

```json
{
  "id": "evt_01HZX...",
  "project_id": "student-management",
  "sequence": 1287,
  "type": "agent.started",
  "occurred_at": "2026-01-15T10:22:31Z",
  "task_id": "TASK-003",
  "attempt": 1,
  "actor": { "kind": "agent", "name": "implementation" },
  "payload": {},
  "schema_version": 1
}
```

| Field | Purpose |
|---|---|
| `id` | Unique ID for deduplication |
| `sequence` | Monotonic per-project order for replay |
| `type` | Event type (see below) |
| `task_id`, `attempt` | Correlate to task history |
| `actor` | Who or what produced it |
| `schema_version` | Safe evolution of payloads |

## 3. Event Types and Visualization

| Event type | Meaning | Visualization |
|---|---|---|
| `agent.assigned` | Scheduler assigned an agent | Agent node appears |
| `agent.started` | Execution began | Node pulses (active) |
| `tool.started` | Tool call began | Edge to tool node active |
| `tool.finished` | Tool call ended | Edge returns to idle |
| `agent.handoff` | Work passed between agents | Animated edge |
| `agent.finished` | Agent reported completion | Node shows completed |
| `verification.started` | Verification began | Flow moves to verification node |
| `verification.passed` | Criteria satisfied | Success state |
| `verification.failed` | Criteria not met | Warning or failure state |
| `attempt.retry` | New attempt started | New attempt shown |
| `task.status_changed` | Lifecycle transition | Timeline and graph update |
| `task.next_selected` | Next task chosen | Next path becomes active |
| `change.detected` | Workspace change reported | Timeline entry |
| `approval.requested` / `approval.recorded` | Human decision | Approval marker |
| `plan.revised` | Plan changed | Timeline entry |

## 4. Delivery and Reliability

| Concern | Approach |
|---|---|
| Transport | Server-Sent Events (SSE, `text/event-stream`) — see [ADR P1-18](architecture/adr-p1-18-sse-transport.md) |
| Ordering | Per-project `sequence`; clients apply in order |
| Resume | Client reconnects with `last_event_id`; server replays gaps |
| Duplicates | Idempotent handling by `id` |
| Backpressure | Coalesce high-frequency events; cap per-connection queue |
| Staleness | UI shows "disconnected / catching up" |
| Persistence | Events stored durably; used for historical playback |

## 5. Graph Model

Nodes: Central Decision Engine, specialist agents, tools, verification, tasks.
Edges: assignment, tool call, handoff, dependency.

The graph is a **pure function of the event log**: replaying events reproduces the same graph. This enables historical playback and makes testing straightforward.

### Event Flow Architecture

![Backend to Extension and Graph Event Flow Diagram](architecture/event-flow.svg)

Source diagram: [event-flow.svg](architecture/event-flow.svg).

## 6. Motion Principles

- Smooth, restrained transitions; spring-based where appropriate.
- Subtle pulse for active execution.
- Animated edges or particles only for real handoffs.
- Clear success, warning, and failure states.
- Support `prefers-reduced-motion`.
- Avoid excessive glow, bounce, and continuous animation.

Libraries: React Flow (`@xyflow/react`) for graph and layout, Motion for React for transitions.

## 7. Testing

- Replay recorded event logs and assert the resulting graph state.
- Test out-of-order, duplicate, and missing events.
- Verify no animation occurs without a corresponding event.
- Test reconnect and resume behaviour.

## 8. Adding an Event Type

1. Define it in `packages/event-schemas` (TypeScript type and Pydantic model).
2. Bump `schema_version` if the payload changes.
3. Emit it from the backend at the real moment it happens.
4. Define the visualization and timeline behaviour.
5. Add replay tests.
6. Add a row to the table above.
