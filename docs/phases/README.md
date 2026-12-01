# Phase Plan Overview

> Execution plan for the seven phases in [PLAN.md](../PLAN.md), rebuilt around the formal [contracts](../contracts/README.md) and the six architecture diagrams.

| Phase | File | Goal | Gate |
|---|---|---|---|
| 1 | [PHASE-1-validation.md](PHASE-1-validation.md) | Validate and freeze contracts, close contract gaps, prove risky assumptions, go/no-go | G1 |
| 2 | [PHASE-2-extension-backend.md](PHASE-2-extension-backend.md) | Workspace syncs into a persistent record; event log and SSE resume work | G2 |
| 3 | [PHASE-3-decision-engine.md](PHASE-3-decision-engine.md) | Task lifecycle runs on stored state with server-enforced rules | G3 |
| 4 | [PHASE-4-agents-tools.md](PHASE-4-agents-tools.md) | Sandbox, registry, MVP agents, auditor; walking skeleton | G4 |
| 5 | [PHASE-5-website.md](PHASE-5-website.md) | Website and extension show identical state; grounded chat | G5 |
| 6 | [PHASE-6-visualization.md](PHASE-6-visualization.md) | Event pipeline hardened; graph driven only by real events | G6 |
| 7 | [PHASE-7-validation.md](PHASE-7-validation.md) | Repeatable end-to-end workflow; sandbox and contracts proven | G7 (MVP) |

Also: **[TRACEABILITY.md](TRACEABILITY.md)** maps every contract invariant, diagram, event type, and endpoint to the tasks that build and test it, and lists the **contract gaps** found while planning.

---

## 1. Source Artifacts

| Artifact | Location | Used for |
|---|---|---|
| Product and system docs | `README.md`, `docs/*.md` | Intent, boundaries, scope |
| Contract docs | `docs/contracts/` (Task, Agent, Finding, Event, API) | Behavioural rules and invariants |
| JSON Schemas (Draft 2020-12) | `packages/shared-types`, `packages/event-schemas` | Data shapes; codegen source |
| OpenAPI 3.1.0 | `packages/api-contracts/openapi.yaml` | REST and SSE surface under `/api/v1` |
| Diagrams (SVG) | assumed `docs/architecture/diagrams/` (adjust links if different) | Flows, topology, trust boundaries |

Diagram files: `database-er`, `deployment`, `event-flow`, `extension-backend-sync`, `full-task-flow`, `sandbox-trust-boundary`.

> Planning was based on the contract **documents** and the diagram text. The schema files and `openapi.yaml` themselves were not reviewed, so Phase 1 verifies them rather than assuming they match.

## 2. What Changed From the First Plan

