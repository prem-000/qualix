# Task, Execution, and State Machine Contract

> Authoritative contract for `Task`, `TaskDependency`, `Attempt`, `Evidence`, `ChangeRecord`, and server-enforced task lifecycle transitions.

Derived from [ARCHITECTURE.md](../ARCHITECTURE.md), [BACKEND.md](../BACKEND.md), [EXTENSION.md](../EXTENSION.md), and [PLAN.md](../PLAN.md). See also: [Full Task Flow](../architecture/full-task-flow.svg) · [Database ER](../architecture/database-er.svg).

## Schema Files

- [`packages/shared-types/schemas/task.schema.json`](../../packages/shared-types/schemas/task.schema.json)
- [`packages/shared-types/schemas/attempt.schema.json`](../../packages/shared-types/schemas/attempt.schema.json)
- [`packages/shared-types/schemas/evidence.schema.json`](../../packages/shared-types/schemas/evidence.schema.json)
- [`packages/shared-types/schemas/change-record.schema.json`](../../packages/shared-types/schemas/change-record.schema.json)
- [`packages/shared-types/schemas/project.schema.json`](../../packages/shared-types/schemas/project.schema.json)

---

## 1. Task Contract Rules

1. **Mandatory planning fields** ([ARCHITECTURE.md](../ARCHITECTURE.md#decision-rules)): Every task must specify an `owner`, non-empty `scope` (workspace-relative paths/globs), and non-empty `acceptance_criteria`.
2. **Optimistic concurrency** ([BACKEND.md](../BACKEND.md#5-data-model-overview)): Every `Task` carries a monotonic `version >= 1` incremented on each state change. Concurrent stale updates fail with HTTP `409 Conflict`.
3. **Evidence-based completion** ([BACKEND.md](../BACKEND.md#6-task-state-machine)): `status: "Verified"` may **only** be set server-side by the Verification Engine and requires `evidence_refs.length >= 1` (enforced by JSON Schema `if`/`then` validation).
4. **Soft history**: Tasks, attempts, and evidence preserve immutable history (`archived_at` instead of destructive deletion; retries create new `Attempt` records).

## 2. Task State Machine

Legal transitions enforced server-side (`$defs/TaskTransition` in [`task.schema.json`](../../packages/shared-types/schemas/task.schema.json)):

```mermaid
stateDiagram-v2
    [*] --> Planned
    Planned --> Ready: Dependencies satisfied
    Ready --> Assigned: Scheduler assigns agent
    Assigned --> InProgress: Execution starts
    InProgress --> Verification: Agent reports completion
    Verification --> Verified: Acceptance criteria pass (evidence attached)
    Verification --> Rework: Verification fails (finding created)
    Rework --> Ready: Correction required
    InProgress --> Ready: Retryable failure / timeout / cancel (G-01)
    InProgress --> Blocked: Dependency, conflict, or retries exhausted
    Blocked --> Ready: Blocker resolved
    Verified --> [*]
```

| From | Allowed Next States | Trigger / Guard |
|---|---|---|
| `null` (initial) | `Planned` | Master Planner creates task |
| `Planned` | `Ready` | All tasks in `depends_on` are `Verified` |
| `Ready` | `Assigned` | Next-Step Decision Engine + Task Scheduler select and assign an agent |
| `Assigned` | `InProgress` | Specialist agent begins execution (`agent.started`) |
| `InProgress` | `Verification`, `Blocked`, `Ready` | Agent reports `completed_unverified` (`Verification`), hits blocker/conflict/exhausted retries (`Blocked`), or hits retryable `failed`/`timed_out`/`cancelled` with budget remaining (`Ready`, emits `attempt.retry`) |
| `Verification` | `Verified`, `Rework` | Verification Engine validates criteria + evidence (`Verified`) or rejects with finding (`Rework`) |
| `Rework` | `Ready` | Rework feedback attached and task re-queued |
| `Blocked` | `Ready` | Blocker or file conflict resolved |

## 3. Next-Task Selection Rules

From [ARCHITECTURE.md](../ARCHITECTURE.md#next-task-selection-outline):
1. Filter tasks whose `depends_on` tasks are all `Verified`.
2. Exclude `Blocked` tasks and tasks already `Assigned`, `InProgress`, `Verification`, or `Verified`.
3. Rank eligible `Ready` tasks by `priority` (`critical` > `high` > `medium` > `low`), unblock value, and `rework_count`/rework urgency.
4. Check resource, agent availability, and overlapping `scope` file-conflict constraints.
5. Record a `Decision` (`kind: "next_task_selected"`) with `rationale` and emit `task.next_selected`.

## 4. Workspace `ChangeRecord` Contract

From [EXTENSION.md](../EXTENSION.md#6-change-to-task-association) and [BACKEND.md](../BACKEND.md#5-data-model-overview):
- `task_id` is **nullable**: when supporting evidence (`task_scope`, `branch_name`, `developer_selected`, `agent_attempt`) is absent or ambiguous, set `task_id: null` and `association_evidence: "unassigned"`.
- Overlapping edits across tasks/agents set `conflict_detected: true` and trigger reconciliation rather than silent overwrites.
- `diff_summary` must be secret-scanned and data-minimized; `.env` files, credentials, and private IDE chat contents are never collected.
