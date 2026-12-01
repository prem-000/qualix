# QUALIX Deployment Guide

**Date:** 2026-12-01  
**Target Topology:**
- **Web Dashboard (`apps/web`, Next.js 15):** Vercel (free Hobby tier for testing / Pro for team) or any Node 20+ host.
- **Backend API (`apps/api`, FastAPI + SSE + Background Execution):** Persistent container host (Fly.io, Railway, Render Web Service, or Docker VPS) — **NOT** Vercel serverless functions, because QUALIX requires long-lived SSE streams (`/api/v1/projects/{id}/events/stream`) and optional Docker/subprocess sandbox execution.
- **Database:** PostgreSQL 16 (Supabase / Neon free tier or managed Postgres).
- **Optional Job Queue:** Redis (`REDIS_URL`) when running distributed `ExecutionWorker`.

> [!IMPORTANT]
> Never commit `.env` files, never expose `JWT_SECRET` or `MODEL_API_KEY` in `NEXT_PUBLIC_*` variables, and never use the development JWT secret in production.

## 1. Required Environment Variables

### Backend (`apps/api`)
| Variable | Required | Example / Notes |
| --- | --- | --- |
| `QAG_ENV` | Yes | `production` (enforces non-default `JWT_SECRET >= 32` chars) |
| `DATABASE_URL` | Yes | `postgresql+psycopg://user:pass@host:5432/qag` |
| `JWT_SECRET` | Yes | Random 32+ byte secret (`openssl rand -hex 32`) |
| `JWT_ALGORITHM` | No | `HS256` |
| `JWT_ACCESS_TTL_SECONDS` | No | `900` |
| `JWT_REFRESH_TTL_SECONDS` | No | `604800` |
| `CORS_ORIGINS` | Yes | `https://your-dashboard.vercel.app` (comma-separated, no wildcard with credentials) |
| `MODEL_PROVIDER` | No | `gemini` |
| `MODEL_NAME` | No | `gemini-2.5-flash` |
| `MODEL_API_KEY` | Optional | Server-side provider key (never sent to browser/extension) |
| `SANDBOX_IMAGE` | Optional | `qag-sandbox:latest` (requires Docker Engine access on worker host) |
| `REDIS_URL` | Optional | `redis://...` for distributed execution worker |

### Web Dashboard (`apps/web`)
| Variable | Required | Example / Notes |
| --- | --- | --- |
| `NEXT_PUBLIC_QAG_API_BASE_URL` | Yes | `https://api.your-domain.com/api/v1` |

## 2. Database Migration Commands

Run Alembic migrations from the repository root before starting the backend:

```bash
export DATABASE_URL="postgresql+psycopg://user:pass@host:5432/qag"
alembic upgrade head
```

Verify current head (`0003_phase_reassessments`):
```bash
alembic current
```

## 2.5 Staging Docker Compose Quickstart

For single-host staging validation (FastAPI + PostgreSQL 16 + Redis 7):
1. Copy `.env.staging.example` to `.env.staging` and set strong `POSTGRES_PASSWORD`, `JWT_SECRET`, and `CORS_ORIGINS`.
2. Copy `apps/web/.env.staging.example` to `apps/web/.env.local` (or configure `NEXT_PUBLIC_QAG_API_BASE_URL` in Vercel Staging).
3. Start staging services using [infrastructure/docker-compose.staging.yml](../../infrastructure/docker-compose.staging.yml) and [infrastructure/Dockerfile.api](../../infrastructure/Dockerfile.api):
   ```bash
   docker compose -f infrastructure/docker-compose.staging.yml up -d --build
   ```

## 3. Build & Start Commands

### Backend (`apps/api`)
```bash
pip install -e .
uvicorn apps.api.main:app --host 0.0.0.0 --port 8000 --workers 1
```
*(Use `--workers 1` when relying on in-process SSE broadcaster without Redis pub/sub.)*

### Web Dashboard (`apps/web`)
```bash
npm ci
npm run build -w packages/shared-types
npm run build -w packages/event-schemas
npm run build -w packages/api-contracts
npm run build -w apps/web
npm run start -w apps/web
```

## 4. Health Checks & Smoke Verification

1. **Liveness check:**
   ```bash
   curl -fsS https://api.your-domain.com/healthz
   # Expected: {"status":"ok"}
   ```
2. **Auth & SSE check:**
   - Authenticate via `POST /api/v1/auth/login` with a seeded user.
   - Verify `GET /api/v1/projects/{id}/events/stream` streams SSE events over HTTPS without proxy buffering (`X-Accel-Buffering: no` / HTTP/2).

## 5. Paid Infrastructure Note

- **Free-tier suitable for Beta/Staging:** Vercel Hobby (`apps/web`) + Neon/Supabase free Postgres + single persistent container (e.g., Render/Fly free/low-cost tier).
- **Paid requirement for Full Autonomous Docker Sandbox:** Running untrusted code inside isolated Docker containers (`infrastructure/sandbox/Dockerfile` + seccomp) requires a VM/VPS or container host with Docker socket/DinD access (not available on free serverless/PaaS tiers).

## 6. Rollback Procedure

1. **Application rollback:** Re-deploy previous container image / Vercel deployment alias.
2. **Database migration rollback (only if schema change caused regression):**
   ```bash
   alembic downgrade -1
   ```
   *(Take a database snapshot before running `alembic upgrade head` in production.)*
