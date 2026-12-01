# `@qag/api-contracts`

OpenAPI 3.1.0 specification and JSON Schema (Draft 2020-12) request/response contracts for the shared QAG FastAPI backend (`apps/api`).

## Contents

| File | Description |
|---|---|
| [`openapi.yaml`](openapi.yaml) | Authoritative OpenAPI 3.1.0 contract (base path `/api/v1`) |
| [`openapi.json`](openapi.json) | Machine-generated JSON equivalent of `openapi.yaml` |
| [`schemas/error-response.schema.json`](schemas/error-response.schema.json) | Typed API error response envelope |
| [`schemas/auth.schema.json`](schemas/auth.schema.json) | `POST /auth/login` and `POST /auth/refresh` contracts |
| [`schemas/project.schema.json`](schemas/project.schema.json) | `POST /projects` and `GET /projects/{id}` contracts |
| [`schemas/workspace-changes.schema.json`](schemas/workspace-changes.schema.json) | `POST /projects/{id}/changes` idempotent sync contract |
| [`schemas/plan.schema.json`](schemas/plan.schema.json) | `GET /projects/{id}/plan` master plan & dependency graph response |
| [`schemas/task-detail.schema.json`](schemas/task-detail.schema.json) | `GET /projects/{id}/tasks/{task_id}` detailed task, attempt, and evidence contract |
| [`schemas/approval.schema.json`](schemas/approval.schema.json) | `POST /projects/{id}/approvals` approve / reject / rework contract |
| [`schemas/findings-response.schema.json`](schemas/findings-response.schema.json) | `GET /projects/{id}/findings` paginated findings response |
| [`schemas/chat.schema.json`](schemas/chat.schema.json) | `POST /projects/{id}/chat` project-grounded chat with certainty labels and record citations |

## API Contract Rules (`docs/BACKEND.md`)

- **API Versioning**: All endpoints are versioned under `/api/v1`.
- **Typed Errors**: All non-2xx responses return `ErrorResponse` with machine-readable `code`, `message`, `details`, `request_id`, and `timestamp`.
- **Idempotency**: Write endpoints accept client-supplied `Idempotency-Key` headers (and `batch_id` on workspace change sync).
- **Optimistic Concurrency**: Task/plan mutations validate expected versions and return `409 Conflict` on stale writes.
- **No Secrets to Clients**: Credentials and model API keys are never returned in any API schema.
