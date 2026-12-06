import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.db import engine
from app.models import Incident
from app.routers import incidents as incidents_router
from tests.conftest import PW, make_org, uniq


def test_signup_login_aliases_and_duplicates(client):
    email = f"{uniq('a')}@ex.com"
    assert (
        client.post("/api/auth/signup", json={"org_name": "Acme", "email": email, "password": PW}).status_code
        == 201
    )
    assert (
        client.post(
            "/api/auth/signup", json={"org_name": "Acme2", "email": email, "password": PW}
        ).status_code
        == 409
    )
    assert client.post("/api/auth/login", json={"username": email, "password": PW}).status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": "wrong"}).status_code == 401
    tok = client.post("/api/auth/login", json={"email": email, "password": PW}).json()["access_token"]
    me = client.get("/api/me", headers={"Authorization": f"Bearer {tok}"})
    assert me.json()["role"] == "admin" and me.json()["role_level"] == 100


def test_incident_and_timeline_commit_together_or_not_at_all(client, org_a, monkeypatch):
    def count():
        with sessionmaker(engine())() as db:
            return db.scalar(select(func.count()).select_from(Incident))

    before = count()

    def broken_timeline(*a, **k):
        raise RuntimeError("timeline insert failed")

    monkeypatch.setattr(incidents_router, "timeline", broken_timeline)
    with pytest.raises(RuntimeError):
        client.post(
            "/api/incidents",
            headers=org_a.headers["member"],
            json={"service_id": org_a.service_id, "title": "should vanish"},
        )
    assert count() == before  # the incident row was rolled back with the failed timeline row


def test_incident_lifecycle_timeline_and_postmortem(client, org_a):
    h = org_a.headers["member"]
    iid = client.post(
        "/api/incidents",
        headers=h,
        json={"service_id": org_a.service_id, "title": "5xx spike", "severity": "sev1"},
    ).json()["id"]
    client.patch(f"/api/incidents/{iid}", headers=h, json={"status": "investigating", "note": "on it"})
    client.patch(f"/api/incidents/{iid}", headers=h, json={"status": "investigating"})  # same state
    pm = {"summary": "bad deploy", "root_cause": "config typo"}
    assert (
        client.put(f"/api/incidents/{iid}/postmortem", headers=org_a.headers["manager"], json=pm).status_code
        == 409
    )
    client.patch(f"/api/incidents/{iid}", headers=h, json={"status": "resolved"})
    assert client.put(f"/api/incidents/{iid}/postmortem", headers=h, json=pm).status_code == 403  # member
    assert (
        client.put(f"/api/incidents/{iid}/postmortem", headers=org_a.headers["manager"], json=pm).status_code
        == 200
    )
    client.patch(f"/api/incidents/{iid}", headers=h, json={"status": "open", "note": "came back"})
    detail = client.get(f"/api/incidents/{iid}", headers=h).json()
    kinds = [e["kind"] for e in detail["timeline"]]
    assert kinds == ["created", "status_changed", "comment", "status_changed", "postmortem", "reopened"]
    assert detail["status"] == "open" and detail["resolved_at"] is None
    assert detail["postmortem"]["root_cause"] == "config typo"


def test_rollback_preserves_history(client, org_a):
    h = org_a.headers["manager"]
    svc = client.post("/api/services", headers=h, json={"name": uniq("api")}).json()["id"]
    v1 = client.post("/api/deployments", headers=h, json={"service_id": svc, "version": "1.0"}).json()
    v2 = client.post("/api/deployments", headers=h, json={"service_id": svc, "version": "2.0"}).json()
    assert (
        client.post(f"/api/deployments/{v1['id']}/rollback", headers=h).status_code == 409
    )  # nothing earlier
    rb = client.post(f"/api/deployments/{v2['id']}/rollback", headers=h).json()
    assert rb["version"] == "1.0" and rb["rollback_of_id"] == v2["id"] and rb["status"] == "succeeded"
    history = {d["id"]: d for d in client.get(f"/api/deployments?service_id={svc}", headers=h).json()}
    assert history[v2["id"]]["status"] == "rolled_back" and len(history) == 3
    assert client.post(f"/api/deployments/{v2['id']}/rollback", headers=h).status_code == 409


def test_role_change_and_deactivation_apply_immediately(client):
    o = make_org(client)
    member_token = o.headers["member"]
    r = client.post("/api/teams", headers=member_token, json={"name": uniq("t")})
    assert r.status_code == 403
    client.patch(f"/api/users/{o.users['member']}", headers=o.headers["admin"], json={"role": "manager"})
    # Same (old) JWT: role is re-read from the DB, so the promotion applies now.
    assert client.post("/api/teams", headers=member_token, json={"name": uniq("t")}).status_code == 201
    client.patch(f"/api/users/{o.users['member']}", headers=o.headers["admin"], json={"is_active": False})
    assert client.get("/api/me", headers=member_token).status_code == 401
    own = client.patch(f"/api/users/{o.users['admin']}", headers=o.headers["admin"], json={"role": "member"})
    assert own.status_code == 400


def test_custom_role_slots_into_hierarchy(client):
    o = make_org(client)
    client.post("/api/roles", headers=o.headers["admin"], json={"name": "oncall", "level": 60})
    email = f"{uniq('oc')}@ex.com"
    client.post(
        "/api/users",
        headers=o.headers["admin"],
        json={"email": email, "name": "oc", "password": PW, "role": "oncall"},
    )
    tok = client.post("/api/auth/login", json={"email": email, "password": PW}).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    assert (
        client.post("/api/services", headers=h, json={"name": uniq("s")}).status_code == 201
    )  # 60 >= manager
    assert (
        client.post("/api/roles", headers=h, json={"name": uniq("r"), "level": 5}).status_code == 403
    )  # < admin


def test_realtime_event_after_commit_is_org_scoped(client, org_a, org_b):
    tok = org_a.headers["member"]["Authorization"].split()[1]
    with client.websocket_connect(f"/ws/events?token={tok}") as ws:
        assert ws.receive_json()["kind"] == "connected"
        client.post(
            "/api/incidents",
            headers=org_b.headers["admin"],
            json={"service_id": org_b.service_id, "title": "B only"},
        )
        client.post(
            "/api/incidents",
            headers=org_a.headers["admin"],
            json={"service_id": org_a.service_id, "title": "A event"},
        )
        msg = ws.receive_json()
        while msg["kind"] == "ping":
            msg = ws.receive_json()
    assert msg["kind"] == "incident.created" and msg["title"] == "A event"  # B's event never arrived


def test_websocket_rejects_bad_token(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/ws/events?token=nope") as ws:
        ws.receive_json()
