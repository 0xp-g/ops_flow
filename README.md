# OpsFlow

A multi-tenant incident and release management platform. Each organization manages its users, roles, teams and services, declares and works incidents through a timeline, writes postmortems, and records releases with rollbacks. Changes appear live for everyone in the same organization.

**Stack:** FastAPI · React · TypeScript · PostgreSQL · SQLAlchemy · Alembic · JWT · Redis · Docker

## Run

```bash
docker compose up --build
```

Open http://localhost:8000 and choose **Create an organization**. You become its admin. Invite managers and members from **People**. API docs: http://localhost:8000/docs.

Local development: run `uvicorn app.main:app --reload` from `backend/` and `npm run dev` from `frontend/` (Vite proxies `/api` and `/ws`).

## Key ideas

- **Tenant isolation:** every row carries `org_id`; every query filters by the caller's org; another org's ids return 404.
- **RBAC:** role levels (member 10 < manager 50 < admin 100) checked by `require_level()`, with the user's role **reloaded from the DB** on every request.
- **Transactions:** an incident and its timeline event (or a rollback and its audit events) commit together or not at all.
- **Realtime:** events go to Redis `org:<id>:events` after commit and a WebSocket relays them to that org only.

Details: [`docs/DESIGN.md`](docs/DESIGN.md).

## Tests and CI

```bash
cd backend && pytest -q
```

105 tests: an RBAC matrix, a cross-tenant matrix, validation and workflows. See [`docs/RESULTS.md`](docs/RESULTS.md). GitHub Actions (`.github/workflows/ci.yml`) runs lint and tests against Postgres and Redis services, type-checks and builds the frontend, then builds the Docker image.
