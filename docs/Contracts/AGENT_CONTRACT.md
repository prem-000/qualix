# Specialist Agent Input and Output Contract

> Uniform envelope and normalized result contract implemented by all QAG specialist agents.

Derived from [AGENTS.md](../AGENTS.md), [ARCHITECTURE.md](../ARCHITECTURE.md), [INTEGRATIONS.md](../INTEGRATIONS.md), and [SECURITY.md](../SECURITY.md).

## Schema Files

- [`packages/shared-types/schemas/agent-input.schema.json`](../../packages/shared-types/schemas/agent-input.schema.json)
- [`packages/shared-types/schemas/agent-output.schema.json`](../../packages/shared-types/schemas/agent-output.schema.json)
- [`packages/shared-types/schemas/common.schema.json`](../../packages/shared-types/schemas/common.schema.json) (`$defs/AgentIdentifier`)

---

## 1. Core Invariants

1. **Task-scoped context only** ([AGENTS.md](../AGENTS.md#1-principles)): Agents receive only `objective`, `scope`, `acceptance_criteria`, and explicit `context_refs` for the assigned attempt—never competing master plans or unrestricted workspace access.
2. **Agents never self-verify** ([AGENTS.md](../AGENTS.md#4-agent-contract)): `agent-output.schema.json` strictly forbids `"verified"` in `status`. Valid statuses are:
   - `completed_unverified`
   - `failed`
   - `timed_out`
   - `blocked`
   - `cancelled`
   - `conflict_detected`
3. **Claims vs. evidence**: Agent `claims` are treated as `agent_reported_unverified` until the Verification Engine and Independent Evidence Auditor validate attached `evidence`.
4. **Untrusted-data boundary** ([SECURITY.md](../SECURITY.md#prompt-injection)): Files, documentation, and tool output referenced in `context_refs` are untrusted data. Content read by an agent must never alter `permissions`, `scope`, `allowed_tools`, or `limits`.

## 2. Registered Agent Identifiers (`AgentIdentifier`)

### Core Roster ([AGENTS.md Section 2](../AGENTS.md#2-agent-roster))
- `change_intelligence` *(MVP)*
- `requirement_traceability`
- `implementation` *(MVP coordination)*
- `architecture`
- `security`
- `testing` *(MVP)*
- `runtime_behaviour`
- `design_intelligence_supervisor`
- `evidence_auditor` *(MVP verification)*

### Design Intelligence Team ([AGENTS.md Section 3](../AGENTS.md#3-design-intelligence-team))
- `design_thinking`
- `layout_composition`
- `responsive_design`
- `component_intelligence`
- `typography_colour`
- `accessibility`
- `interaction_ux`
- `visual_consistency`
- `visual_regression`
- `design_evidence_auditor`

## 3. Agent Input Envelope (`agent-input.schema.json`)

| Field | Required | Contract Details |
|---|---|---|
| `task_id` | Yes | Target `Task` ID (e.g. `TASK-003`) |
| `attempt` | Yes | 1-based attempt number (`integer >= 1`) |
| `objective` | Yes | Focused task instruction |
| `scope` | Yes | Non-empty array of workspace-relative paths/globs |
| `acceptance_criteria` | Yes | Non-empty array of verifiable criteria |
| `context_refs` | Yes | Typed references (`req:...`, `file:...`, `finding:...`, `artifact:...`) |
| `allowed_tools` | Yes | Least-privilege tool names from the Unified Tool Registry |
| `permissions` | Yes | `network` (default `false`), `install_dependencies` (default `false`), `filesystem`, `requires_approval_for_patches`, `sensitive_commands` |
| `limits` | Yes | `timeout_s`, `max_tool_calls`, plus optional sandbox `memory_mb`, `cpu_cores`, `max_pids` |
| `rework_context` | No | Populated on retry/rework with `reason`, `finding_refs`, and `previous_attempt` |
| `schema_version`, `project_id`, `attempt_id`, `agent`, `issued_at` | No | Runtime envelope metadata (`schema_version` defaults to `1`) |

## 4. Agent Output Result (`agent-output.schema.json`)

| Field | Required | Contract Details |
|---|---|---|
| `task_id` | Yes | Echoed task identifier |
| `attempt` | Yes | Echoed attempt number |
| `status` | Yes | One of `completed_unverified`, `failed`, `timed_out`, `blocked`, `cancelled`, `conflict_detected` |
| `summary` | Yes | Concise execution summary |
| `changes` | Yes | Array of `{ path, type, previous_path?, patch_ref?, requires_approval? }` |
| `findings` | Yes | Array matching `normalized-finding.schema.json` |
| `evidence` | Yes | Array of `{ type, ref, result, tool?, summary? }` |
| `claims` | Yes | Agent assertions (unverified until audited) |
| `handoff_requests` | No | Recommended follow-on handoffs (`{ target_agent, reason, context_refs }`) |
| `error` | No | Structured failure `{ code, message, retryable }` |
| `metrics` | No | `{ tool_calls_used, duration_ms }` |

## 5. Failure, Timeout, and Conflict Semantics

Per [AGENTS.md Section 6](../AGENTS.md#6-handling-failure):
- **Tool errors**: Tool Registry retries up to policy limit with backoff; persistent failure ends the attempt with `status: "failed"` and `error.retryable`.
- **Timeouts**: Execution Supervisor cancels execution, preserves collected partial `evidence`, and marks the attempt `timed_out`.
- **Conflicting file changes**: Agent stops immediately with `status: "conflict_detected"`; scheduler raises a reconciliation decision rather than overwriting files silently.
