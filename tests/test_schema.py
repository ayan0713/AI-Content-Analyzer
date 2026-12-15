"""Migration and constraint tests. Need a disposable Postgres with pgvector (DATABASE_URL)."""

import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import IntegrityError

from content_analyzer.models import Base

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif("DATABASE_URL" not in os.environ, reason="needs Postgres"),
]

ROOT = Path(__file__).resolve().parents[1]


def alembic_config() -> Config:
    return Config(str(ROOT / "alembic.ini"))


@pytest.fixture(scope="module")
def migrated() -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.fixture
def conn(migrated: None) -> Iterator[Connection]:
    """A connection whose work is rolled back after each test."""
    engine = create_engine(os.environ["DATABASE_URL"])
    with engine.connect() as connection:
        trans = connection.begin()
        yield connection
        trans.rollback()
    engine.dispose()


def insert_item(conn: Connection, **overrides: object) -> int:
    values: dict[str, object] = {
        "platform": "instagram",
        "platform_item_id": "ABC123",
        "canonical_url": "https://www.instagram.com/reel/ABC123/",
    }
    values.update(overrides)
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    # Column names come from this test file only; values are bound parameters.
    sql = f"INSERT INTO items ({cols}) VALUES ({params}) RETURNING id"  # noqa: S608
    return int(conn.execute(text(sql), values).scalar_one())


def test_downgrade_and_upgrade_round_trip(migrated: None) -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_models_match_migrations(conn: Connection) -> None:
    diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_item_defaults(conn: Connection) -> None:
    item_id = insert_item(conn)
    row = conn.execute(
        text(
            "SELECT content_availability, processing_status, triage_status, hashtags"
            " FROM items WHERE id = :id"
        ),
        {"id": item_id},
    ).one()
    assert tuple(row) == ("none", "discovered", "inbox", [])


def test_same_platform_item_id_is_one_item(conn: Connection) -> None:
    insert_item(conn)
    with pytest.raises(IntegrityError):
        insert_item(conn, canonical_url="https://www.instagram.com/p/ABC123/")


def test_unknown_platform_item_ids_may_repeat(conn: Connection) -> None:
    insert_item(conn, platform_item_id=None, canonical_url="https://www.instagram.com/share/a/")
    insert_item(conn, platform_item_id=None, canonical_url="https://www.instagram.com/share/b/")


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("platform", "tiktok"),
        ("processing_status", "done"),
        ("triage_status", "deleted"),
        ("content_availability", "full"),
        ("item_type", "story"),
    ],
)
def test_check_constraints_reject_unknown_values(conn: Connection, column: str, value: str) -> None:
    with pytest.raises(IntegrityError):
        insert_item(conn, **{column: value})


def test_snoozed_needs_a_date(conn: Connection) -> None:
    with pytest.raises(IntegrityError):
        insert_item(conn, triage_status="snoozed")


def test_expiry_needs_a_source(conn: Connection) -> None:
    with pytest.raises(IntegrityError):
        insert_item(conn, expires_on="2027-01-31")


def test_full_text_search_finds_caption_words(conn: Connection) -> None:
    item_id = insert_item(conn, caption="Forward deployed engineer internship, apply by Friday")
    found = conn.execute(
        text("SELECT id FROM items WHERE search_tsv @@ plainto_tsquery('english', 'internships')")
    ).scalars()
    assert item_id in list(found)


def test_embedding_accepts_384_dims_and_cosine_search(conn: Connection) -> None:
    item_id = insert_item(conn)
    vec = "[" + ",".join(["0.1"] * 384) + "]"
    conn.execute(text("UPDATE items SET embedding = :v WHERE id = :id"), {"v": vec, "id": item_id})
    dist = conn.execute(
        text("SELECT embedding <=> CAST(:v AS vector) FROM items WHERE id = :id"),
        {"v": vec, "id": item_id},
    ).scalar_one()
    assert dist == pytest.approx(0.0, abs=1e-6)


def test_capture_idempotency_key_is_unique(conn: Connection) -> None:
    item_id = insert_item(conn)
    sql = text(
        "INSERT INTO captures (item_id, idempotency_key, platform, capture_method, original_url,"
        " envelope_version, raw_payload)"
        " VALUES (:item, 'ig:export:ABC123', 'instagram', 'export', 'https://x', 1, '{}')"
    )
    conn.execute(sql, {"item": item_id})
    with pytest.raises(IntegrityError):
        conn.execute(sql, {"item": item_id})


def test_capture_tokens_store_only_a_32_byte_hash(conn: Connection) -> None:
    sql = text("INSERT INTO capture_tokens (client_name, token_hash) VALUES (:n, :h)")
    conn.execute(sql, {"n": "shortcut", "h": hashlib.sha256(b"secret").digest()})
    with pytest.raises(IntegrityError):
        conn.execute(sql, {"n": "extension", "h": b"plaintext-token"})
