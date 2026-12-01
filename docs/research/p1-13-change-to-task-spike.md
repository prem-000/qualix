# P1-13: Change-to-Task Association Spike

- **Date:** 2026-11-29
- **Status:** Completed (Passed)
- **Sources exercised:**
  - [change-record.schema.json](../../packages/shared-types/schemas/change-record.schema.json)
  - [manager.py](../../core/project_state/manager.py)

## 1. Objective

Measure how often workspace `ChangeRecord` items resolve to a concrete `task_id` via `association_evidence` (`developer_selected`, `agent_attempt`, `task_scope`, `branch_name`) versus falling back to `unassigned`.

## 2. Observed Results

Ran a deterministic resolution spike across 6 representative workspace changes against 2 active tasks (`TASK-AUTH`, `TASK-UI`):

| Precedence | `association_evidence` | Matched | Notes |
|---|---|---|---|
| 1 | `developer_selected` | 1 | Explicit developer attribution in IDE/UI |
| 2 | `agent_attempt` | 1 | Change emitted during an active agent attempt |
| 3 | `task_scope` | 2 | Path matched task `scope` globs (`apps/api/authentication/**`, `apps/web/src/components/**`) |
| 4 | `branch_name` | 1 | Git branch (`feat/auth-fix`) matched task branch |
| 5 | `unassigned` | 1 | Shared root file (`pyproject.toml` on `main`) |

- **Resolution rate:** **5 / 6 (83.3%)** resolved cleanly; **1 / 6 (16.7%)** marked `unassigned` for human or Change Intelligence triage.

## 3. Conclusion

Priority order (`developer_selected` → `agent_attempt` → `task_scope` → `branch_name` → `unassigned`) handles normal feature work deterministically while safely surfacing ambiguous root-config edits as `unassigned` instead of misattributing them.
