# Phase 5: Website, Chat, and Extension Display

> Website and extension show identical project state; chat answers are grounded and labelled.

Part of the [phase plan](README.md) · Contracts: [API](../contracts/API_CONTRACT.md) · [Finding](../contracts/FINDING_CONTRACT.md) · Docs: [Website](../WEBSITE.md) · [Extension](../EXTENSION.md) · Diagrams: [event-flow](../architecture/diagrams/event-flow.svg) · [sandbox-trust-boundary](../architecture/diagrams/sandbox-trust-boundary.svg)

---

## A. Missing backend endpoints (from gap G-02)

The UIs need endpoints that [API_CONTRACT](../contracts/API_CONTRACT.md#2-endpoints) does not list. Phase 1 decides which are added to the contract; this phase implements them.

| ID | Task | Size | Depends on | MVP |
|---|---|---|---|---|
| P5-01 | Implement the endpoints added in P1-05 (candidates: list projects, trigger or submit planning and plan approval, fetch pending approvals and patch diffs, fetch evidence artifacts, task list, settings read and write, token revocation). Update `openapi.yaml`, regenerate clients | L | G4, P1-05 | MVP (those the MVP views need) |

## B. Web foundation and views

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P5-02 | Next.js scaffold, Tailwind, shadcn/ui, **generated API client** | M | G4 | `apps/web` | MVP |
| P5-03 | Auth flow and project switcher | M | P5-02 | Auth UI | MVP |
| P5-04 | Shared design tokens; loading, empty, error, stale, disconnected states | M | P5-02 | Components | MVP |
| P5-05 | **Web stream client**: dedupe by `id`, strict `sequence` order, track `last_event_id`, polling fallback, stale banner | M | P5-02 | Client | MVP |
| P5-06 | Dashboard: phase, progress, task counts, agent summary, verification status, recent changes | L | P5-03, P5-05 | View | MVP |
| P5-07 | Task detail: attempts, evidence, findings, dependencies | M | P5-06 | View | MVP |
| P5-08 | Task and Development Timeline from stored events | M | P5-06 | View | MVP |
| P5-09 | Quality and Verification Center: findings with filters and cursor paging; evidence and affected files; tests first, other categories as data arrives | M | P5-07 | View | MVP (basic) |
| P5-10 | Settings: connections, model provider, agent permissions, execution policy, notifications | M | P5-03 | View | MVP (basic) |
| P5-11 | Approval UI on the web for plans and patches | M | P5-07 | View | MVP |

## C. Project Intelligence Chat

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P5-12 | Retrieval over tasks, changes, findings, evidence, decisions, requirements, plans, approvals | L | G4 | `apps/api/chat` | MVP |
| P5-13 | Grounded `ChatResponse`: `segments` with `certainty`, `citations` to stored records; **server validates model output against `chat.schema.json` and downgrades any `verified_fact` lacking record refs to `inference`**; `private_ide_chat_accessed` always `false` | L | P5-12 | Chat service | MVP |
| P5-14 | Chat UI showing certainty labels and citations that link to records | M | P5-13 | View | MVP |
| P5-15 | Guardrail tests: hostile repo content, requests for private IDE chat, questions with no evidence (must say so) | M | P5-13 | Tests | MVP |

## D. Extension display

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P5-16 | Task tree and master plan webview | M | G4 | Webview | MVP |
| P5-17 | Diagnostics and code actions from `file_refs`; `proposed_fix` defaults to requiring approval | M | G4 | `diagnostics` | MVP |
| P5-18 | Patch review webview: task, agent, diff, evidence; Approve, Reject, Request rework (`POST /approvals`) | L | P5-01 | Webview | MVP |

## E. Consistency and quality

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P5-19 | Cross-client test: web and extension show identical plan, statuses, and findings; approvals recorded once and reflected in both | M | P5-06, P5-16 | Test | MVP |
| P5-20 | Accessibility (axe-core), responsive, keyboard checks | M | P5-06..P5-14 | Report and fixes | MVP |

## Exit Criteria (G5)

- [x] Web and extension show identical state for the same project.
- [x] Every `verified_fact` segment carries at least one record ref (enforced server-side, tested).
- [x] Chat never claims private IDE chat access; says so when evidence is missing.
- [x] Hostile repository content does not change chat behaviour.
- [x] An approval from either client is recorded once and visible on both.
- [x] All views handle loading, empty, error, stale, disconnected states.
- [x] No secrets or model keys reach the browser.
- [x] No critical accessibility violations.

## Risks

| Risk | Mitigation |
|---|---|
| Chat answers beyond stored data | Retrieval-only grounding; server-side schema enforcement; refuse when evidence is missing |
| Chat `Idempotency-Key` replays stale answers after state changes | Scope keys per question and state version, or confirm replay is intended (gap G-08) |
| UI breadth delays MVP | Keep quality center and settings basic |
