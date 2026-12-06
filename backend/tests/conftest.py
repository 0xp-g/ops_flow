import os

os.environ.setdefault("OF_DATABASE_URL", "postgresql+psycopg://postgres@localhost:5433/opsflow_test")
os.environ.setdefault("OF_REDIS_URL", "redis://localhost:6379/4")

import uuid  # noqa: E402
from dataclasses import dataclass  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

HERE = os.path.dirname(__file__)
PW = "correct-horse-1"


@dataclass
class Org:
    id: int
    headers: dict  # role name -> auth headers
    users: dict  # role name -> user id
    service_id: int
    team_id: int
    incident_id: int
    deployment_id: int


def uniq(prefix="x"):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


@pytest.fixture(scope="session")
def client():
    cfg = Config(os.path.join(HERE, "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "..", "alembic"))
    cfg.attributes["database_url"] = os.environ["OF_DATABASE_URL"]
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    from app.main import app

    return TestClient(app)


def make_org(client) -> Org:
    r = client.post(
        "/api/auth/signup", json={"org_name": uniq("org"), "email": f"{uniq('admin')}@ex.com", "password": PW}
    )
    admin = {"Authorization": f"Bearer {r.json()['access_token']}"}
    headers, users = {"admin": admin}, {"admin": r.json()["user"]["id"]}
    for role in ("manager", "member"):
        email = f"{uniq(role)}@ex.com"
        u = client.post(
            "/api/users", headers=admin, json={"email": email, "name": role, "password": PW, "role": role}
        )
        users[role] = u.json()["id"]
        tok = client.post("/api/auth/login", json={"email": email, "password": PW}).json()["access_token"]
        headers[role] = {"Authorization": f"Bearer {tok}"}
    team = client.post("/api/teams", headers=admin, json={"name": uniq("team")}).json()["id"]
    svc = client.post("/api/services", headers=admin, json={"name": uniq("svc"), "team_id": team}).json()[
        "id"
    ]
    inc = client.post("/api/incidents", headers=admin, json={"service_id": svc, "title": "db down"}).json()[
        "id"
    ]
    dep = client.post("/api/deployments", headers=admin, json={"service_id": svc, "version": "1.0.0"}).json()[
        "id"
    ]
    return Org(r.json()["user"]["org_id"], headers, users, svc, team, inc, dep)


@pytest.fixture(scope="session")
def org_a(client):
    return make_org(client)


@pytest.fixture(scope="session")
def org_b(client):
    return make_org(client)
