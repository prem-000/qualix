# Event Envelope and Live Visualization Contract

> Authoritative contract for QAG's immutable project event stream driving the extension, website timeline, and Live Agent Activity Graph.

Derived from [EVENTS.md](../EVENTS.md), [BACKEND.md](../BACKEND.md), and [PLAN.md](../PLAN.md). See also: [Event Flow Diagram](../architecture/event-flow.svg).

## Schema Files

- [`packages/event-schemas/schemas/event-envelope.schema.json`](../../packages/event-schemas/schemas/event-envelope.schema.json)
- [`packages/event-schemas/schemas/event.schema.json`](../../packages/event-schemas/schemas/event.schema.json)
- [`packages/event-schemas/schemas/payloads/*.schema.json`](../../packages/event-schemas/schemas/payloads)

---

## 1. Core Guarantees

1. **Real activity only** ([EVENTS.md](../EVENTS.md#1-principle)): Events are emitted strictly by the backend when state transitions, tool calls, handoffs, or verification steps actually happen. The UI must never fabricate activity.
2. **Idempotency & strict ordering**: Every event has a globally unique `id` (for deduplication) and a monotonically increasing per-project `sequence >= 1` (for strict ordering and replay).
3. **Pure-function graph replay**: Replaying stored events in `sequence` order deterministically reconstructs the Live Agent Activity Graph.
4. **Gap-free resume**: Clients reconnect with `last_event_id` (query parameter or `Last-Event-ID` header); missed events are replayed before live streaming resumes.

## 2. Shared Event Envelope (`event-envelope.schema.json`)

| Field | Type | Purpose |
|---|---|---|
| `id` | `EntityId` | Unique event ID for deduplication (e.g. `evt_01HZX...`) |
| `project_id` | `EntityId` | Owning project slug/identifier |
| `sequence` | `integer >= 1` | Monotonic per-project sequence number |
| `type` | `EventType` | One of the 16 canonical event types |
| `occurred_at` | `date-time` | UTC timestamp when the backend recorded the event |
| `task_id` | `EntityId \| null` | Correlated task ID (`null` for project-level events such as `plan.revised`) |
| `attempt` | `integer >= 1 \| null` | Correlated execution attempt number |
| `actor` | `{ kind, name, id? }` | Originator (`agent`, `system`, `user`, `tool`, or `extension`) |
| `payload` | `object` | Typed payload validated by `event.schema.json` |
| `schema_version` | `integer >= 1` | Payload evolution version (currently `1`) |

## 3. Event Catalog (16 Event Types)

| Event Type | Payload Schema | Scope Requirement | Visualization Behaviour |
|---|---|---|---|
| `agent.assigned` | `agent-assigned.schema.json` | Requires `task_id`, `attempt` | Agent node appears linked to task |
| `agent.started` | `agent-started.schema.json` | Requires `task_id`, `attempt` | Agent node pulses (active) |
| `tool.started` | `tool-started.schema.json` | Requires `task_id`, `attempt` | Edge to tool node activates |
| `tool.finished` | `tool-finished.schema.json` | Requires `task_id`, `attempt` | Edge returns to idle; shows status |
| `agent.handoff` | `agent-handoff.schema.json` | Requires `task_id`, `attempt` | Animated edge between agents |
| `agent.finished` | `agent-finished.schema.json` | Requires `task_id`, `attempt` | Node shows `completed_unverified` or terminal failure |
| `verification.started` | `verification-started.schema.json` | Requires `task_id`, `attempt` | Flow moves to verification node |
| `verification.passed` | `verification-passed.schema.json` | Requires `task_id`, `attempt` | Success state with attached `evidence_refs` |
| `verification.failed` | `verification-failed.schema.json` | Requires `task_id`, `attempt` | Warning/failure state with `finding_ids` |
| `attempt.retry` | `attempt-retry.schema.json` | Requires `task_id`, `attempt >= 2` | New attempt badge and edge |
| `task.status_changed` | `task-status-changed.schema.json` | Requires `task_id` | Timeline entry and task state transition |
| `task.next_selected` | `task-next-selected.schema.json` | `task_id` string or `null` | Next eligible path highlighted |
| `change.detected` | `change-detected.schema.json` | Project or task scoped | Timeline entry for workspace/Git changes |
| `approval.requested` | `approval-requested.schema.json` | Project or task scoped; requires `diff_ref` when `action_type == "apply_patch"` | Pending human approval marker |
| `approval.recorded` | `approval-recorded.schema.json` | Project or task scoped | Approval decision (`approve`/`reject`/`rework`) |
| `plan.revised` | `plan-revised.schema.json` | Project or task scoped | Timeline entry + plan version bump |
