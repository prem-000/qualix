# P1-08: Antigravity / ACP Integration Spike & Decision

- **Date:** 2026-11-29
- **Status:** Completed — Decision Recorded (**Workspace-Only Integration in MVP**)
- **Related:** [PHASE-1-validation.md](../phases/PHASE-1-validation.md), [AGENTS.md](../AGENTS.md)

## 1. Objective

Evaluate integrating Antigravity / Agent Client Protocol (ACP) for session creation, resume, permission handoff, and event streaming, and decide whether `acp-adapter` is required for MVP.

## 2. Findings

- **Environment check:** `agy` CLI is not installed on the local development host (`Get-Command agy` returned no binary).
- **Capabilities vs. QAG contract:**
  - QAG's core verification loop already operates deterministically via workspace file watching (VS Code extension), Git diff sync (`POST /projects/{id}/changes`), `AgentInput` / `AgentOutput` envelopes, and the Gate 4 sandbox runner.
  - Adding a mandatory live ACP session bridge in MVP introduces coupling to an external client protocol lifecycle (session resume, permission prompts, out-of-band event streams) without being required for the 6 walking-skeleton steps.
- **Private IDE chat boundary:** Per `API_CONTRACT.md` (`private_ide_chat_accessed: false`), QAG must not read private IDE chat transcripts by default. Workspace-only integration cleanly preserves this boundary.

## 3. MVP Decision

Per the Phase 1 risk fallback:
- **MVP path:** **Workspace-only integration** (IDE extension syncs scoped workspace/Git changes to the backend; QAG specialist agents run inside QAG's own `ExecutionSupervisor` + sandbox).
- **Deferred:** Keep `integrations/acp-adapter/` **out of MVP**. Revisit in a post-MVP phase if explicit ACP session orchestration is requested.
