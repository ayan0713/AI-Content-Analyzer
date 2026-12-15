"""Database engine. One engine per process (ADR-001: API and worker share a process)."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from content_analyzer.config import get_settings


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=5)


def database_is_up(engine: Engine) -> bool:
    """Return True if a trivial query succeeds. Never raises."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        return False
    return True


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request. Callers commit explicitly."""
    with get_sessionmaker()() as session:
        yield session


def worker_is_alive(engine: Engine, max_age_seconds: int = 600) -> bool:
    """True if a Procrastinate worker sent a heartbeat recently (ADR-003 health check)."""
    try:
        with engine.connect() as conn:
            fresh = conn.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM procrastinate_workers"
                    " WHERE last_heartbeat > now() - make_interval(secs => :secs))"
                ),
                {"secs": max_age_seconds},
            ).scalar()
    except Exception:
        return False
    return bool(fresh)
