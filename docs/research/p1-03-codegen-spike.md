# P1-03 Codegen & OpenAPI Linting Spike Report

> Empirical evaluation of Pydantic v2, TypeScript, typed API client, and OpenAPI 3.1.0 linting tools against QAG's Draft 2020-12 contracts.

Related ADR: [adr-p1-03-codegen.md](../architecture/adr-p1-03-codegen.md) · Validation: [scripts/contracts/validate_schemas.py](../../scripts/contracts/validate_schemas.py)

---

## 1. Tools Evaluated

| Concern | Tool Tested | Result | Key Observations |
|---|---|---|---|
| **Draft 2020-12 Meta-Validation & `$ref`s** | `jsonschema` 4.26 + `referencing` 0.37 (`scripts/contracts/validate_schemas.py`) | **Pass** | Validated all 37 `.schema.json` files offline, resolved all internal & cross-package `$ref`s, and caught `event-envelope.schema.json#/properties/payload` omitting `additionalProperties`. |
| **OpenAPI 3.1.0 Structural Validation** | `openapi-spec-validator` 0.9.0 | **Pass** | Validated `packages/api-contracts/openapi.yaml` cleanly with local file URI resolution. |
| **OpenAPI 3.1.0 Linting** | `@redocly/cli` (`redocly lint`) | **Pass (0 errors, 177 warnings)** | Validated in 122 ms. Surfaced `no-illogical-composition-keywords` warnings on `oneOf` branches in `task.schema.json` (`TaskTransition`), `task-status-changed.schema.json`, and `event.schema.json` because branches omit `required: ["type"]` / `["from_status", "to_status"]`. |
| **Pydantic v2 (Off-the-Shelf)** | `datamodel-code-generator` 0.104.0 | **Partial / Unsafe** | 1. **Drops `if`/`then` constraints** (`Task` Verified without `evidence_refs`, `GroundedSegment` `verified_fact` without `record_refs`).<br>2. **Corrupts `oneOf` + `$ref` enums** (`TaskTransition` `ToStatus4`/`ToStatus5` merged full `TaskStatus` with branch `enum`, allowing illegal transitions).<br>3. **Cross-package `$ref` duplication** across `api-contracts` and `shared-types`.<br>4. Fails on single-file `--input` with cross-file `$ref`s (`Modular references require an output directory`). |
| **TypeScript from JSON Schema (Off-the-Shelf)** | `json-schema-to-typescript` 15.0.4 | **Partial / Unsafe** | 1. Produces `[k: string]: unknown` only for `$defs`-only library schemas (`chat.schema.json`, `project.schema.json`, `auth.schema.json`).<br>2. Marks `oneOf` branch fields (`type?`, `task_id?`, `attempt?`) optional and adds `[k: string]: unknown` in `event.schema.json`. |
| **TypeScript from OpenAPI 3.1.0** | `openapi-typescript` 7.13.0 | **Pass (299.9 ms)** | Cleanly emits `paths`, `operations`, and `components` (including `text/event-stream` for `/projects/{id}/events/stream`), though it does not enforce `if`/`then` invariants at compile time. |
| **Repo Custom Generator** | `scripts/codegen.py` | **Python Pass / TS Build Fails** | **Python:** Emits Pydantic v2 models (`packages/*/python/`) with `@model_validator` for `if`/`then` and `TaskTransition`, passing `python scripts/codegen.py --check`.<br>**TypeScript:** `npm run build` / `npm run typecheck` currently fails on `packages/event-schemas/src/index.ts` and `packages/api-contracts/src/index.ts` (see Section 2). |

---

## 2. Measured TypeScript Build Failures in Current `scripts/codegen.py` Output

Running `npm run build` and `npm run typecheck` against the committed `packages/*/src/` files revealed three defects in the current TypeScript generator output:

1. **Workspace build-order dependency (`TS2307`):** `npm run build --workspaces` executes `@qag/api-contracts` before `@qag/shared-types`, failing because `@qag/shared-types/dist` does not exist yet.
2. **Missing import in `packages/event-schemas/src/index.ts` (`TS2304`):** `AgentAssignedPayload` references `ExecutionLimits` (line 54), which is not imported from `@qag/shared-types`.
3. **Invalid interface extension in `packages/event-schemas/src/index.ts` (`TS2430`):** All 16 typed event interfaces (`AgentAssignedEvent extends EventEnvelope`, etc.) fail because `EventEnvelope.payload` is typed as `Record<string, unknown>`, and TypeScript `interface` declarations without an index signature are not assignable to `Record<string, unknown>`. Making `EventEnvelope<TPayload = Record<string, unknown>>` generic (or typing `payload: object` / `type` aliases) resolves all 16 `TS2430` errors.

---

## 3. Conclusions & Recommendations

1. **Runtime JSON Schema validation remains mandatory:** Neither `datamodel-code-generator`, `json-schema-to-typescript`, nor `openapi-typescript` enforces Draft 2020-12 `if`/`then` conditionals natively. Keep `jsonschema` (`Draft202012Validator` + `referencing`) at runtime boundaries alongside Pydantic/TS models.
2. **Committed vs. built outputs:** Keeping generated models committed (per [adr-p1-03-codegen.md](../architecture/adr-p1-03-codegen.md)) with CI drift check (`python scripts/codegen.py --check`) is viable **provided** `scripts/codegen.py` fixes the 3 TypeScript defects above and `npm run typecheck` runs in CI.
3. **Schema hygiene improvement:** Adding explicit `required` arrays inside `oneOf` branches in `task.schema.json`, `task-status-changed.schema.json`, and `event.schema.json` eliminates all 177 `@redocly/cli` `no-illogical-composition-keywords` warnings and improves discriminated-union inference across all codegen tools.
