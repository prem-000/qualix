# `@qag/event-schemas`

Canonical JSON Schema (Draft 2020-12) definitions for the QAG immutable project event envelope and all 16 live backend event types.

## Principle

The Live Agent Activity Graph and development timeline render **real backend events only** (`docs/EVENTS.md`). Every event is appended with an idempotent `id`, a monotonically increasing per-project `sequence`, and a typed `payload` governed by `schema_version`.

## Schemas

| File | Description |
|---|---|
| [`schemas/event-envelope.schema.json`](schemas/event-envelope.schema.json) | Shared top-level event envelope (`id`, `project_id`, `sequence`, `type`, `occurred_at`, `task_id`, `attempt`, `actor`, `payload`, `schema_version`) |
| [`schemas/event.schema.json`](schemas/event.schema.json) | Strict discriminated union pairing each of the 16 event `type` values with its payload schema |
| [`schemas/payloads/`](schemas/payloads) | Per-event payload schemas (`agent.*`, `tool.*`, `verification.*`, `attempt.retry`, `task.*`, `change.detected`, `approval.*`, `plan.revised`) |
