# Website

> The web application: central project visibility, project-aware chat, reporting, and live agent visualization.

Part of the [QAG documentation](../README.md). See also: [Backend](BACKEND.md) · [Events](EVENTS.md) · [Extension](EXTENSION.md).

---

## 1. Stack

| Concern | Technology |
|---|---|
| Framework | Next.js, React, TypeScript |
| Styling | Tailwind CSS |
| Components | shadcn/ui |
| Animation | Motion for React |
| Graph | React Flow (`@xyflow/react`) |
| Tests | Vitest, Playwright |
| Component dev | Storybook |

## 2. Structure

```text
apps/web/
├── dashboard/
├── projects/
├── intelligence-chat/
├── agent-visualization/
├── task-timeline/
├── quality-center/
└── settings/
```

## 3. Views

### 3.1 Project Dashboard
- Connected projects
- Current phase and progress
- Completed, running, blocked, pending tasks
- Agent activity summary
- Build and verification status
- Recent changes and decisions

### 3.2 Project Intelligence Chat
Example questions:

- What has been completed?
- Why is the authentication task pending?
- Which files were modified?
- What issues did the testing agent find?
- What is the next eligible task?
- Which requirements lack test coverage?

Requirements:

- Answers grounded in current project state, task history, agent outputs, and evidence.
- Show references to the underlying records.
- Visibly distinguish **verified facts**, **agent-reported but unverified**, **inferences**, and **recommendations**.
- Never claim access to private IDE chat content without a supported integration.

### 3.3 Task and Development Timeline
Assignments, status transitions, attempts, tool executions, verification results, failures, retries, and plan changes.

### 3.4 Quality and Verification Center
Testing, security, accessibility, runtime, architecture, and visual findings with evidence and affected files.

### 3.5 Live Agent Activity Graph
See [EVENTS.md](EVENTS.md) and [Event Flow Diagram](architecture/event-flow.svg).

### 3.6 Settings
Project connections, model-provider configuration, agent permissions, execution policies, notifications.

## 4. State and Data Rules

- The website reads project state from the backend. It never holds a competing plan.
- Live updates come from the event stream; fall back to polling if the stream fails.
- Show clear **loading, empty, error, stale, and disconnected** states.
- No secrets or model API keys in the browser. See [Deployment Diagram](architecture/deployment.svg).

## 5. UX and Quality Standards

- Responsive across mobile, tablet, desktop.
- Keyboard-accessible; semantic HTML; WCAG-oriented contrast; checked with axe-core.
- Respect `prefers-reduced-motion`.
- Design tokens shared via `packages/design-tokens`.
- Components documented and tested in Storybook.

## 6. Local Development

> Placeholders until the scaffold exists.

```bash
cd apps/web
npm install
npm run dev
npm run test
```

## 7. Acceptance Criteria (MVP)

- Dashboard shows accurate task and phase state matching the extension.
- Chat answers cite stored records and label certainty.
- Graph reflects only real events.
- All views handle loading, error, and stale states.
