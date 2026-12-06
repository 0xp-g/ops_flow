import asyncio
from pathlib import Path

import redis.asyncio as aioredis
from fastapi import Depends, FastAPI, HTTPException, WebSocket
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db import engine, get_db
from app.events import channel
from app.models import Deployment, Incident, Service, User
from app.routers import auth, deployments, incidents, org
from app.security import current_user, user_from_token

s = get_settings()
app = FastAPI(title="OpsFlow", version="0.1.0")
for r in (auth, org, incidents, deployments):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/dashboard")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    org = user.org_id
    by_status = dict(
        db.execute(
            select(Incident.status, func.count()).where(Incident.org_id == org).group_by(Incident.status)
        ).all()
    )
    open_by_sev = dict(
        db.execute(
            select(Incident.severity, func.count())
            .where(Incident.org_id == org, Incident.status != "resolved")
            .group_by(Incident.severity)
        ).all()
    )
    return {
        "services": db.scalar(select(func.count()).select_from(Service).where(Service.org_id == org)),
        "incidents_by_status": by_status,
        "open_incidents_by_severity": open_by_sev,
        "deployments": db.scalar(
            select(func.count()).select_from(Deployment).where(Deployment.org_id == org)
        ),
    }


@app.websocket("/ws/events")
async def org_events(ws: WebSocket, token: str = ""):
    """Org-scoped realtime feed. Browsers can't set WS headers, so the JWT comes as ?token=."""
    await ws.accept()

    def auth_user():
        with sessionmaker(engine())() as db:
            try:
                return user_from_token(token, db).org_id
            except HTTPException:
                return None

    org_id = await asyncio.to_thread(auth_user)
    if org_id is None:
        await ws.close(code=4401)
        return
    client = aioredis.from_url(s.redis_url)
    try:
        async with client.pubsub() as ps:
            await ps.subscribe(channel(org_id))  # only this tenant's channel
            await ws.send_json({"kind": "connected"})
            loop = asyncio.get_running_loop()
            last_sent = loop.time()
            while True:
                msg = await ps.get_message(ignore_subscribe_messages=True, timeout=5)
                if msg is not None:
                    await ws.send_text(msg["data"].decode())
                    last_sent = loop.time()
                elif loop.time() - last_sent > 25:  # heartbeat only after real silence
                    await ws.send_json({"kind": "ping"})
                    last_sent = loop.time()
    except Exception:
        pass
    finally:
        await client.aclose()


if s.static_dir:
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles

    app.mount("/assets", StaticFiles(directory=Path(s.static_dir) / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith(("api/", "ws/")):
            raise HTTPException(404, "Not found.")
        return FileResponse(Path(s.static_dir) / "index.html")
