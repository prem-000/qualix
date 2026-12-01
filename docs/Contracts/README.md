# QAG Contracts

> Formal task, event, agent input/output, finding, and API contracts derived from the [QAG documentation](../README.md).

Source documents: [Architecture](../ARCHITECTURE.md) · [Backend](../BACKEND.md) · [Agents](../AGENTS.md) · [Events](../EVENTS.md) · [Integrations](../INTEGRATIONS.md) · [Extension](../EXTENSION.md) · [Website](../WEBSITE.md) · [Security](../SECURITY.md) · [Plan](../PLAN.md) · [Contributing](../CONTRIBUTING.md).

---

## 1. Contract Specifications

| Contract Document | Covers | Canonical Schema Package |
|---|---|---|
| [TASK_CONTRACT.md](TASK_CONTRACT.md) | `Task`, `TaskDependency`, `Attempt`, `Evidence`, `ChangeRecord`, and Task State Machine | [`packages/shared-types`](../../packages/shared-types/README.md) |
| [AGENT_CONTRACT.md](AGENT_CONTRACT.md) | Specialist Agent Roster, Agent Input (Task Envelope), Agent Output (Normalized Result), permissions, limits | [`packages/shared-types`](../../packages/shared-types/README.md) |
| [FINDING_CONTRACT.md](FINDING_CONTRACT.md) | Persisted `Finding` and tool-level `NormalizedToolFinding` (`NormalizedFindings`) | [`packages/shared-types`](../../packages/shared-types/README.md) |
| [EVENT_CONTRACT.md](EVENT_CONTRACT.md) | Shared `EventEnvelope`, all 16 typed event payloads, replay & visualization rules | [`packages/event-schemas`](../../packages/event-schemas/README.md) |
| [API_CONTRACT.md](API_CONTRACT.md) | OpenAPI 3.1.0 REST + SSE contract, typed errors, idempotency, grounded chat | [`packages/api-contracts`](../../packages/api-contracts/README.md) |

## 2. Schema Architecture Map

```text
packages/
├── shared-types/schemas/
│   ├── common.schema.json              # Shared IDs, enums, TypedRef, Actor, FileRef
│   ├── task.schema.json                # Task + TaskDependency + TaskTransition
│   ├── attempt.schema.json             # Execution Attempt record
│   ├── evidence.schema.json            # Verification / execution Evidence
│   ├── change-record.schema.json       # Workspace / Git ChangeRecord
│   ├── finding.schema.json             # Authoritative persisted Finding
│   ├── normalized-finding.schema.json  # Tool Registry NormalizedFindings item
│   ├── agent-input.schema.json         # Uniform Agent Input (Task Envelope)
│   ├── agent-output.schema.json        # Uniform Agent Output (Normalized Result)
│   └── project.schema.json             # Project, Requirement, Decision, Approval, AuditLog
├── event-schemas/schemas/
│   ├── event-envelope.schema.json      # Common Event Envelope
│   ├── event.schema.json               # Discriminated union of all 16 event types
│   └── payloads/*.schema.json          # Per-event payload schemas
└── api-contracts/
    ├── openapi.yaml / openapi.json     # OpenAPI 3.1.0 contract (/api/v1)
    └── schemas/*.schema.json           # Endpoint request/response schemas
```

## 3. Versioning & Compatibility Policy

Per [CONTRIBUTING.md](../CONTRIBUTING.md#contracts):

1. **Draft 2020-12 JSON Schema**: All `.schema.json` files target JSON Schema Draft 2020-12 (`https://json-schema.org/draft/2020-12/schema`), matching OpenAPI 3.1.0 and Pydantic v2.
2. **`schema_version` field**: Domain entities, agent envelopes, and events include `schema_version` (`integer >= 1`, currently `1`). Breaking payload changes require incrementing `schema_version`.
3. **API Versioning**: HTTP routes are served under `/api/v1` (`info.version: "1.0.0"`).
4. **Single Source of Truth**: Clients (`apps/extension`, `apps/web`) and agents (`agents/`) must consume these shared contracts rather than maintaining competing schemas or independent completion rules.