| Change | Reason |
|---|---|
| Phase 1 now validates and freezes existing contracts instead of drafting them | Contracts v1.0.0 already exist |
| Added contract gap resolution to Phase 1 | Planning found real gaps (see [TRACEABILITY](TRACEABILITY.md#4-contract-gaps-to-resolve-in-phase-1)) |
| **SSE stream with `Last-Event-ID` replay moved to Phase 2** | The sync diagram needs it at connect time for the Offline/Stale state; Phase 6 now hardens it |
| Redis and a separate execution worker are decided by ADR in Phase 1 | The deployment diagram shows both; the docs say "Redis when needed" |
| Codegen and contract tests added | Contracts are only useful if code is generated from and tested against them |
| Walking skeleton now maps to the six steps of the full-task-flow diagram | Gives a concrete definition of done for Phase 4 |

## 3. Conventions

**Task IDs:** `P<phase>-<nn>`, used as GitHub issue prefixes.

| Size | Effort for one engineer |
|---|---|
| S | up to about 1 day |
| M | about 2 to 4 days |
| L | about 1 to 2 weeks |

**MVP column:** **MVP** = required for the first release. **Later** = after G7.

**Labels:** `extension`, `api`, `web`, `core`, `agents`, `integrations`, `infra`, `docs`, `contracts`, `phase-N`, `spike`.

## 4. Roadmap

```mermaid
flowchart LR
    P1["Phase 1<br/>Contracts + spikes"] --> G1{"G1<br/>Go / no-go"}
    G1 --> P2["Phase 2<br/>Extension + backend<br/>+ event log + SSE"]
    P2 --> G2{"G2"}
    G2 --> P3["Phase 3<br/>Decision engine"]
    P3 --> G3{"G3"}
    G3 --> P4["Phase 4<br/>Sandbox, agents, auditor"]
    P4 --> G4{"G4<br/>Walking skeleton"}
    G4 --> P5["Phase 5<br/>Website + chat"]
    G4 --> P6["Phase 6<br/>Pipeline hardening + graph"]
    P5 --> G5{"G5"}
    P6 --> G6{"G6"}
    G5 --> P7["Phase 7<br/>End-to-end validation"]
    G6 --> P7
    P7 --> G7{"G7<br/>MVP"}
```

Phases 5 and 6 can overlap once Phase 4 produces real events and evidence.

## 5. Critical Path

```text
Contracts validated and gaps closed (P1)
 -> DB, event log, SSE resume, idempotent sync (P2)
 -> state machine, planner, selector (P3)
 -> sandbox, registry, auditor, real events (P4)
 -> graph from real event logs (P6) -> end-to-end (P7)
```

Design agents, Semgrep, Trivy, Storybook, and Lighthouse are off the critical path (**Later**).

## 6. Walking Skeleton (end of Phase 4)

Implements the six steps of [full-task-flow](../architecture/diagrams/full-task-flow.svg), minimally:

1. Register project and master plan.
2. Assign one eligible task.
3. Change, sync, and developer approval of a patch.
4. Independent verification in the sandbox.
5. Record outcome, evidence, and findings (pass and fail paths).
6. Select the next task and fan out events to the extension.

The mapping of steps to tasks is in [PHASE-4](PHASE-4-agents-tools.md#e-walking-skeleton).

## 7. Gates

| Gate | Reviewer checks |
|---|---|
| G1 | Schemas validate; invariants have negative tests; codegen pipeline works; gaps resolved; spikes written up; ADRs done; **go/no-go recorded** |
| G2 | Demo of the sync diagram incl. offline retry; sequence-gap-free SSE resume |
| G3 | Planned to Verified in an automated test; illegal transitions rejected; 409 on stale version |
| G4 | Real sandbox run yields checksummed evidence; auditor rejects an evidence-free claim; walking skeleton passes |
| G5 | Web and extension show identical state; chat `verified_fact` always has record refs |
| G6 | Replay reproduces graph; all 16 event types emitted, validated, and handled; no animation without an event |
| G7 | All MVP scenarios pass repeatably; sandbox gates 1 to 4 hold; contract conformance passes |

A failed gate blocks the next phase's main work. Log the decision in the [decision log](../PLAN.md#9-decision-log-template).

## 8. Estimates

> Planning assumptions, not commitments. Redo after Phase 1.

For 2 to 3 engineers working mostly in parallel:

| Phase | Duration |
|---|---|
| 1 | 2 to 3 weeks |
| 2 | 4 to 5 weeks |
| 3 | 3 to 4 weeks |
| 4 | 4 to 5 weeks |
| 5 | 3 to 4 weeks |
| 6 | about 2 weeks |
| 7 | 2 to 3 weeks |
| **Total** | **about 20 to 26 weeks** (roughly double for one engineer) |

## 9. Cross-Cutting Rules (every phase)

- Code is **generated from** the schemas (Pydantic v2, TypeScript, API client); no hand-written duplicates.
- Contract changes bump `schema_version` and go through the [contract change rules](../contracts/README.md#3-versioning--compatibility-policy).
- Every emitted event is validated against `event.schema.json` before it is stored.
- Docs updated in the same change; [security checklist](../SECURITY.md#6-security-checklist-for-pull-requests) on every PR.
- Decisions recorded as ADRs in `docs/architecture/`.

## 10. Issue Template

```markdown
### P<N>-<nn>: <title>
**Phase:** N  **Component:** <label>  **Size:** S/M/L  **MVP:** Yes/Later
**Depends on:** P?-??
**Contract refs:** <schema or doc section>
**Acceptance criteria:**
- [ ]
**Tests required:**
**Docs to update:**
```
