# QAG Documentation Index

| Document | What it covers |
|---|---|
| [../README.md](../README.md) | Product vision, problem, goals, overview |
| [ARCHITECTURE.md](ARCHITECTURE.md) | System design, boundaries, Central Decision Engine |
| [BACKEND.md](BACKEND.md) | FastAPI services, API, data model, state machine |
| [EXTENSION.md](EXTENSION.md) | VS Code extension, sync, approvals, Antigravity boundary |
| [WEBSITE.md](WEBSITE.md) | Dashboard, chat, timeline, quality center |
| [AGENTS.md](AGENTS.md) | Specialist agents, contracts, supervision |
| [INTEGRATIONS.md](INTEGRATIONS.md) | Tool registry, tools, repositories, models, MCP |
| [EVENTS.md](EVENTS.md) | Event contract and live agent visualization |
| [SECURITY.md](SECURITY.md) | Threat model, sandbox, reliability controls |
| [PLAN.md](PLAN.md) | Roadmap, MVP, milestones, risks |
| [Contracts/](Contracts/README.md) | Formal task, event, agent, finding, and API contracts |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | How to contribute |

Suggested subfolders for future detail: `architecture/` (architecture diagrams and future ADRs), `integrations/`, `security/`, `research/`.

## Architecture Diagrams (`docs/architecture/`)

| Diagram | Description | Primary Docs |
|---|---|---|
| [extension-backend-sync.svg](architecture/extension-backend-sync.svg) | Sequence: connect, change batch, event, acknowledge, offline & retry | [EXTENSION.md](EXTENSION.md) · [BACKEND.md](BACKEND.md) |
| [full-task-flow.svg](architecture/full-task-flow.svg) | Sequence: developer, plan, assign, change, verify, record, next task | [ARCHITECTURE.md](ARCHITECTURE.md) · [AGENTS.md](AGENTS.md) |
| [database-er.svg](architecture/database-er.svg) | ER diagram: Project, Task, Attempt, Evidence, Finding, Event & relations | [BACKEND.md](BACKEND.md) · [Contracts/TASK_CONTRACT.md](Contracts/TASK_CONTRACT.md) |
| [deployment.svg](architecture/deployment.svg) | Deployment: web app, API, Postgres, Redis, artifact store & sandbox | [ARCHITECTURE.md](ARCHITECTURE.md) · [BACKEND.md](BACKEND.md) |
| [event-flow.svg](architecture/event-flow.svg) | Event flow: backend events to stream to extension and live graph | [EVENTS.md](EVENTS.md) · [WEBSITE.md](WEBSITE.md) |
| [sandbox-trust-boundary.svg](architecture/sandbox-trust-boundary.svg) | Security: trusted vs untrusted zones and permission gates | [SECURITY.md](SECURITY.md) · [INTEGRATIONS.md](INTEGRATIONS.md) |
