"""Incident lifecycle. Each workflow writes the incident change AND its timeline event in ONE
transaction, commits once, and only then publishes a realtime event."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import events
from app.db import get_db
from app.models import Incident, IncidentEvent, Postmortem, Service, User
from app.schemas import CommentIn, IncidentIn, IncidentPatch, PostmortemIn
from app.security import MANAGER, MEMBER, current_user, owned, require_level

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


def incident_out(i: Incident) -> dict:
    return {
        k: getattr(i, k)
        for k in ("id", "service_id", "owner_id", "title", "severity", "status", "created_at", "resolved_at")
    }


def timeline(
    db: Session,
    incident: Incident,
    actor: User,
    kind: str,
    body: str = "",
    from_status: str | None = None,
    to_status: str | None = None,
) -> None:
    db.add(
        IncidentEvent(
            org_id=incident.org_id,
            incident_id=incident.id,
            actor_id=actor.id,
            kind=kind,
            body=body,
            from_status=from_status,
            to_status=to_status,
        )
    )


@router.get("")
def list_incidents(
    status: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    q = select(Incident).where(Incident.org_id == user.org_id)
    if status:
        q = q.where(Incident.status == status)
    return [incident_out(i) for i in db.scalars(q.order_by(Incident.id.desc()).limit(200))]


@router.post("", status_code=201)
def create_incident(
    body: IncidentIn, user: User = Depends(require_level(MEMBER)), db: Session = Depends(get_db)
):
    owned(db, Service, body.service_id, user.org_id, "Service")
    if body.owner_id is not None:
        owned(db, User, body.owner_id, user.org_id, "Owner")
    try:
        inc = Incident(org_id=user.org_id, **body.model_dump())
        db.add(inc)
        db.flush()  # need inc.id for the timeline row, still uncommitted
        timeline(db, inc, user, "created", f"{body.severity} incident opened", to_status="open")
        db.commit()  # both rows or neither
    except Exception:
        db.rollback()
        raise
    events.publish(user.org_id, "incident.created", id=inc.id, title=inc.title, severity=inc.severity)
    return incident_out(inc)


@router.get("/{iid}")
def get_incident(iid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inc = owned(db, Incident, iid, user.org_id, "Incident")
    evs = db.scalars(select(IncidentEvent).where(IncidentEvent.incident_id == iid).order_by(IncidentEvent.id))
    pm = db.scalar(select(Postmortem).where(Postmortem.incident_id == iid))
    return {
        **incident_out(inc),
        "timeline": [
            {
                k: getattr(e, k)
                for k in ("id", "kind", "body", "actor_id", "from_status", "to_status", "created_at")
            }
            for e in evs
        ],
        "postmortem": None
        if pm is None
        else {
            k: getattr(pm, k)
            for k in ("summary", "root_cause", "impact", "action_items", "author_id", "updated_at")
        },
    }


@router.patch("/{iid}")
def update_incident(
    iid: int, body: IncidentPatch, user: User = Depends(require_level(MEMBER)), db: Session = Depends(get_db)
):
    inc = owned(db, Incident, iid, user.org_id, "Incident")
    if body.owner_id is not None:
        owned(db, User, body.owner_id, user.org_id, "Owner")
        inc.owner_id = body.owner_id
        timeline(db, inc, user, "assigned", f"owner set to user {body.owner_id}")
    if body.status and body.status != inc.status:
        old = inc.status
        kind = "reopened" if old == "resolved" else "status_changed"
        inc.status = body.status
        inc.resolved_at = datetime.now(UTC) if body.status == "resolved" else None
        timeline(db, inc, user, kind, body.note, from_status=old, to_status=body.status)
    elif body.status or body.note:  # same state: record a note, never a fake transition
        timeline(db, inc, user, "comment", body.note or f"status confirmed as {inc.status}")
    db.commit()
    events.publish(user.org_id, "incident.updated", id=inc.id, status=inc.status)
    return incident_out(inc)


@router.post("/{iid}/comments", status_code=201)
def comment(
    iid: int, body: CommentIn, user: User = Depends(require_level(MEMBER)), db: Session = Depends(get_db)
):
    inc = owned(db, Incident, iid, user.org_id, "Incident")
    timeline(db, inc, user, "comment", body.body)
    db.commit()
    events.publish(user.org_id, "incident.comment", id=inc.id)
    return {"ok": True}


@router.put("/{iid}/postmortem")
def save_postmortem(
    iid: int, body: PostmortemIn, user: User = Depends(require_level(MANAGER)), db: Session = Depends(get_db)
):
    inc = owned(db, Incident, iid, user.org_id, "Incident")
    if inc.status != "resolved":
        raise HTTPException(409, "Resolve the incident before writing its postmortem.")
    pm = db.scalar(select(Postmortem).where(Postmortem.incident_id == iid))
    if pm is None:
        pm = Postmortem(org_id=user.org_id, incident_id=iid, author_id=user.id, **body.model_dump())
        db.add(pm)
        timeline(db, inc, user, "postmortem", "postmortem published")
    else:
        for k, v in body.model_dump().items():
            setattr(pm, k, v)
        timeline(db, inc, user, "postmortem", "postmortem updated")
    db.commit()
    events.publish(user.org_id, "incident.postmortem", id=inc.id)
    return {"ok": True}
