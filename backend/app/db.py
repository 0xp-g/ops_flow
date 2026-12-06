from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


@lru_cache
def engine():
    return create_engine(get_settings().database_url, pool_pre_ping=True)


def get_db():
    """One session per request; never a global long-lived session."""
    db = sessionmaker(engine(), expire_on_commit=False)()
    try:
        yield db
    finally:
        db.close()
