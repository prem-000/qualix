# ADR P1-03: Contract Code Generation and Drift Detection

- **Status:** Accepted
- **Date:** 2026-11-28
- **Context:** QAG defines canonical contracts in JSON Schema Draft 2020-12 (`packages/shared-types`, `packages/event-schemas`, `packages/api-contracts`) and OpenAPI 3.1.0 (`packages/api-contracts/openapi.yaml`). Both the Python FastAPI backend (`apps/api`, `core/`) and TypeScript IDE extension (`apps/extension`) must validate against these contracts without hand-written duplicates.
- **Decision:**
  1. Use a deterministic contract-driven generator (`scripts/codegen.py`) that resolves all JSON Schema Draft 2020-12 `$ref`s and OpenAPI 3.1.0 definitions to emit:
     - Pydantic v2 models (`packages/*/python/`) with strict `extra="forbid"`, constraints, literals, discriminated unions, and `if/then` + transition validators.
     - TypeScript types (`packages/*/src/index.ts`) and a typed REST + SSE client (`packages/api-contracts/src/client.ts`) matching `openapi.yaml` `operationId`s.
  2. Commit generated packages into the repository so IDE typechecking, packaging, and local development work out-of-the-box without external codegen binaries.
  3. Enforce zero drift in CI via `python scripts/validate_contracts.py` (Draft 2020-12 meta-validation + fixture checks + YAML/JSON OpenAPI parity), `python scripts/codegen.py --check`, and FastAPI served-OpenAPI drift tests (`P2-07`).
- **Consequences:** Contract edits require re-running `python scripts/codegen.py`; any ungenerated manual edits to generated artifacts fail CI immediately.
