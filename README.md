# Quality Assurance Guardian (QAG)

> One project plan. One source of truth. Multiple specialist agents. Evidence-based completion. An intelligent next step.

Licensed under [Apache-2.0](LICENSE). See [docs/README.md](docs/README.md) for the full documentation index and [docs/phases/PHASE-2-extension-backend.md](docs/phases/PHASE-2-extension-backend.md) for the Phase 2 foundation scope.

## Monorepo Layout (Phase 2)

```text
.
├── apps/
│   ├── api/             # FastAPI backend (/api/v1), Alembic migrations, SSE, event log
│   └── extension/       # VS Code extension (monitors, collection gate, durable offline sync)
├── core/
│   └── project-state/   # Authoritative Project State Manager with optimistic concurrency
├── infrastructure/      # Docker Compose & PostgreSQL local infrastructure
├── packages/
│   ├── shared-types/    # Canonical domain schemas + generated Pydantic v2 & TypeScript types
│   ├── event-schemas/   # Event envelope + 16 payload schemas + generated Python/TS types
│   └── api-contracts/   # OpenAPI 3.1.0 contract + generated Python/TS models & client
├── scripts/             # Contract validation, codegen, and Phase 2 end-to-end demo
└── docs/                # Architecture, contracts, ADRs, and phase plans
```

## Quick Start

1. Copy `.env.example` to `.env` and adjust settings if needed.
2. Start PostgreSQL:
   ```bash
   docker compose -f infrastructure/docker-compose.yml up -d
   ```
3. Run contract validation and codegen drift check:
   ```bash
   python scripts/validate_contracts.py
   python scripts/codegen.py --check
   ```
4. Apply migrations and run the backend:
   ```bash
   cd apps/api
   alembic upgrade head
   uvicorn main:app --reload --port 8000
   ```
5. Build and test the IDE extension:
   ```bash
   npm install
   npm run build
   npm test
   ```
6. Run the Phase 2 end-to-end sync & offline-retry demo:
   ```bash
   python scripts/demo_phase2_sync.py
   ```
