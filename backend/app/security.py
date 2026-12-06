"""JWT auth + RBAC by role level + tenant scoping helpers."""

from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User

MEMBER, MANAGER, ADMIN = 10, 50, 100
_bearer = HTTPBearer(auto_error=False)


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    return bcrypt.checkpw(pw.encode(), hashed.encode())


def issue_token(user: User) -> str:
    now = datetime.now(UTC)
    s = get_settings()
    claims = {
        "sub": str(user.id),
        "org_id": user.org_id,
        "role": user.role.name,
        "iat": now,
        "exp": now + timedelta(minutes=s.jwt_ttl_minutes),
    }
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


def user_from_token(token: str, db: Session) -> User:
    try:
        claims = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=["HS256"],
            options={"require": ["exp", "sub", "org_id"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid or expired token.") from exc
    # Reload: claims are a hint, the database is the truth (deactivation/role change apply now).
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active or user.org_id != claims["org_id"]:
        raise HTTPException(401, "Account no longer valid.")
    return user


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)
) -> User:
    if creds is None:
        raise HTTPException(401, "Missing bearer token.")
    return user_from_token(creds.credentials, db)


def require_level(level: int):
    """Dependency factory: Depends(require_level(MANAGER)). Uses the role level loaded from the DB."""

    def checker(user: User = Depends(current_user)) -> User:
        if user.role.level < level:
            raise HTTPException(403, "Your role does not allow this action.")
        return user

    return checker


def owned(db: Session, model, obj_id: int, org_id: int, label: str):
    """Tenant-scoped fetch: another org's row is indistinguishable from a missing one (404)."""
    obj = db.get(model, obj_id)
    if obj is None or obj.org_id != org_id:
        raise HTTPException(404, f"{label} not found.")
    return obj
