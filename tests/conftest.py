"""Shared fixtures. Tests marked `db` need a disposable Postgres + pgvector in DATABASE_URL.

All test data is invented. Never put real exports or captions in this public repo.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
needs_db = pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="needs Postgres")


def alembic_config() -> Config:
    return Config(str(ROOT / "alembic.ini"))


@pytest.fixture(scope="session")
def migrated() -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.fixture
def clean_db(migrated: None) -> Iterator[None]:
    from content_analyzer.db import get_engine

    def truncate() -> None:
        with get_engine().begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE llm_usage, captures, items, capture_tokens, procrastinate_jobs,"
                    " procrastinate_periodic_defers, procrastinate_events RESTART IDENTITY CASCADE"
                )
            )

    truncate()
    yield
    truncate()


@pytest.fixture
def session(clean_db: None) -> Iterator[Session]:
    from content_analyzer.db import get_sessionmaker

    with get_sessionmaker()() as s:
        yield s
