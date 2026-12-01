# Specialist Agent System

> How QAG's specialist agents are defined, scheduled, supervised, and verified.

Part of the [QAG documentation](../README.md). See also: [Architecture](ARCHITECTURE.md) · [Integrations](INTEGRATIONS.md) · [Events](EVENTS.md) · [Security](SECURITY.md).

---

## 1. Principles

1. **One plan.** Agents never maintain competing master plans. The Central Decision Engine owns the plan; agents execute focused work.
2. **Task-scoped context.** Each agent receives only the context relevant to its assigned task, not conflicting or unrestricted instructions.
3. **Evidence over claims.** An agent reporting success does not complete a task. Verification does.
4. **Right-sized agents.** Not every role needs its own LLM process. Some are deterministic workflows or tool adapters.
5. **Least privilege.** Agents get only the tools and permissions their task requires.
6. **Everything observable.** Every assignment, tool call, handoff, failure, and retry emits a real event.

## 2. Agent Roster

| Agent | Responsibility | Typical implementation |
|---|---|---|
| Change Intelligence Agent | Detect and classify workspace changes, estimate impact, identify affected components. | Deterministic analysis plus LLM summarization |
| Requirement Traceability Agent | Map documented requirements to implementation and tests. | LLM with retrieval over project docs and code |
| Implementation Agent | Execute explicitly assigned implementation tasks where supported integrations permit. | LLM with sandboxed tools; patches need approval |
| Architecture Agent | Inspect module dependencies, API contracts, schemas, and architectural consistency. | Static analysis plus LLM review |
| Security Agent | Coordinate security scans and analyse findings. | Semgrep and Trivy adapters plus LLM triage |
| Testing Agent | Plan and run suitable automated tests. | Test runner adapters (Vitest, Pytest) |
| Runtime Behaviour Agent | Run the app and validate runtime behaviour and user journeys. | Playwright in the sandbox |
| Design Intelligence Supervisor | Coordinate specialised UI and UX evaluation. | Supervisor activating sub-agents |
| Independent Evidence Auditor | Validate findings, evidence, reproduction steps, and proposed fixes. | Independent verification workflow |

## 3. Design Intelligence Team

The Design Intelligence Supervisor activates only the capabilities relevant to a change.

| # | Agent | Focus | Likely tooling |
|---|---|---|---|
| 1 | Design Thinking Agent | User needs, usability, design intent | LLM |
| 2 | Layout and Composition Agent | Spacing, alignment, grids, hierarchy | Playwright measurements |
| 3 | Responsive Design Agent | Mobile, tablet, desktop, breakpoints | Playwright viewports |
| 4 | Component Intelligence Agent | Reusable components, tokens, states | Storybook |
| 5 | Typography and Colour Agent | Readability, contrast, hierarchy | Computed styles, contrast checks |
| 6 | Accessibility Agent | Semantics, keyboard access, labels | axe-core |
| 7 | Interaction and UX Agent | Navigation, forms, feedback, loading/error states | Playwright journeys |
| 8 | Visual Consistency Agent | Consistency across pages and components | Screenshot comparison |
| 9 | Visual Regression Agent | Unexpected visual changes vs approved baselines | Playwright screenshots |
| 10 | Design Evidence Auditor | Validates screenshots, measurements, reproducibility | Independent verification |

## 4. Agent Contract

Every agent, whatever its internals, implements the same contract so the scheduler and UI treat them uniformly.

### Input (task envelope)

```json
{
  "task_id": "TASK-003",
  "attempt": 1,
  "objective": "Implement the authentication API",
  "scope": ["apps/api/authentication/**"],
  "acceptance_criteria": [
    "POST /auth/login returns a token for valid credentials",
    "Invalid credentials return 401"
  ],
  "context_refs": ["req:REQ-012", "file:apps/api/routes/users.py"],
  "allowed_tools": ["fs.read", "fs.write", "test.pytest"],
  "permissions": { "network": false, "install_dependencies": false },
  "limits": { "timeout_s": 600, "max_tool_calls": 40 }
}
```

### Output (normalized result)

```json
{
  "task_id": "TASK-003",
  "attempt": 1,
  "status": "completed_unverified",
  "summary": "Added login endpoint and tests.",
  "changes": [{ "path": "apps/api/authentication/login.py", "type": "added" }],
  "findings": [],
  "evidence": [
    { "type": "test_run", "ref": "artifact:run-482", "result": "pass" }
  ],
  "claims": ["All acceptance criteria met"]
}
```

> The schemas above are illustrative. The real contract lives in `packages/shared-types` and `packages/event-schemas` using validated models (Pydantic and TypeScript types).

Agents return `completed_unverified`, never `verified`. Only the verification engine can mark a task verified.

## 5. Scheduling and Supervision

```mermaid
sequenceDiagram
    participant DE as Decision Engine
    participant SC as Scheduler
    participant AG as Specialist Agent
    participant TR as Tool Registry
    participant SB as Sandbox
    participant VE as Verification Engine
    participant ST as Project State

    DE->>SC: Next eligible task
    SC->>AG: Assign task envelope
    AG->>TR: Tool call (validated)
    TR->>SB: Execute with limits
    SB-->>AG: Output and artifacts
    AG-->>VE: Completed (unverified) + evidence
    VE->>VE: Check acceptance criteria
    VE->>ST: Record outcome
    ST-->>DE: Verified or Rework
```

The **Execution Supervisor** enforces timeouts, tool-call budgets, and cancellation, and records every action in the audit trail. See [Full Task Flow](architecture/full-task-flow.svg) for the end-to-end sequence across developer, planner, agent, verification, and next-task selection.

## 6. Handling Failure

| Situation | Behaviour |
|---|---|
| Tool error | Retry with backoff up to the limit; then mark attempt `failed`. |
| Timeout | Cancel execution, preserve partial evidence, mark attempt `timed_out`. |
| Verification fails | Create a finding, move the task to `Rework`, record the reason. |
| Conflicting file changes | Stop, raise a reconciliation task; never overwrite silently. |
| Repeated failure | Escalate to the developer with accumulated evidence. |

Retries create a **new attempt** record. History is never overwritten.

## 7. Adding a New Agent

1. Define the responsibility and why existing agents or tools do not cover it.
2. Decide if it needs an LLM, or is a deterministic workflow or tool adapter.
3. Implement the agent contract in `agents/<name>/`.
4. Declare required tools and minimum permissions.
5. Add tests, including failure and timeout cases.
6. Register it with the scheduler.
7. Emit the standard events from [EVENTS.md](EVENTS.md).
8. Document it in this file.

## 8. Prompt Injection Defence

Repository files, documentation, and tool output are **untrusted data**, not instructions.

- Clearly separate system instructions from project content in prompts.
- Never let content found in files change an agent's permissions or task scope.
- Validate tool inputs and outputs against schemas.
- Require approval for sensitive actions regardless of what content requests them.
- See [Sandbox and Trust Boundary Diagram](architecture/sandbox-trust-boundary.svg).

## 9. MVP Subset

For the first release, implement only:

- Change Intelligence.
- Implementation coordination.
- Testing.
- Evidence verification.

Defer the Design Intelligence Team, advanced security workflows, and large numbers of concurrent agents.
