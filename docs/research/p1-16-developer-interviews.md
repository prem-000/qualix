# P1-16: Developer Interviews — Protocol & Synthesis Template

- **Date:** 2026-11-29
- **Status:** **Pending Human Execution** (requires interviewing 5–10 developers who use multiple AI coding agents)
- **Related:** [PHASE-1-validation.md](../phases/PHASE-1-validation.md)

> [!NOTE]
> Live human interviews cannot be automated by an AI agent. This document provides the structured interview script and synthesis table to be filled in by the product/engineering lead before final G1 commercial sign-off.

## 1. Target Cohort

- 5–10 developers actively using 2+ AI coding agents (e.g., Copilot, Cursor, Claude Code, Antigravity, Codex) on multi-file repositories.

## 2. Interview Questions

1. **Verification pain:** When an AI agent says a task is "done", how do you currently verify it didn't break tests, types, accessibility, or unrelated files?
2. **Multi-agent attribution:** When you switch between agents or manual edits, how do you track which change belongs to which task?
3. **Trust & privacy:** What telemetry/diffs are you comfortable syncing to a verification backend (`metadata_only` vs `diff_summary` vs `approved_content`)? What is a hard no (e.g., private IDE chat)?
4. **Approval gates:** Which actions should always require explicit human approval (`apply_patch`, `run_command`, `install_dependencies`, `network_access`)?
5. **Visualization:** Would a live event-sourced agent/task graph and grounded project chat save time over reading terminal logs?

## 3. Synthesis Table (To Be Completed)

| Participant | Agents Used | Top Verification Pain | Preferred `upload_diff_mode` | Would Use Verification Loop? | Key Quote / Insight |
|---|---|---|---|---|---|
| P1 | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| P2 | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| P3 | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| P4 | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
| P5 | _TBD_ | _TBD_ | _TBD_ | _TBD_ | _TBD_ |
