"""Parametrized authorization / tenant-isolation / validation matrix (100+ executable cases)."""

import pytest

from tests.conftest import PW, uniq

MEMBER, MANAGER, ADMIN = 10, 50, 100
LEVELS = {"member": MEMBER, "manager": MANAGER, "admin": ADMIN}

# (name, method, path, body factory, minimum role level)
ENDPOINTS = [
    ("me", "GET", "/api/me", None, MEMBER),
    ("dashboard", "GET", "/api/dashboard", None, MEMBER),
    ("list users", "GET", "/api/users", None, MEMBER),
    (
        "create user",
        "POST",
        "/api/users",
        lambda o: {"email": f"{uniq()}@ex.com", "name": "n", "password": PW, "role": "member"},
        ADMIN,
    ),
    ("update user", "PATCH", "/api/users/{member}", lambda o: {"is_active": True}, ADMIN),
    ("list roles", "GET", "/api/roles", None, MEMBER),
    ("create role", "POST", "/api/roles", lambda o: {"name": uniq("r"), "level": 30}, ADMIN),
    ("list teams", "GET", "/api/teams", None, MEMBER),
    ("create team", "POST", "/api/teams", lambda o: {"name": uniq("t")}, MANAGER),
    ("list services", "GET", "/api/services", None, MEMBER),
    ("create service", "POST", "/api/services", lambda o: {"name": uniq("s")}, MANAGER),
    ("list incidents", "GET", "/api/incidents", None, MEMBER),
    (
        "create incident",
        "POST",
        "/api/incidents",
        lambda o: {"service_id": o.service_id, "title": "slow api"},
        MEMBER,
    ),
    ("get incident", "GET", "/api/incidents/{incident}", None, MEMBER),
    ("update incident", "PATCH", "/api/incidents/{incident}", lambda o: {"note": "looking"}, MEMBER),
    ("comment", "POST", "/api/incidents/{incident}/comments", lambda o: {"body": "hi"}, MEMBER),
    ("list deployments", "GET", "/api/deployments", None, MEMBER),
    (
        "record deployment",
        "POST",
        "/api/deployments",
        lambda o: {"service_id": o.service_id, "version": uniq("v")},
        MANAGER,
    ),
]


def fmt(path, o):
    return path.format(member=o.users["member"], incident=o.incident_id, deployment=o.deployment_id)


@pytest.mark.parametrize("role", ["anonymous", "member", "manager", "admin"])
@pytest.mark.parametrize(
    ("name", "method", "path", "body", "level"), ENDPOINTS, ids=[e[0] for e in ENDPOINTS]
)
def test_rbac(client, org_a, role, name, method, path, body, level):
    headers = org_a.headers.get(role, {})
    r = client.request(method, fmt(path, org_a), headers=headers, json=body(org_a) if body else None)
    if role == "anonymous":
        assert r.status_code == 401
    elif LEVELS[role] < level:
        assert r.status_code == 403, r.text
    else:
        assert r.status_code in (200, 201), r.text


# Org B's admin (highest role) tries to touch org A's resources: always 404, never 403 or 2xx.
CROSS_TENANT = [
    ("GET", "/api/incidents/{incident}", None),
    ("PATCH", "/api/incidents/{incident}", {"status": "resolved"}),
    ("POST", "/api/incidents/{incident}/comments", {"body": "x"}),
    ("PUT", "/api/incidents/{incident}/postmortem", {"summary": "s", "root_cause": "r"}),
    ("PATCH", "/api/users/{member}", {"is_active": False}),
    ("POST", "/api/teams/{team}/members", {"user_id": 1}),
    ("POST", "/api/deployments/{deployment}/rollback", None),
    ("POST", "/api/incidents", "service"),  # B creates incident on A's service
    ("POST", "/api/deployments", "service-dep"),
    ("POST", "/api/services", "team"),  # B attaches its service to A's team
]


@pytest.mark.parametrize(("method", "path", "body"), CROSS_TENANT)
def test_cross_tenant_is_404(client, org_a, org_b, method, path, body):
    if body == "service":
        body = {"service_id": org_a.service_id, "title": "sneaky"}
    elif body == "service-dep":
        body = {"service_id": org_a.service_id, "version": "9.9.9"}
    elif body == "team":
        body = {"name": uniq("s"), "team_id": org_a.team_id}
    p = path.format(
        incident=org_a.incident_id,
        member=org_a.users["member"],
        team=org_a.team_id,
        deployment=org_a.deployment_id,
    )
    assert client.request(method, p, headers=org_b.headers["admin"], json=body).status_code == 404


@pytest.mark.parametrize(
    "path", ["/api/users", "/api/services", "/api/incidents", "/api/deployments", "/api/teams"]
)
def test_lists_only_show_own_org(client, org_a, org_b, path):
    a_ids = {x["id"] for x in client.get(path, headers=org_a.headers["admin"]).json()}
    b_ids = {x["id"] for x in client.get(path, headers=org_b.headers["admin"]).json()}
    assert a_ids and b_ids and not (a_ids & b_ids)


INVALID = [
    ("/api/incidents", {"service_id": 1, "title": "ok title", "severity": "sev9"}),
    ("/api/incidents", {"service_id": 1, "title": "x"}),
    ("/api/incidents", {"title": "missing service"}),
    ("/api/deployments", {"service_id": 1, "version": "1", "environment": "moon"}),
    ("/api/deployments", {"service_id": 1, "version": ""}),
    ("/api/roles", {"name": "superadmin", "level": 100}),  # 100 reserved
    ("/api/roles", {"name": "Bad Name", "level": 20}),
    ("/api/users", {"email": "not-an-email", "name": "n", "password": PW}),
    ("/api/users", {"email": "a@ex.com", "name": "n", "password": "short"}),
    ("/api/services", {"name": ""}),
]


@pytest.mark.parametrize(("path", "body"), INVALID)
def test_validation_rejects_bad_input(client, org_a, path, body):
    assert client.post(path, headers=org_a.headers["admin"], json=body).status_code == 422
