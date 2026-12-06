# OpsFlow: design notes

## High-level design

```mermaid
flowchart LR
  UI[React + TypeScript] -- JWT REST --> API[FastAPI]
  UI -. WS /ws/events?token= .-> API
  API -- one transaction per workflow --> PG[(PostgreSQL)]
  API -- publish after commit --> R[(Redis pub/sub org:<id>:events)]
  R --> API
```

| Decision | Why | Alternative and when |
|---|---|---|
| **Shared schema, `org_id` on every tenant table** | One database and one migration path; each query is filtered by the caller's `org_id` | Schema- or database-per-tenant for strict isolation or noisy tenants; PostgreSQL row-level security as defence in depth |
| JWT (HS256, 60 min) with `sub`, `org_id`, `role` | Stateless auth that works for REST and WebSockets | Server sessions; short JWT + refresh token in production |
| **Reload the user on every request** | Role changes and deactivation apply immediately, not at token expiry (tested) | Trust claims only: faster, but stale for up to 60 min |
| RBAC by numeric role level (member 10, manager 50, admin 100) | `require_level(MANAGER)` instead of `if role in [...]` everywhere; custom roles slot in (level 1–99, 100 reserved) | Permission sets per role when rights stop being hierarchical |
| Another org's resource returns **404, not 403** | Doesn't reveal that the id exists | — |
| One transaction per workflow (main row + timeline/audit row) | `flush()` to get ids, then a single `commit()`; any failure rolls back both (tested) | — |
| Publish to Redis **after** commit | Never announce something that could roll back; if Redis is down the state is still correct and the UI refetches | Transactional outbox when delivery must be guaranteed |
| Rollback creates a new release linked by `rollback_of_id` | History is never overwritten; the audit trail is honest | Mutating the old row (loses history) |
| Alembic migrations | Reviewable, versioned schema changes; tests run the real migration | `create_all()` (no history) |

## Low-level design

| Module | Responsibility |
|---|---|
| `models.py` | Organization, Role, User, Team, TeamMember, Service, Incident, IncidentEvent, Postmortem, Deployment, DeploymentEvent |
| `security.py` | bcrypt hashing, `issue_token`, `user_from_token` (decode + reload), `current_user`, `require_level()` dependency factory, `owned()` tenant-scoped fetch |
| `routers/auth.py` | Signup (org + 3 built-in roles + admin in one transaction), login (accepts `email` or `username`), `/me` |
| `routers/org.py` | Users, roles, teams, memberships (both sides must be in the caller's org), services |
| `routers/incidents.py` | Create (incident + `created` event), status changes (`status_changed` / `reopened`, a same-state update becomes a comment), comments, postmortem (only once resolved, manager+) |
| `routers/deployments.py` | Record releases, rollback (marks the old release `rolled_back` + new linked release + two events, one commit) |
| `events.py`, `main.py` | Post-commit publish; dashboard; org-scoped WebSocket |

**Patterns:** Dependency Injection (`Depends(get_db)`, `Depends(require_level(...))`), a Factory function for authorization dependencies, Unit of Work (the SQLAlchemy session per request: flush/commit/rollback), Observer/Pub-Sub (Redis org channels), Audit log (append-only timelines), and DTO mapping (Pydantic in, `*_out()` dicts out).

**OOP and SOLID:** ORM models encapsulate table structure and relationships. Pydantic schemas are the validation boundary (input objects are never trusted). Routers depend on abstractions supplied through DI, so tests can swap the database. Each router module has one area of responsibility (SRP). Adding a role needs no new code (OCP).

## Failure behaviour

| Scenario | Result |
|---|---|
| Timeline insert fails during incident creation | Whole transaction rolls back, no orphan incident (tested) |
| Redis down | Writes succeed; `publish()` returns False; the UI refreshes on its own actions |
| Stale JWT after demotion or deactivation | The next request uses the DB role, or gets 401 (tested) |
| Cross-tenant id guessing | 404 on every resource type (tested matrix) |
| Postmortem before resolution | 409 |
| Rollback with no earlier good release | 409 |

## Limits

- No refresh tokens or revocation list; tokens live 60 minutes (deactivation still applies immediately because of the reload).
- Role levels are coarse (hierarchical, not fine-grained permissions).
- No pagination beyond `limit 200`; no email notifications.
