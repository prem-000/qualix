# Architecture

> System design, component boundaries, and the Central Decision Engine.

Part of the [QAG documentation](../README.md). See also: [Backend](BACKEND.md) · [Agents](AGENTS.md) · [Events](EVENTS.md) · [Security](SECURITY.md).

---

## 1. Core Principle

> One project plan. One source of truth. Multiple specialist agents. Evidence-based completion. An intelligent next step.

The website and extension **must not** maintain separate plans or independently decide completion.

## 2. System Diagram

```mermaid
flowchart LR
    DEV["Developer"] --> IDE["IDE Extension"]
    DEV --> WEB["Web Application"]
    IDE <--> API["Shared Backend API"]
    WEB <--> API
    API --> AUTH["Authentication and Project Access"]
    AUTH --> ORCH["Central Decision Engine"]
    ORCH <--> STATE["Project State Manager"]
    ORCH --> PLAN["Master Planner"]
    ORCH --> SCHED["Task and Agent Scheduler"]
    ORCH --> ROUTER["Model Router"]
    ROUTER --> MODELS["Gemini / Claude / OpenAI / Local"]
    SCHED --> AGENTS["Specialist Agents"]
    AGENTS <--> TOOLS["Unified Tool Registry"]
    AGENTS --> SANDBOX["Isolated Sandbox"]
    SANDBOX --> AUDIT["Evidence and Verification Engine"]
    AUDIT --> STATE
    STATE --> EVENTS["Project Event Stream"]
    EVENTS --> IDE
    EVENTS --> WEB
```

## 3. Component Boundaries

| Component | Owns | Does not |
|---|---|---|
| IDE extension | Local workspace integration, IDE UI | Plan, or decide completion |
| Web application | Visibility, chat, reports, visualization | Plan, or decide completion |
| Backend API | Auth, sync, event delivery | Hold business decisions |
| Central Decision Engine | Planning, scheduling, completion decisions | Execute untrusted code |
| Project State Manager | Authoritative state and history | Make decisions |
| Specialist agents | Focused analysis or execution | Keep competing plans |
| Tool Registry | Uniform tool access, validation, audit | Trust tool output blindly |
| Sandbox | Running untrusted code with limits | Access beyond approved mounts |
| Verification engine | Checking criteria and evidence | Rely on agent claims |

## 4. Central Decision Engine

| Component | Responsibility |
|---|---|
| Project Understanding Engine | Understand requirements, docs, workspace structure, implementation |
| Master Planner | Roadmap, phases, tasks, acceptance criteria |
| Task Decomposition Engine | Break large tasks into manageable ones with dependencies |
| Agent Scheduler | Assign suitable agents and tools |
| Execution Supervisor | Track execution, tool calls, outputs, file changes |
| Completion Evaluator | Check acceptance criteria and evidence |
| Next-Step Decision Engine | Pick the next eligible task |

### Decision rules

1. A task must have an owner, scope, and acceptance criteria.
2. Agents receive task-specific context only.
3. The engine inspects workspace changes and execution evidence.
4. Agent-reported success alone does not complete a task.
5. Failed verification creates a finding and a rework decision.
6. The next task is chosen only after dependency and readiness checks.
7. Conflicting changes require reconciliation, not silent overwrites.
8. Human approval is required for consequential or destructive actions per project policy.

### Next-task selection (outline)

1. Filter to tasks whose dependencies are all `Verified`.
2. Exclude blocked tasks and tasks in progress.
3. Rank by priority, unblock value, and rework urgency.
4. Check resource, agent, and file-conflict constraints.
5. Select, record the decision and rationale, and emit an event.

## 5. Project State

The Project State Manager stores requirements, roadmap, tasks, dependencies, assignments, attempts, file-to-task links, decisions, plan revisions, evidence, and approval/rework history. See [BACKEND.md](BACKEND.md#5-data-model-overview) for the data model and [task state machine](BACKEND.md#6-task-state-machine).

## 6. End-to-End Workflow

1. Developer registers a project and provides requirements.
2. QAG analyses the workspace and builds a master plan.
3. The scheduler assigns a task to an agent.
4. The extension observes workspace changes.
5. QAG associates changes with the task where evidence supports it.
6. Execution and verification services run checks.
7. The evidence auditor validates the result.
8. The Project State Manager records the outcome.
9. The engine selects the next eligible task.
10. The website and extension receive updated state and events.

### Full Task Flow Sequence

![Full Task Flow Sequence Diagram](architecture/full-task-flow.svg)

Source diagram: [full-task-flow.svg](architecture/full-task-flow.svg). See also: [Extension-to-Backend Sync](architecture/extension-backend-sync.svg) · [Database ER](architecture/database-er.svg) · [Event Flow](architecture/event-flow.svg) · [Sandbox & Trust Boundary](architecture/sandbox-trust-boundary.svg).

## 7. Technology Stack

| Layer | Technology |
|---|---|
| Website | Next.js, React, TypeScript, Tailwind CSS, shadcn/ui, Motion, React Flow |
| IDE extension | TypeScript, VS Code Extension API |
| Backend | Python, FastAPI, Pydantic |
| Orchestration | LangGraph (candidate) |
| Data | PostgreSQL, SQLAlchemy, Alembic (Phase 2); Redis added when horizontal scaling requires it |
| Live updates | Server-Sent Events (SSE) |
| Isolation | Docker |
| Testing and analysis | Playwright, Vitest, Pytest, Semgrep, Trivy, axe-core, Storybook, Lighthouse |

### Deployment Topology

![Deployment Diagram](architecture/deployment.svg)

Source diagram: [deployment.svg](architecture/deployment.svg).

## 8. Monorepo Layout

```text
quality-assurance-guardian/
├── apps/            # web, extension, api
├── core/            # orchestrator, decision-engine, project-state, scheduler, router, ...
├── agents/          # implementation, design-intelligence, architecture, security, testing, runtime
├── integrations/    # direct-tools, mcp, playwright, semgrep, trivy, axe, storybook
├── infrastructure/  # docker, database, redis, deployment
├── packages/        # shared-types, event-schemas, api-contracts, design-tokens
└── docs/            # architecture, integrations, security, research
```

This is the target structure. Create directories as needed, not all at once.

## 9. Design Decisions to Record as ADRs

- LangGraph vs a custom orchestrator
- WebSocket vs SSE for events
- When to introduce Redis
- Sandbox technology and network policy
- Local-to-cloud sync model and data minimization
- Single-tenant vs multi-tenant data isolation
