# ADR P1-21: Local-to-Cloud Sync Model and Data Minimization

- **Status:** Accepted
- **Date:** 2026-11-29
- **Context:** The IDE extension ([apps/extension](../../apps/extension/src)) watches workspace files and Git metadata and syncs batches to `POST /projects/{id}/changes`.
- **Decision:**
  1. **Default `upload_diff_mode`:** `metadata_only` (or `diff_summary` when consented per project) — full file contents (`approved_content`) are never uploaded by default.
  2. **Client-side `CollectionGate`:** Always enforces `.gitignore` + sensitive path exclusions (`.env*`, `*.pem`, `*.key`, `id_rsa`, `.git/**`, `node_modules/**`, `.venv/**`), `explicitScopes` filtering, and regex secret scanning/redaction (`[REDACTED_SECRET]`) prior to HTTP transmission.
  3. **Private IDE chat boundary:** `private_ide_chat_accessed` is locked to `false` by schema (`chat.schema.json`).
  4. **Idempotent delivery:** Every batch uses `batch_id` + `Idempotency-Key` header.
- **Consequences:** Minimizes sensitive data exposure while preserving enough change metadata (`path`, `change_type`, `association_evidence`, redacted `diff_summary`) for Change Intelligence and task attribution.
