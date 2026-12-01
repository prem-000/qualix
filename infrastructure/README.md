# Local Infrastructure

Phase 2 runs PostgreSQL 16 as the authoritative persistent store for project state, idempotency records, and the append-only event log (see [ADR P1-19](../docs/architecture/adr-p1-19-topology.md)).

## Usage

```bash
docker compose -f infrastructure/docker-compose.yml up -d
```

Default connection string (matching `.env.example`):

- Sync driver (Alembic): `postgresql+psycopg2://qag:qag@localhost:5432/qag`
- Async driver (FastAPI): `postgresql+asyncpg://qag:qag@localhost:5432/qag`
