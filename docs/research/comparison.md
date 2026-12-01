# P1-14: Competitive & Ecosystem Comparison Matrix

- **Date:** 2026-11-29
- **Status:** Completed
- **Purpose:** Classify adjacent tool categories honestly without making unverified uniqueness claims.

## Category Comparison

| Category | Primary Focus | Verification & Evidence Model | State & Auditability | IDE / Workspace Boundary |
|---|---|---|---|---|
| **IDE Coding Assistants** (e.g., Copilot, Cursor, Windsurf) | Inline code generation, chat, multi-file edits | Developer manually reviews/runs tests | Ephemeral session chat; limited cross-task state machine | Full local workspace & IDE context |
| **CI/CD Quality Gates** (e.g., GitHub Actions, SonarQube, Semgrep CI) | Post-push deterministic checks & static analysis | Exit codes, SARIF reports, coverage gates | Commit/PR-scoped logs; no interactive task planner | Runs on pushed commits only |
| **Autonomous Coding Agents** (e.g., Devin, SWE-agent, OpenHands) | End-to-end issue resolution | Self-reported test runs inside container | Agent-internal trajectory logs | Isolated container or repo clone |
| **QAG (Quality Assurance Guardian)** | Verification-gated orchestration across planning, execution, & evidence audit | Two-stage evidence audit: agents emit `completed_unverified`; only `VerificationEngine` + `EvidenceAuditor` set `Verified` with SHA-256 `evidence_refs` | PostgreSQL event log (`sequence`), optimistic concurrency on `Task`, `Approval`, `AuditLog` | Consent-gated VS Code extension (`CollectionGate`, `private_ide_chat_accessed: false`) |

## Key Takeaways for QAG

1. QAG's value proposition is **not** replacing IDE coding assistants or CI runners; it **coordinates** deterministic verification tools (Pytest, Vitest, Playwright, Semgrep, Trivy, axe-core) and specialist agents behind an auditable, evidence-backed state machine.
2. Deterministic checks must run first (cheaper, faster, non-hallucinating) before invoking LLM reasoning.
