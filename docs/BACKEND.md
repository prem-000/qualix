# Backend

> The shared FastAPI backend serving both the IDE extension and the web application.

Part of the [QAG documentation](../README.md). See also: [Architecture](ARCHITECTURE.md) · [Events](EVENTS.md) · [Security](SECURITY.md) · [Extension](EXTENSION.md).

---

## 1. Responsibilities

- Authentication and project access control.
- Project registration and synchronization.
- API gateway and backend services.
- Event streaming to the extension and website.
- Chat retrieval and project context services.
- Interfaces to the Central Decision Engine and agent execution.

The backend is the **only** writer of authoritative project state. Clients propose and display; they do not decide.

## 2. Stack

| Concern | Technology |
|---|---|
| Framework | Python, FastAPI |
| Validation | Pydantic |
| Database | PostgreSQL |
| ORM / migrations | SQLAlchemy, Alembic |
| Live updates | Server-Sent Events (SSE) |
| Event broker / jobs | PostgreSQL-backed queue/LISTEN-NOTIFY in Phase 2; Redis added in Phase 4/6 when horizontal scaling requires it |
| Execution isolation | Docker |
| Tests | Pytest |

See [Deployment Diagram](architecture/deployment.svg) for how the web app, FastAPI backend, PostgreSQL, Redis, and Docker sandbox are deployed across tiers.

## 3. Layout

```text
apps/api/
├── routes/           # HTTP and streaming endpoints
├── authentication/   # Identity, tokens, project authorization
├── projects/         # Registration, membership, settings
├── events/           # Event ingestion, persistence, fan-out
├── chat/             # Project Intelligence Chat services
└── synchronization/  # Extension sync, conflict detection

core/
├── orchestrator/  decision-engine/  project-planner/  project-state/
├── task-scheduler/  model-router/  agent-supervisor/
└── tool-registry/  verification/  evidence-auditor/
```

`apps/api` handles transport and access control. Domain logic lives in `core/` so it can be tested without HTTP.

## 4. API Surface (proposed)

> Illustrative. Finalize in `packages/api-contracts` as an OpenAPI contract before implementation.

| Area | Endpoint | Purpose |
|---|---|---|
| Auth | `POST /auth/login`, `POST /auth/refresh` | Session and token management |
| Projects | `POST /projects` | Register a project |
| Projects | `GET /projects/{id}` | Project summary and phase |
| Sync | `POST /projects/{id}/changes` | Receive workspace change batches (idempotent) |
| Plan | `GET /projects/{id}/plan` | Master plan and task graph |
| Tasks | `GET /projects/{id}/tasks/{task_id}` | Task detail, attempts, evidence |
| Approvals | `POST /projects/{id}/approvals` | Record approve / reject / rework |
| Findings | `GET /projects/{id}/findings` | Quality and verification findings |
| Chat | `POST /projects/{id}/chat` | Project-grounded question |
| Events | `GET /projects/{id}/events/stream` | Live event stream (SSE, `text/event-stream`) |

Rules: version the API, validate every request with Pydantic, return typed errors, and make all write endpoints idempotent via client-supplied keys.

## 5. Data Model (overview)

| Entity | Key fields |
|---|---|
| Project | id, name, owner, settings, current_phase |
| Requirement | id, project_id, text, source, status |
| Task | id, project_id, name, status, priority, owner, scope, acceptance_criteria, version |
| TaskDependency | task_id, depends_on_task_id |
| Attempt | id, task_id, agent, started_at, ended_at, outcome |
| ChangeRecord | id, project_id, path, change_type, task_id (nullable), detected_at |
| Evidence | id, task_id, attempt_id, type, artifact_ref, result |
| Finding | id, project_id, category, severity, evidence_id, file_refs |
| Decision | id, project_id, kind, rationale, created_at |
| Approval | id, subject_ref, decision, actor, created_at |
| Event | id, project_id, type, payload, sequence, created_at |
| AuditLog | id, actor, action, target, created_at |

Use stable IDs, timestamps, versioning (optimistic concurrency), and soft history. Migrations are managed with Alembic. Artifacts (screenshots, logs) live in object storage or a protected volume, referenced from Evidence.

### Database Entity-Relationship Diagram

![Database Entity-Relationship Diagram](architecture/database-er.svg)

Source diagram: [database-er.svg](architecture/database-er.svg).

## 6. Task State Machine

The backend enforces legal transitions server-side.

```mermaid
stateDiagram-v2
    [*] --> Planned
    Planned --> Ready: Dependencies satisfied
    Ready --> Assigned: Scheduler assigns agent
    Assigned --> InProgress: Execution starts
    InProgress --> Ready: Retryable error or timeout (new attempt)
    InProgress --> Verification: Agent reports completion
    Verification --> Verified: Acceptance criteria pass
    Verification --> Rework: Verification fails
    Rework --> Ready: Correction required
    InProgress --> Blocked: Dependency or execution issue
    Blocked --> Ready: Blocker resolved
    Verified --> [*]
```

Invalid transitions are rejected. `Verified` can only be set by the verification engine with attached evidence.

## 7. Events

- Every state change appends an immutable event with a monotonically increasing per-project sequence number.
- Clients reconnect with `last_event_id` to resume without gaps.
- Event processing is idempotent; duplicates are ignored.
- See [EVENTS.md](EVENTS.md) for types and schemas, [Event Flow Diagram](architecture/event-flow.svg) for streaming, and [Extension-to-Backend Sync](architecture/extension-backend-sync.svg) for client sync and retry.

## 8. Project Intelligence Chat

Answers must be grounded in stored project data.

1. Retrieve relevant tasks, changes, findings, and evidence for the question.
2. Pass them to the model with clear instructions and delimiters.
3. Return the answer with references to the records used.
4. Label statements as **verified fact**, **agent-reported (unverified)**, **inference**, or **recommendation**.

The chat must not claim access to private IDE chat content unless a supported integration provides it.

## 9. Model Router

Selects a provider per request using: availability, authentication, user consent, capability, context limits, latency, rate limits, and cost. MVP uses one provider behind a provider abstraction (a common interface so others can be added). Credentials are user-configured or server-managed, never exposed to clients. An IDE subscription does not imply API access.

## 10. Configuration

Use environment variables, documented in `.env.example`. No real secrets are committed.

```bash
# .env.example (illustrative)
DATABASE_URL=postgresql+psycopg://qag:qag@localhost:5432/qag
REDIS_URL=redis://localhost:6379/0
JWT_SECRET=change-me
MODEL_PROVIDER=gemini
MODEL_API_KEY=
SANDBOX_IMAGE=qag-sandbox:latest
```

## 11. Local Development

> Placeholders until the scaffold exists.

```bash
cd apps/api
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn main:app --reload
pytest
```

## 12. Reliability Checklist

- [ ] Idempotent write endpoints and event handlers
- [ ] Optimistic concurrency on tasks and plans
- [ ] Durable job state; recovery of interrupted executions
- [ ] Retry limits with backoff
- [ ] Execution timeouts and cancellation
- [ ] Stale-data indicators when the extension is offline
- [ ] Evidence retention policy
- [ ] Structured logging and audit trail
