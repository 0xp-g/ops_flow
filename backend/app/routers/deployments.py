"""Release records. Rollback = mark the bad release rolled_back + create a new linked release, in
one transaction. History is never overwritten."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import events
from app.db import get_db
from app.models import Deployment, DeploymentEvent, Service, User
from app.schemas import DeploymentIn
from app.security import MANAGER, current_user, owned, require_level

router = APIRouter(prefix="/api/deployments", tags=["deployments"])


def dep_out(d: Deployment) -> dict:
    return {
        k: getattr(d, k)
        for k in (
            "id",
            "service_id",
            "version",
            "environment",
            "status",
            "notes",
            "rollback_of_id",
            "created_by",
            "created_at",
        )
    }


@router.get("")
def list_deployments(
    service_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    q = select(Deployment).where(Deployment.org_id == user.org_id)
    if service_id:
        q = q.where(Deployment.service_id == service_id)
    return [dep_out(d) for d in db.scalars(q.order_by(Deployment.id.desc()).limit(200))]


@router.post("", status_code=201)
def record_deployment(
    body: DeploymentIn, user: User = Depends(require_level(MANAGER)), db: Session = Depends(get_db)
):
    owned(db, Service, body.service_id, user.org_id, "Service")
    d = Deployment(org_id=user.org_id, created_by=user.id, **body.model_dump())
    db.add(d)
    db.flush()
    db.add(
        DeploymentEvent(
            org_id=user.org_id,
            deployment_id=d.id,
            actor_id=user.id,
            kind=body.status,
            body=f"{body.version} to {body.environment}",
        )
    )
    db.commit()
    events.publish(user.org_id, "deployment.created", id=d.id, version=d.version, status=d.status)
    return dep_out(d)


@router.post("/{did}/rollback", status_code=201)
def rollback(did: int, user: User = Depends(require_level(MANAGER)), db: Session = Depends(get_db)):
    bad = owned(db, Deployment, did, user.org_id, "Deployment")
    if bad.status != "succeeded":
        raise HTTPException(409, f"Only a succeeded deployment can be rolled back (this is {bad.status}).")
    target = db.scalar(
        select(Deployment)
        .where(
            Deployment.org_id == user.org_id,
            Deployment.service_id == bad.service_id,
            Deployment.environment == bad.environment,
            Deployment.status == "succeeded",
            Deployment.id < bad.id,
        )
        .order_by(Deployment.id.desc())
        .limit(1)
    )
    if target is None:
        raise HTTPException(409, "No earlier successful deployment to roll back to.")
    bad.status = "rolled_back"
    new = Deployment(
        org_id=user.org_id,
        service_id=bad.service_id,
        version=target.version,
        environment=bad.environment,
        status="succeeded",
        rollback_of_id=bad.id,
        created_by=user.id,
        notes=f"rollback of #{bad.id} to {target.version}",
    )
    db.add(new)
    db.flush()
    db.add_all(
        [
            DeploymentEvent(
                org_id=user.org_id,
                deployment_id=bad.id,
                actor_id=user.id,
                kind="rolled_back",
                body=f"replaced by #{new.id}",
            ),
            DeploymentEvent(
                org_id=user.org_id,
                deployment_id=new.id,
                actor_id=user.id,
                kind="rollback",
                body=f"restored {target.version}",
            ),
        ]
    )
    db.commit()
    events.publish(user.org_id, "deployment.rolled_back", id=bad.id, new_id=new.id)
    return dep_out(new)
