# Project Plan

> Roadmap, MVP scope, milestones, and tracking for Quality Assurance Guardian.

Part of the [QAG documentation](../README.md). See also: [Architecture](ARCHITECTURE.md) · [Contributing](../CONTRIBUTING.md).

---

## 1. Planning Principles

- Prove the central promise first: **plan, observe, verify with evidence, decide the next step**.
- Start development only after the Phase 1 research and validation gate.
- Each phase has explicit **exit criteria**. Do not start the next phase's main work until they are met.
- Build thin vertical slices before wide coverage.
- Never claim uniqueness without a documented comparison.

## 2. Roadmap Overview

```mermaid
flowchart LR
    P1["1. Research & validation"] --> P2["2. Extension & backend"]
    P2 --> P3["3. Decision Engine"]
    P3 --> P4["4. Agents & tools"]
    P4 --> P5["5. Website"]
    P5 --> P6["6. Live visualization"]
    P6 --> P7["7. End-to-end validation"]
```

## 3. Phases

### Phase 1: Research and Technical Validation

| Work item | Output |
|---|---|
| Validate VS Code extension capabilities | Capability notes |
| Validate Antigravity extension and ACP | Integration findings and limits |
| Evaluate existing agentic products and workflows | Comparison matrix |
| Review GitHub projects, licenses, maintenance | Adoption decisions |
| Finalize data model and event contracts | Schemas in `packages/` |
| Design security boundaries and sandbox | Security design |
| Test model-provider access and costs | Provider report |

**Exit criteria:** A documented architecture with proven integration paths and known limitations.

### Phase 2: Core Extension and Backend

- VS Code extension foundation
- Workspace and Git change monitoring
- FastAPI backend
- Authentication and project registration
- Secure synchronization
- Project State Manager

**Exit criteria:** A workspace can connect to QAG and report changes into a persistent project record.

### Phase 3: Central Decision Engine

- Project understanding
- Master planning and task decomposition
- Dependencies and scheduling
- Agent supervision
- Completion evaluation
- Next-task selection

**Exit criteria:** A project can move through a task lifecycle using stored state and verification results.

### Phase 4: Specialist Agents and Tools

- Change intelligence
- Implementation and architecture workflows
- Design Intelligence Team
- Testing and security workflows
- Tool integrations through the registry
- Evidence auditing

**Exit criteria:** Agents and tools execute tasks and return normalized, evidence-backed findings.

### Phase 5: Website

- Project dashboard
- Project-aware chat
- Development timeline
- Quality and verification center
- Project and agent configuration

**Exit criteria:** Website and extension display consistent project state.

### Phase 6: Live Agent Visualization

- React Flow graph
- Backend event types
- Streaming of agent and tool events
- Animations for real assignments, execution, handoffs, failures, retries, verification
- Filters and historical playback

**Exit criteria:** The graph accurately reflects real backend activity.

### Phase 7: End-to-End Validation

- Concurrent agent tasks
- Conflicting file changes
- Failed verification and rework
- Interrupted and resumed sessions
- Extension and website synchronization
- Sandbox isolation and permissions
- Performance and recovery

**Exit criteria:** A complete, repeatable workflow with reliable evidence and developer control.

## 4. MVP Scope

### Include

- [ ] VS Code extension
- [ ] Workspace and Git change monitoring
- [ ] FastAPI backend
- [ ] PostgreSQL project state
- [ ] One central decision engine
- [ ] Master plan and task lifecycle
- [ ] Specialist workflows: change intelligence, implementation coordination, testing, evidence verification
- [ ] One model provider behind an abstraction
- [ ] One or two direct tools (for example Playwright and a test runner)
- [ ] Basic web dashboard
- [ ] Project-aware chat grounded in stored data
- [ ] Live agent graph driven by real events
- [ ] Developer approval for proposed code changes

### Defer

- Large numbers of independent agents
- Every possible MCP server
- Full multi-provider model routing
- Advanced visual regression infrastructure
- Complex multi-user enterprise permissions
- Large-scale distributed execution
- Extensive Antigravity private-session integration

## 5. Milestones

| Milestone | Definition of done |
|---|---|
| M0: Validated | Phase 1 exit criteria met; architecture doc approved |
| M1: Connected | Extension syncs a workspace into a persistent project |
| M2: Planned | Engine produces a plan with dependencies and acceptance criteria |
| M3: Verified | One task goes Planned to Verified with real evidence |
| M4: Visible | Website shows state; graph driven by real events |
| M5: MVP | All MVP items complete; Phase 7 core scenarios pass |

## 6. Success Metrics

Taken from the README success criteria:

- Projects register and synchronize reliably.
- Changes associate with tasks without unsupported assumptions.
- The plan is consistent across extension and website.
- Dependencies prevent premature starts.
- Completion requires acceptance criteria and evidence.
- Failed verification creates a traceable rework path.
- Only tasks with satisfied dependencies are selected.
- Chat answers are grounded in current records and cite evidence.
- The visualization never fabricates activity.
- Untrusted code runs only within sandbox boundaries.
- Developers can inspect and approve consequential changes.

## 7. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Antigravity/ACP lacks needed capabilities | Limits agent integration | Workspace-only integration first; isolate in `acp-adapter` |
| Model cost or rate limits | Slows or blocks agent work | Provider abstraction; budgets; caching |
| False task-to-change association | Incorrect plan state | Require evidence; allow "unassigned" |
| Sandbox escape or weak isolation | Security incident | Strict container limits; Phase 7 isolation tests |
| Prompt injection from repo content | Unsafe agent behaviour | Treat content as data; approvals; schema validation |
| Scope creep into many agents | MVP delay | Enforce the MVP list |
| Event loss or duplication | Inconsistent UI | Idempotent events; sequence numbers; replay |
| Unclear differentiation | Product risk | Documented capability comparison |
| Tool license conflicts | Legal issues | Adoption checklist per dependency |

## 8. Tracking

- One GitHub issue per task, labelled by phase and component (`extension`, `api`, `web`, `core`, `agents`, `integrations`, `infra`, `docs`).
- One milestone per row in the [milestones table](#5-milestones).
- Decisions recorded as short ADRs in `docs/architecture/`.
- Update this plan when scope changes. Do not let it drift from reality.

## 9. Decision Log (template)

| Date | Decision | Reason | Alternatives | Owner |
|---|---|---|---|---|
| YYYY-MM-DD | | | | |
