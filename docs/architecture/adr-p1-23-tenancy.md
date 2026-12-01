# ADR P1-23: Tenancy and Isolation Model

- **Status:** Accepted
- **Date:** 2026-11-29
- **Context:** QAG stores project plans, tasks, workspace changes, findings, events, and artifacts.
- **Decision:**
  1. **MVP model:** **Single-tenant deployment with strict per-project isolation** — every domain table, API route (`/projects/{id}/...`), event stream, and artifact directory is scoped by `project_id` and enforced by backend authorization checks (`403 Forbidden` on cross-project access).
  2. **Future multi-tenancy:** Defer organization/workspace tenant IDs and PostgreSQL Row-Level Security (RLS) policies to post-MVP SaaS hardening.
- **Consequences:** Keeps MVP auth, migrations, and local self-hosting simple while maintaining clean `project_id` boundaries across all schemas and endpoints.
