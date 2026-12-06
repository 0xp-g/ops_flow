"""Organization administration: users, roles, teams, memberships, services."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Role, Service, Team, TeamMember, User
from app.routers.auth import user_out
from app.schemas import MemberIn, RoleIn, ServiceIn, TeamIn, UserIn, UserPatch
from app.security import ADMIN, MANAGER, current_user, hash_password, owned, require_level

router = APIRouter(prefix="/api", tags=["organization"])


def _role(db: Session, org_id: int, name: str) -> Role:
    role = db.scalar(select(Role).where(Role.org_id == org_id, Role.name == name))
    if role is None:
        raise HTTPException(400, f"Unknown role '{name}'.")
    return role


def _commit(db: Session, conflict: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, conflict) from exc


@router.get("/users")
def list_users(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [user_out(u) for u in db.scalars(select(User).where(User.org_id == user.org_id).order_by(User.id))]


@router.post("/users", status_code=201)
def create_user(body: UserIn, admin: User = Depends(require_level(ADMIN)), db: Session = Depends(get_db)):
    u = User(
        org_id=admin.org_id,
        role_id=_role(db, admin.org_id, body.role).id,
        email=body.email.lower(),
        name=body.name,
        password_hash=hash_password(body.password),
    )
    db.add(u)
    _commit(db, "Email already registered.")
    db.refresh(u)
    return user_out(u)


@router.patch("/users/{uid}")
def update_user(
    uid: int, body: UserPatch, admin: User = Depends(require_level(ADMIN)), db: Session = Depends(get_db)
):
    u = owned(db, User, uid, admin.org_id, "User")
    if u.id == admin.id:
        raise HTTPException(400, "You cannot change your own role or status.")
    if body.role is not None:
        u.role_id = _role(db, admin.org_id, body.role).id
    if body.is_active is not None:
        u.is_active = body.is_active
    db.commit()
    db.refresh(u)
    return user_out(u)


@router.get("/roles")
def list_roles(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Role).where(Role.org_id == user.org_id).order_by(Role.level))
    return [{"id": r.id, "name": r.name, "level": r.level, "builtin": r.builtin} for r in rows]


@router.post("/roles", status_code=201)
def create_role(body: RoleIn, admin: User = Depends(require_level(ADMIN)), db: Session = Depends(get_db)):
    r = Role(org_id=admin.org_id, name=body.name, level=body.level)
    db.add(r)
    _commit(db, "Role exists.")
    return {"id": r.id, "name": r.name, "level": r.level, "builtin": False}


@router.get("/teams")
def list_teams(user: User = Depends(current_user), db: Session = Depends(get_db)):
    teams = db.scalars(select(Team).where(Team.org_id == user.org_id).order_by(Team.id)).all()
    members = db.execute(
        select(TeamMember.team_id, User.id, User.name)
        .join(User, User.id == TeamMember.user_id)
        .where(TeamMember.org_id == user.org_id)
    ).all()
    return [
        {"id": t.id, "name": t.name, "members": [{"id": m[1], "name": m[2]} for m in members if m[0] == t.id]}
        for t in teams
    ]


@router.post("/teams", status_code=201)
def create_team(body: TeamIn, mgr: User = Depends(require_level(MANAGER)), db: Session = Depends(get_db)):
    t = Team(org_id=mgr.org_id, name=body.name)
    db.add(t)
    _commit(db, "Team exists.")
    return {"id": t.id, "name": t.name, "members": []}


@router.post("/teams/{tid}/members", status_code=201)
def add_member(
    tid: int, body: MemberIn, mgr: User = Depends(require_level(MANAGER)), db: Session = Depends(get_db)
):
    owned(db, Team, tid, mgr.org_id, "Team")
    owned(db, User, body.user_id, mgr.org_id, "User")  # both sides must be in the caller's org
    db.add(TeamMember(org_id=mgr.org_id, team_id=tid, user_id=body.user_id))
    _commit(db, "Already a member.")
    return {"team_id": tid, "user_id": body.user_id}


@router.delete("/teams/{tid}/members/{uid}", status_code=204)
def remove_member(
    tid: int, uid: int, mgr: User = Depends(require_level(MANAGER)), db: Session = Depends(get_db)
):
    owned(db, Team, tid, mgr.org_id, "Team")
    m = db.scalar(
        select(TeamMember).where(
            TeamMember.team_id == tid, TeamMember.user_id == uid, TeamMember.org_id == mgr.org_id
        )
    )
    if m is None:
        raise HTTPException(404, "Membership not found.")
    db.delete(m)
    db.commit()


def service_out(s: Service) -> dict:
    return {"id": s.id, "name": s.name, "description": s.description, "team_id": s.team_id}


@router.get("/services")
def list_services(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [
        service_out(s)
        for s in db.scalars(select(Service).where(Service.org_id == user.org_id).order_by(Service.id))
    ]


@router.post("/services", status_code=201)
def create_service(
    body: ServiceIn, mgr: User = Depends(require_level(MANAGER)), db: Session = Depends(get_db)
):
    if body.team_id is not None:
        owned(db, Team, body.team_id, mgr.org_id, "Team")
    s = Service(org_id=mgr.org_id, **body.model_dump())
    db.add(s)
    _commit(db, "Service exists.")
    return service_out(s)
