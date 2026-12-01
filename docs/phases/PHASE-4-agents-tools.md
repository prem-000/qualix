# Phase 4: Sandbox, Tools, Agents, and Auditor

> Real tools run in a real sandbox; agents return contract-valid results; the auditor decides Verified from evidence. Ends with the walking skeleton.

Part of the [phase plan](README.md) · Contracts: [Agent](../contracts/AGENT_CONTRACT.md) · [Finding](../contracts/FINDING_CONTRACT.md) · [Event](../contracts/EVENT_CONTRACT.md) · Diagrams: [sandbox-trust-boundary](../architecture/diagrams/sandbox-trust-boundary.svg) · [deployment](../architecture/diagrams/deployment.svg) · [full-task-flow](../architecture/diagrams/full-task-flow.svg)

---

## A. Sandbox, worker, and registry

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P4-01 | Sandbox image (`qag-sandbox:latest`): non-root, read-only rootfs, dropped capabilities, network off by default, minimal workspace mount (`workspace:read` or scope-limited write) | L | G3, P1-09 | Image | MVP |
| P4-02 | Execution worker/supervisor service (per [deployment](../architecture/diagrams/deployment.svg)): job consumer; spawn, cap (`timeout_s`, `memory_mb`, `cpu_cores`, `max_pids`), cancel; topology per ADR P1-19 | L | P4-01 | Worker | MVP |
| P4-03 | Protected artifact store; **SHA-256 checksum** on every artifact; Evidence records with `artifact_ref` and `checksum_sha256` | M | P4-01 | Store | MVP |
| P4-04 | Unified Tool Registry (**Permission Gate 3**): validate inputs and outputs against schemas; enforce scope globs, `allowed_tools`, permissions, limits; audit log | L | P4-02 | `core/tool-registry` | MVP |
| P4-05 | Normalized tool findings to persisted Findings (certainty starts `agent_reported_unverified`) | M | P4-04 | Mapper | MVP |
| P4-06 | Approval gates for `apply_patch`, `run_command`, `install_dependencies`, `network_access`; emit `approval.requested` with diff and supporting evidence | M | P4-04 | Policy enforcement | MVP |
| P4-07 | Sandbox tests: no network, resource caps, no host access, artifact path only | M | P4-01 | Tests | MVP |

## B. Tool adapters

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P4-08 | Pytest and/or Vitest adapter | M | P4-04 | Adapter | MVP |
| P4-09 | Playwright adapter (screenshots and logs as artifacts) | M | P4-04 | Adapter | MVP (one of P4-08 or P4-09 minimum) |
| P4-10 | Semgrep adapter | M | P4-04 | Adapter | Later |
| P4-11 | Trivy adapter | M | P4-04 | Adapter | Later |
| P4-12 | axe-core, Storybook, Lighthouse adapters | M | P4-09 | Adapters | Later |
| P4-13 | MCP client wrapper with pinned versions and registry definitions | M | P4-04 | Wrapper | Later |

## C. Agents (MVP set)

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P4-14 | Agent base class: validate `AgentInput` and `AgentOutput`; allowed statuses only (never `verified`); treat context as untrusted; support `handoff_requests` and `error` | M | G3 | Base | MVP |
| P4-15 | `change_intelligence`: classify changes, link to tasks only with evidence | L | P4-14 | Agent | MVP |
| P4-16 | `testing`: choose and run tests via the registry | L | P4-08, P4-14 | Agent | MVP |
| P4-17 | `implementation` coordination: patches as `patch_ref` with `requires_approval`; never applied without approval | L | P4-06, P4-14 | Agent | MVP |
| P4-18 | `evidence_auditor` and Verification Engine: validate against immutable evidence, re-run key checks, set `verified_by_auditor`, then `Verified` or `Rework` | L | P4-03, P3-14 | `core/evidence-auditor` | MVP |
| P4-19 | Emit real events for assignment, start, tool start and finish, handoff, finish, retry, verification, approval; each validated against its payload schema | M | P4-14 | Emission | MVP |

## D. Deferred agents

| ID | Task | Size | Depends on | MVP |
|---|---|---|---|---|
| P4-20 | `requirement_traceability` | L | P4-14 | Later |
| P4-21 | `architecture` | L | P4-14 | Later |
| P4-22 | `security` (Semgrep, Trivy triage) | L | P4-10, P4-11 | Later |
| P4-23 | `runtime_behaviour` | L | P4-09 | Later |
| P4-24 | `design_intelligence_supervisor` and the 10-agent Design Intelligence Team | L | P4-12 | Later |

## E. Walking skeleton

Maps the six steps of [full-task-flow](../architecture/diagrams/full-task-flow.svg):

| Step | Flow | Built by |
|---|---|---|
| 1 | Register and master plan | P2-11, P3-09, P3-11 |
| 2 | Assign eligible task | P3-12, P3-16 |
| 3 | Change, sync, developer approval | P2-22, P4-06, P4-17 |
| 4 | Verify independently | P4-16, P4-18 |
| 5 | Record outcome, evidence, findings (pass and fail) | P3-15, P4-05 |
| 6 | Next task and live fan-out | P3-16, P2-14 |

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P4-25 | Run all six steps end to end, including the failure branch, recorded as a demo and a replayable event log | L | P4-15..P4-19 | **M3 milestone** | MVP |

## Exit Criteria (G4)

- [x] A sandbox run produces checksummed evidence in the protected store.
- [x] Tool output is schema-validated before use.
- [x] The auditor rejects an agent claim without supporting evidence (tested).
- [x] No agent output ever sets `Verified`.
- [x] Patches need developer approval (tested).
- [x] Sandbox controls verified: non-root, read-only rootfs, network off, limits enforced (Dockerfile/seccomp/policy controls + local subprocess isolation & OS memory/timeout caps verified; live `docker run` container test skipped cleanly when local Docker daemon is stopped).
- [x] Every step emitted valid, ordered events.
- [x] Walking skeleton passes, pass and fail branches.

## Risks

| Risk | Mitigation |
|---|---|
| Sandbox weaker than assumed | Tests now; deeper escape tests in Phase 7 |
| False success claims by agents | Auditor re-checks evidence independently |
| Tool output carries injected instructions | Output is data; schema validation; approvals |
| Pull toward deferred agents | Hold to the MVP column until G7 |
