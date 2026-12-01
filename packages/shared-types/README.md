# `@qag/shared-types`

Canonical JSON Schema (Draft 2020-12) definitions for core Quality Assurance Guardian (QAG) domain entities shared across the backend (`apps/api`, `core/`), specialist agents (`agents/`), IDE extension (`apps/extension`), and web application (`apps/web`).

## Schemas

| File | Description | Source Docs |
|---|---|---|
| [`schemas/common.schema.json`](schemas/common.schema.json) | Shared IDs, typed references, actors, agent identifiers, enums, file locations, and timestamps | [ARCHITECTURE.md](../../docs/ARCHITECTURE.md), [BACKEND.md](../../docs/BACKEND.md), [AGENTS.md](../../docs/AGENTS.md) |
| [`schemas/task.schema.json`](schemas/task.schema.json) | Master plan `Task`, dependencies, optimistic concurrency `version`, and state machine constraints | [BACKEND.md](../../docs/BACKEND.md), [ARCHITECTURE.md](../../docs/ARCHITECTURE.md) |
| [`schemas/attempt.schema.json`](schemas/attempt.schema.json) | Immutable execution attempt history for a task | [BACKEND.md](../../docs/BACKEND.md), [AGENTS.md](../../docs/AGENTS.md) |
| [`schemas/evidence.schema.json`](schemas/evidence.schema.json) | Verification artifacts and execution evidence records | [BACKEND.md](../../docs/BACKEND.md), [AGENTS.md](../../docs/AGENTS.md) |
| [`schemas/change-record.schema.json`](schemas/change-record.schema.json) | Workspace and Git file changes with optional task association | [BACKEND.md](../../docs/BACKEND.md), [EXTENSION.md](../../docs/EXTENSION.md) |
| [`schemas/finding.schema.json`](schemas/finding.schema.json) | Authoritative quality, security, verification, and conflict findings | [BACKEND.md](../../docs/BACKEND.md), [WEBSITE.md](../../docs/WEBSITE.md), [INTEGRATIONS.md](../../docs/INTEGRATIONS.md) |
| [`schemas/normalized-finding.schema.json`](schemas/normalized-finding.schema.json) | Normalized scanner/test-tool output shape (`NormalizedFindings`) | [INTEGRATIONS.md](../../docs/INTEGRATIONS.md) |
| [`schemas/agent-input.schema.json`](schemas/agent-input.schema.json) | Task-scoped agent input envelope with permissions and execution limits | [AGENTS.md](../../docs/AGENTS.md), [SECURITY.md](../../docs/SECURITY.md) |
| [`schemas/agent-output.schema.json`](schemas/agent-output.schema.json) | Normalized agent output (`completed_unverified`, never `verified`) | [AGENTS.md](../../docs/AGENTS.md) |
| [`schemas/project.schema.json`](schemas/project.schema.json) | Supporting `Project`, `Requirement`, `Decision`, `Approval`, and `AuditLog` entities | [BACKEND.md](../../docs/BACKEND.md), [PLAN.md](../../docs/PLAN.md) |

## Core Invariants Enforced by Schema

1. **Evidence-based completion**: `task.schema.json` requires at least one entry in `evidence_refs` whenever `status` is `"Verified"`.
2. **Agents never self-verify**: `agent-output.schema.json` excludes `"verified"` from `status`. Only `"completed_unverified"` and non-verified terminal states are permitted.
3. **Unassigned workspace changes allowed**: `change-record.schema.json` permits `task_id: null` when evidence does not support task linkage.
4. **Versioned evolution**: Top-level contracts carry `schema_version` (`integer >= 1`).
