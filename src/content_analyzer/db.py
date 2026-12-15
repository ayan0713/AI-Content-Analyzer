"""Database engine. One engine per process (ADR-001: API and worker share a process)."""

from functools import lru_cache

from sqlalchemy import Engine, create_engine, text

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
