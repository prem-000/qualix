# P1-11: Agent Envelope & Timeout Spike

- **Date:** 2026-11-29
- **Status:** Completed (Passed)
- **Sources exercised:**
  - [agent-input.schema.json](../../packages/shared-types/schemas/agent-input.schema.json)
  - [agent-output.schema.json](../../packages/shared-types/schemas/agent-output.schema.json)
  - [supervisor.py](../../core/agent_supervisor/supervisor.py)

## 1. Objective

Build an `AgentInput` envelope from a task, validate a stub `AgentOutput`, confirm `status: "verified"` is rejected by schema, and validate a `timed_out` output envelope.

## 2. Observed Results

Executed against Draft 2020-12 `make_validator`:
- `AgentInput` (with `objective`, `scope`, `acceptance_criteria`, `context_refs`, `allowed_tools`, `permissions`, `limits`): **VALID**.
- Stub `AgentOutput` with `status: "completed_unverified"`: **VALID**.
- `AgentOutput` with `status: "verified"`: **REJECTED** (`ValidationError`) — specialist agents cannot self-verify.
- `AgentOutput` with `status: "timed_out"` and `error: {code: "TIMEOUT", retryable: true}`: **VALID** — aligns with G-01 and `ExecutionSupervisor.run_attempt()`.
