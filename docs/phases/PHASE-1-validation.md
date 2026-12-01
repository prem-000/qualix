# Phase 1: Contracts, Validation, and Technical Spikes

> Validate and freeze the contracts, close the gaps planning found, prove the risky assumptions, and decide go or no-go.

Part of the [phase plan](README.md) · Source: [PLAN.md](../PLAN.md#phase-1-research-and-technical-validation) · Contracts: [index](../contracts/README.md) · Gaps: [TRACEABILITY section 4](TRACEABILITY.md#4-contract-gaps-to-resolve-in-phase-1)

---

## Objective

Contracts v1.0.0 and six diagrams exist. This phase proves they are **correct, consistent, and usable**, resolves the gaps, and measures the technical unknowns before any product code is written.

## A. Contract validation and tooling

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P1-01 | Meta-validate every `.schema.json` against Draft 2020-12; resolve all `$ref`s; strict-mode lint; run in CI | S | none | CI job | MVP |
| P1-02 | Write valid and invalid fixtures for every schema, including **negative tests for key invariants** (list below) | M | P1-01 | `packages/*/fixtures` | MVP |
| P1-03 | Codegen spike: Pydantic v2 models and TypeScript types from schemas, typed API client from `openapi.yaml`, OpenAPI linting. Choose tools and whether output is committed or built | M | P1-01 | Pipeline and ADR | MVP |
| P1-04 | Cross-consistency audit: ER diagram vs schemas vs [BACKEND data model](../BACKEND.md#5-data-model-overview); 16 event types vs [EVENTS](../EVENTS.md) and event-flow diagram; agent IDs vs [AGENTS](../AGENTS.md); endpoints vs [WEBSITE](../WEBSITE.md) and [EXTENSION](../EXTENSION.md) needs | M | P1-01 | Mismatch list | MVP |
| P1-05 | Resolve gaps G-01 to G-08 ([list](TRACEABILITY.md#4-contract-gaps-to-resolve-in-phase-1)): decide, update schemas, docs, and diagrams | M | P1-04 | Updated contracts | MVP |
| P1-06 | Freeze contracts (tag); add CI guard that fails on schema changes without a `schema_version` or API version decision | S | P1-02, P1-05 | Tagged release | MVP |

**Invariants that need negative tests (P1-02):**

| Invariant | Source |
|---|---|
| Agent output with `status: "verified"` is rejected | [AGENT_CONTRACT](../contracts/AGENT_CONTRACT.md#1-core-invariants) |
| Task `Verified` without at least one `evidence_refs` is rejected | [TASK_CONTRACT](../contracts/TASK_CONTRACT.md#1-task-contract-rules) |
| Task without owner, scope, or acceptance criteria is rejected | TASK_CONTRACT |
| `attempt.retry` with `attempt` below 2 is rejected | [EVENT_CONTRACT](../contracts/EVENT_CONTRACT.md#3-event-catalog-16-event-types) |
| Agent-scoped events without `task_id` and `attempt` are rejected | EVENT_CONTRACT |
| Chat `verified_fact` segment without record refs is rejected | [API_CONTRACT](../contracts/API_CONTRACT.md#3-project-intelligence-chat-grounding-contract-chatschemajson) |
| `private_ide_chat_accessed: true` is rejected | API_CONTRACT |
| Empty `scope` or `acceptance_criteria` in agent input is rejected | AGENT_CONTRACT |
| Finding without `evidence_id`, `file_refs`, or `certainty` is rejected | [FINDING_CONTRACT](../contracts/FINDING_CONTRACT.md#1-two-stage-lifecycle) |

## B. Technical spikes (throwaway code; results written down)

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P1-07 | **VS Code spike** against a mock server, following [extension-backend-sync](../architecture/diagrams/extension-backend-sync.svg): SecretStorage token, file watcher, Git diff, debounce, ignore rules, secret scan, redaction | M | none | `docs/research/vscode-spike.md` | MVP |
| P1-08 | **Antigravity/ACP spike:** session create, resume, permissions, event streaming, compatibility | M | none | `docs/integrations/antigravity-acp.md` | MVP (decision) |
| P1-09 | **Sandbox spike** matching Gate 4 of [sandbox-trust-boundary](../architecture/diagrams/sandbox-trust-boundary.svg): non-root, read-only rootfs, dropped caps, network off, CPU/memory/PID/time limits, workspace mount, SHA-256 artifact output | M | none | `docs/security/sandbox-spike.md` | MVP |
| P1-10 | **Planner spike:** LLM output validates against task and plan schemas; measure valid-plan rate and failure modes | M | P1-01 | Report | MVP |
| P1-11 | **Agent envelope spike:** build an `AgentInput` from a task, run a stub agent, validate `AgentOutput`, confirm `verified` is impossible, run a timeout case | S | P1-01 | Report | MVP |
| P1-12 | **Model provider spike:** auth, limits, pricing, latency; cost per planning and per verification call | S | none | Provider report | MVP |
| P1-13 | **Change-to-task spike:** how often `association_evidence` (`task_scope`, `branch_name`, `developer_selected`, `agent_attempt`) resolves vs `unassigned` | M | P1-07 | Accuracy notes | MVP |

## C. Research

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P1-14 | Competitive comparison matrix (README classification) | M | none | `docs/research/comparison.md` | MVP |
| P1-15 | Repository review: license, maintenance, security (adoption checklist) | M | none | `docs/integrations/<tool>.md` | MVP (core tools) |
| P1-16 | Interview 5 to 10 developers who use several AI agents | M | none | Summary | MVP |

## D. Decisions (ADRs)

| ID | Decision | Size | Depends on |
|---|---|---|---|
| P1-17 | LangGraph vs custom orchestrator | S | P1-10, P1-11 |
| P1-18 | Event transport: confirm **SSE** (the API contract already specifies `text/event-stream`); update docs that say "SSE or WebSocket" | S | P1-07 |
| P1-19 | Topology: Redis for pub/sub, queue, backpressure and a separate execution worker, as in [deployment](../architecture/diagrams/deployment.svg), vs simpler single-process MVP | M | P1-09 |
| P1-20 | Sandbox technology and network policy | S | P1-09 |
| P1-21 | Sync model: `upload_diff_mode` defaults, data minimization, workspace scope | M | P1-07, P1-13 |
| P1-22 | Artifact storage: object store vs protected volume; checksum and retention policy | S | P1-09 |
| P1-23 | Tenancy: single vs multi-tenant isolation | S | none |
| P1-24 | Define the MVP slice (the six walking-skeleton steps) and run the **go/no-go review**; re-estimate | S | all above |

## Exit Criteria (G1)

- [x] All schemas validate; CI enforces it; fixtures cover every schema (`validate_schemas.py`, `validate_contracts.py`, 38 schemas, 170 contract tests pass).
- [x] Every invariant in the table above has a passing negative test.
- [x] Codegen pipeline produces Pydantic models, TypeScript types, and an API client from the contracts (`codegen.py --check`, `codegen_models.py --check`, TS build/typecheck pass).
- [x] Cross-consistency audit complete; no unresolved mismatches ([p1-04-cross-consistency-audit.md](../research/p1-04-cross-consistency-audit.md)).
- [x] Gaps G-01 to G-08 resolved and reflected in schemas, docs, and diagrams ([p1-05-gap-resolutions-draft.md](../research/p1-05-gap-resolutions-draft.md)).
- [x] Contracts frozen and CI version-bump guard added ([check_version_guard.py](../../scripts/contracts/check_version_guard.py), [.github/workflows/contracts.yml](../../.github/workflows/contracts.yml)); tag `contracts-v1.0.0` pending `git init`/remote push.
- [x] Every spike has a written result; ACP integration path decided ([antigravity-acp.md](../integrations/antigravity-acp.md) — workspace-only MVP).
- [x] Sandbox spike demonstrates all Gate 4 controls in policy & local runner tests ([sandbox-spike.md](../security/sandbox-spike.md)); live Docker daemon test (`test_live_docker_sandbox_controls_when_daemon_running`) to be verified in Linux CI / with Docker Desktop running.
- [x] Planner valid-plan rate and per-task model cost are acceptable ([p1-10-planner-spike.md](../research/p1-10-planner-spike.md), [p1-12-model-provider-spike.md](../research/p1-12-model-provider-spike.md)).
- [ ] Comparison matrix done without uniqueness claims ([comparison.md](../research/comparison.md)); developer interviews protocol ready ([p1-16-developer-interviews.md](../research/p1-16-developer-interviews.md) — pending human execution).
- [x] ADRs recorded; **go/no-go decision recorded** ([p1-24-mvp-go-no-go.md](../research/p1-24-mvp-go-no-go.md) — Conditional GO).

## Risks and Fallbacks

| Risk | Fallback |
|---|---|
| Schemas and diagrams disagree widely | Treat schemas plus contract docs as authoritative; regenerate diagrams |
| Codegen output is poor for some constructs (`if`/`then`, unions) | Hand-written wrappers around generated types; keep schema validation at runtime |
| ACP lacks needed capabilities | Workspace-only integration; keep `acp-adapter` out of MVP |
| Planner output often invalid | Start with developer-authored plans validated by the engine |
| Costs too high | Fewer model steps; deterministic checks first |
| Weak demand in interviews | Narrow to the verification loop before investing further |
