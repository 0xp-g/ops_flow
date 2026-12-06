from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Organization, Role, User
from app.schemas import LoginIn, SignupIn
from app.security import ADMIN, MANAGER, MEMBER, current_user, hash_password, issue_token, verify_password

router = APIRouter(prefix="/api", tags=["auth"])


def user_out(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "name": u.name,
        "org_id": u.org_id,
        "role": u.role.name,
        "role_level": u.role.level,
        "is_active": u.is_active,
    }


@router.post("/auth/signup", status_code=201)
def signup(body: SignupIn, db: Session = Depends(get_db)):
    """One transaction: organization + three built-in roles + the first admin. flush() gives us
    ids without committing; any failure rolls the whole tenant back."""
    try:
        org = Organization(name=body.org_name)
        db.add(org)
        db.flush()
        roles = {
            n: Role(org_id=org.id, name=n, level=lv, builtin=True)
            for n, lv in (("member", MEMBER), ("manager", MANAGER), ("admin", ADMIN))
        }
        db.add_all(roles.values())
        db.flush()
        user = User(
            org_id=org.id,
            role_id=roles["admin"].id,
            email=body.email.lower(),
            name=body.name,
            password_hash=hash_password(body.password),
        )
        db.add(user)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Email already registered.") from exc
    db.refresh(user)
    return {"access_token": issue_token(user), "user": user_out(user)}


@router.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password.")
    return {"access_token": issue_token(user), "token_type": "bearer", "user": user_out(user)}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)
