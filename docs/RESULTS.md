# Test results

Run on 2026-11-12: `pytest -q` → **105 passed** (PostgreSQL 16, Redis 7, real Alembic migration).

| Group | Cases | What it proves |
|---|---|---|
| RBAC matrix (18 endpoints × anonymous/member/manager/admin) | 72 | 401 without a token, 403 below the required level, 2xx at or above it |
| Cross-tenant matrix | 10 | Org B's **admin** gets 404 on every kind of org A resource, including when attaching A's service or team to B's records |
| List isolation | 5 | Users, services, incidents, deployments and teams lists never overlap between orgs |
| Input validation | 10 | Bad severity, environment, email or password, and reserved role level 100, all give 422 |
| Workflows | 8 | Signup, login aliases and duplicates; incident + timeline rollback on failure; full lifecycle with reopen and postmortem rules; release rollback history; promotion and deactivation applying to an old JWT immediately; custom role levels; org-scoped realtime events; WebSocket auth |

A browser run (Playwright) also passed: signup, create a service, declare a sev1 incident, investigating, resolved, publish the postmortem.
