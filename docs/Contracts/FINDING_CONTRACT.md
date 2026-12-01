# Finding and Normalized Tool Output Contract

> Contract unifying raw tool/scanner findings (`NormalizedFindings`) and persisted, evidence-backed project findings.

Derived from [INTEGRATIONS.md](../INTEGRATIONS.md), [BACKEND.md](../BACKEND.md), [EXTENSION.md](../EXTENSION.md), [WEBSITE.md](../WEBSITE.md), and [AGENTS.md](../AGENTS.md). See also: [Database ER Diagram](../architecture/database-er.svg).

## Schema Files

- [`packages/shared-types/schemas/normalized-finding.schema.json`](../../packages/shared-types/schemas/normalized-finding.schema.json) — Tool Registry & Agent output shape (`NormalizedFindings`)
- [`packages/shared-types/schemas/finding.schema.json`](../../packages/shared-types/schemas/finding.schema.json) — Authoritative persisted `Finding`

---

## 1. Two-Stage Lifecycle

1. **Tool / Agent Normalization (`normalized-finding.schema.json`)**:
   Every Unified Tool Registry adapter (`pytest`, `vitest`, `playwright`, `semgrep`, `trivy`, `axe-core`, `storybook`, `lighthouse`) and specialist agent maps raw tool output into a uniform `NormalizedToolFinding` shape:
   - Required: `tool`, `severity`, `category`, `message`, `evidence_ref`, `reproducible`
   - Optional location & remediation: `rule_id`, `file`, `line`, `end_line`, `column`, `end_column`, `file_refs`, `reproduction_steps`, `proposed_fix`
   - Tool output is treated as **untrusted data** and schema-validated before leaving the registry ([SECURITY.md](../SECURITY.md#validation-and-audit)).

2. **Authoritative Persistence (`finding.schema.json`)**:
   The backend persists validated findings with stable IDs and epistemic certainty tracking:
   - Required: `id`, `project_id`, `category`, `severity`, `status`, `message`, `evidence_id`, `file_refs`, `certainty`
   - Optional linkage & auditing: `task_id`, `attempt`, `tool`, `agent`, `rule_id`, `evidence_ref`, `reproducible`, `reproduction_steps`, `proposed_fix`, `verified_by_auditor`, `created_at`, `updated_at`

## 2. Taxonomies

| Field | Allowed Values |
|---|---|
| `severity` | `critical`, `high`, `medium`, `low`, `info` |
| `category` | `testing`, `security`, `accessibility`, `runtime`, `architecture`, `visual`, `design`, `performance`, `verification`, `conflict`, `compliance` |
| `status` | `open`, `confirmed`, `rework_requested`, `resolved`, `dismissed`, `false_positive` |
| `certainty` | `verified_fact` (confirmed by Verification Engine / Independent Evidence Auditor) or `agent_reported_unverified` |

## 3. IDE Diagnostics & Quality Center Mapping

- `file_refs` holds workspace-relative `FileRef` objects (`path`, `line`, `end_line`, `column`, `end_column`, optional redacted `snippet`) so the IDE extension maps findings directly to the Problems panel and inline diagnostics ([EXTENSION.md](../EXTENSION.md#4-module-layout)).
- When `proposed_fix` is present, `requires_approval` defaults to `true`; patches are never applied automatically without developer approval.
- Failed verification creates a persisted `Finding`, emits `verification.failed` referencing `finding_ids`, and transitions the task from `Verification` to `Rework`.
