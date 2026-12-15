"""Database tables (ADR-002, ADR-004, ADR-006).

Allowed values are stored as text with CHECK constraints instead of Postgres enums, so adding a
value later is a one-line migration. The Python tuples below are the single source for those values.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    ARRAY,
    BigInteger,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIMS = 384  # BAAI/bge-small-en-v1.5 (ADR-002)

PLATFORMS = ("instagram", "x", "web")
CAPTURE_METHODS = ("export", "share", "extension", "x_api", "muse", "manual")
ITEM_TYPES = ("reel", "post", "tweet", "link")
# Ordered from least to most content; availability only ever moves up (ADR-004 merge rule 2).
CONTENT_AVAILABILITY = ("none", "thin", "lure", "rich")
PROCESSING_STATUSES = (
    "discovered",
    "queued",
    "processing",
    "processed",
    "needs_review",
    "failed",
    "source_unavailable",
)
TRIAGE_STATUSES = ("inbox", "kept", "acted_on", "snoozed", "archived", "dismissed")
EXPIRY_CONFIDENCE = ("high", "low")
EXPIRY_SOURCES = ("machine", "user")
SUGGESTED_ACTIONS = ("apply", "build", "learn", "read", "get_link", "none")

# Deterministic constraint names, so Alembic migrations can refer to them.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def one_of(column: str, values: tuple[str, ...]) -> str:
    quoted = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({quoted})"


def alembic_include_name(name: str | None, type_: str, parent_names: object) -> bool:
    """Procrastinate owns its tables; Alembic only creates them (see its migration)."""
    return not (type_ == "table" and name is not None and name.startswith("procrastinate_"))


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Item(Base):
    """One saved post, merged from every capture of it."""

    __tablename__ = "items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(Text)
    # Instagram shortcode or tweet id; null until known (e.g. an unexpanded /share/ link).
    platform_item_id: Mapped[str | None] = mapped_column(Text)
    canonical_url: Mapped[str] = mapped_column(Text)
    item_type: Mapped[str | None] = mapped_column(Text)

    author_username: Mapped[str | None] = mapped_column(Text)
    author_name: Mapped[str | None] = mapped_column(Text)
    author_url: Mapped[str | None] = mapped_column(Text)
    caption: Mapped[str | None] = mapped_column(Text)
    hashtags: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    brand_partner: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    content_availability: Mapped[str] = mapped_column(Text, server_default="none")
    # Machine-owned. Background jobs write this, never triage_status.
    processing_status: Mapped[str] = mapped_column(Text, server_default="discovered")
    processing_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # User-owned (ADR-004 merge rule 4).
    triage_status: Mapped[str] = mapped_column(Text, server_default="inbox")
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    user_note: Mapped[str | None] = mapped_column(Text)

    expires_on: Mapped[date | None] = mapped_column(Date)
    expires_on_confidence: Mapped[str | None] = mapped_column(Text)
    expires_on_source: Mapped[str | None] = mapped_column(Text)

    # AI analysis (machine-owned). See analysis.py.
    summary: Mapped[str | None] = mapped_column(Text)
    topics: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default="{}")
    # 0 = unrelated to the owner's goals ... 3 = directly actionable for them.
    relevance: Mapped[int | None] = mapped_column(SmallInteger)
    suggested_action: Mapped[str | None] = mapped_column(Text)
    analysis: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    analysis_model: Mapped[str | None] = mapped_column(Text)
    analyzed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # sha256 of the analysed text; analysis/embedding re-run only when it changes (merge rule 5).
    text_hash: Mapped[bytes | None] = mapped_column(LargeBinary)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIMS), nullable=True)
    search_tsv: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(caption, '') || ' ' || coalesce(author_username, '')"
            " || ' ' || coalesce(author_name, '') || ' ' || coalesce(user_note, ''))",
            persisted=True,
        ),
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("platform", "canonical_url"),
        Index(
            "uq_items_platform_platform_item_id",
            "platform",
            "platform_item_id",
            unique=True,
            postgresql_where="platform_item_id IS NOT NULL",
        ),
        Index("ix_items_search_tsv", "search_tsv", postgresql_using="gin"),
        Index("ix_items_triage_status_last_saved_at", "triage_status", "last_saved_at"),
        Index("ix_items_processing_status", "processing_status"),
        Index("ix_items_expires_on", "expires_on", postgresql_where="expires_on IS NOT NULL"),
        CheckConstraint(one_of("platform", PLATFORMS), name="platform"),
        CheckConstraint(
            f"item_type IS NULL OR {one_of('item_type', ITEM_TYPES)}", name="item_type"
        ),
        CheckConstraint(
            one_of("content_availability", CONTENT_AVAILABILITY), name="content_availability"
        ),
        CheckConstraint(one_of("processing_status", PROCESSING_STATUSES), name="processing_status"),
        CheckConstraint(one_of("triage_status", TRIAGE_STATUSES), name="triage_status"),
        CheckConstraint(
            "expires_on_confidence IS NULL OR "
            + one_of("expires_on_confidence", EXPIRY_CONFIDENCE),
            name="expires_on_confidence",
        ),
        CheckConstraint(
            "expires_on_source IS NULL OR " + one_of("expires_on_source", EXPIRY_SOURCES),
            name="expires_on_source",
        ),
        CheckConstraint(
            "(expires_on IS NULL) = (expires_on_source IS NULL)", name="expires_on_has_source"
        ),
        CheckConstraint(
            "triage_status <> 'snoozed' OR snoozed_until IS NOT NULL", name="snooze_has_date"
        ),
        CheckConstraint("relevance IS NULL OR relevance BETWEEN 0 AND 3", name="relevance"),
        CheckConstraint(
            "suggested_action IS NULL OR " + one_of("suggested_action", SUGGESTED_ACTIONS),
            name="suggested_action",
        ),
        Index("ix_items_relevance", "relevance", postgresql_where="relevance IS NOT NULL"),
    )


class Capture(Base):
    """One capture event, stored verbatim and never modified (ADR-004 merge rule 1)."""

    __tablename__ = "captures"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="CASCADE"), index=True
    )
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True)
    platform: Mapped[str] = mapped_column(Text)
    capture_method: Mapped[str] = mapped_column(Text)
    original_url: Mapped[str] = mapped_column(Text)
    envelope_version: Mapped[int] = mapped_column(Integer)
    raw_payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # When the user saved/shared it (client clock); received_at is the server clock.
    captured_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    capture_token_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("capture_tokens.id", ondelete="SET NULL")
    )
    # Normalised envelope fields and the source's trust rank, so the item can be rebuilt from its
    # captures in any order with the same result (ADR-004 merge rules).
    fields: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    source_trust: Mapped[int] = mapped_column(SmallInteger)

    __table_args__ = (
        CheckConstraint(one_of("platform", PLATFORMS), name="platform"),
        CheckConstraint(one_of("capture_method", CAPTURE_METHODS), name="capture_method"),
        CheckConstraint("source_trust BETWEEN 1 AND 3", name="source_trust"),
    )


class CaptureToken(Base):
    """Bearer tokens for POST /api/captures (ADR-006). Only the SHA-256 hash is stored."""

    __tablename__ = "capture_tokens"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    client_name: Mapped[str] = mapped_column(Text, unique=True)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    scope: Mapped[str] = mapped_column(Text, server_default="capture:write")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("scope = 'capture:write'", name="scope"),
        CheckConstraint("octet_length(token_hash) = 32", name="token_hash_len"),
    )


class LlmUsage(Base):
    """One row per LLM call: the daily budget guard sums cost_usd (ADR-003)."""

    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    purpose: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(Text)
    item_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("items.id", ondelete="SET NULL")
    )
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6))
    request_id: Mapped[str | None] = mapped_column(Text)
