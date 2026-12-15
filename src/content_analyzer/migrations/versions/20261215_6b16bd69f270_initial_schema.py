"""Initial schema: items, captures, capture_tokens (ADR-002, ADR-004, ADR-006).

Revision ID: 6b16bd69f270
Revises:
Create Date: 2026-12-15 18:06:02.923668

"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "6b16bd69f270"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Needs a superuser or a trusted extension; the pgvector/pgvector image user is a superuser.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "capture_tokens",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("client_name", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("scope", sa.Text(), server_default="capture:write", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("scope = 'capture:write'", name=op.f("ck_capture_tokens_scope")),
        sa.CheckConstraint(
            "octet_length(token_hash) = 32", name=op.f("ck_capture_tokens_token_hash_len")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_capture_tokens")),
        sa.UniqueConstraint("client_name", name=op.f("uq_capture_tokens_client_name")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_capture_tokens_token_hash")),
    )
    op.create_table(
        "items",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("platform_item_id", sa.Text(), nullable=True),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("item_type", sa.Text(), nullable=True),
        sa.Column("author_username", sa.Text(), nullable=True),
        sa.Column("author_name", sa.Text(), nullable=True),
        sa.Column("author_url", sa.Text(), nullable=True),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("hashtags", sa.ARRAY(sa.Text()), server_default="{}", nullable=False),
        sa.Column("brand_partner", sa.Text(), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_saved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_saved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("content_availability", sa.Text(), server_default="none", nullable=False),
        sa.Column("processing_status", sa.Text(), server_default="discovered", nullable=False),
        sa.Column(
            "processing_updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("triage_status", sa.Text(), server_default="inbox", nullable=False),
        sa.Column("snoozed_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_note", sa.Text(), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("expires_on_confidence", sa.Text(), nullable=True),
        sa.Column("expires_on_source", sa.Text(), nullable=True),
        sa.Column("text_hash", sa.LargeBinary(), nullable=True),
        sa.Column("embedding", pgvector.sqlalchemy.vector.VECTOR(dim=384), nullable=True),
        sa.Column(
            "search_tsv",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('english', coalesce(caption, '') || ' ' || coalesce(author_username, '') || ' ' || coalesce(author_name, '') || ' ' || coalesce(user_note, ''))",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "content_availability IN ('none', 'thin', 'lure', 'rich')",
            name=op.f("ck_items_content_availability"),
        ),
        sa.CheckConstraint(
            "expires_on_confidence IS NULL OR expires_on_confidence IN ('high', 'low')",
            name=op.f("ck_items_expires_on_confidence"),
        ),
        sa.CheckConstraint(
            "expires_on_source IS NULL OR expires_on_source IN ('machine', 'user')",
            name=op.f("ck_items_expires_on_source"),
        ),
        sa.CheckConstraint(
            "item_type IS NULL OR item_type IN ('reel', 'post', 'tweet', 'link')",
            name=op.f("ck_items_item_type"),
        ),
        sa.CheckConstraint("platform IN ('instagram', 'x', 'web')", name=op.f("ck_items_platform")),
        sa.CheckConstraint(
            "processing_status IN ('discovered', 'queued', 'processing', 'processed', 'needs_review', 'failed', 'source_unavailable')",
            name=op.f("ck_items_processing_status"),
        ),
        sa.CheckConstraint(
            "triage_status <> 'snoozed' OR snoozed_until IS NOT NULL",
            name=op.f("ck_items_snooze_has_date"),
        ),
        sa.CheckConstraint(
            "triage_status IN ('inbox', 'kept', 'acted_on', 'snoozed', 'archived', 'dismissed')",
            name=op.f("ck_items_triage_status"),
        ),
        sa.CheckConstraint(
            "(expires_on IS NULL) = (expires_on_source IS NULL)",
            name=op.f("ck_items_expires_on_has_source"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
        sa.UniqueConstraint(
            "platform", "canonical_url", name=op.f("uq_items_platform_canonical_url")
        ),
    )
    op.create_index(
        "ix_items_expires_on",
        "items",
        ["expires_on"],
        unique=False,
        postgresql_where="expires_on IS NOT NULL",
    )
    op.create_index("ix_items_processing_status", "items", ["processing_status"], unique=False)
    op.create_index(
        "ix_items_search_tsv", "items", ["search_tsv"], unique=False, postgresql_using="gin"
    )
    op.create_index(
        "ix_items_triage_status_last_saved_at",
        "items",
        ["triage_status", "last_saved_at"],
        unique=False,
    )
    op.create_index(
        "uq_items_platform_platform_item_id",
        "items",
        ["platform", "platform_item_id"],
        unique=True,
        postgresql_where="platform_item_id IS NOT NULL",
    )
    op.create_table(
        "captures",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=False),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("platform", sa.Text(), nullable=False),
        sa.Column("capture_method", sa.Text(), nullable=False),
        sa.Column("original_url", sa.Text(), nullable=False),
        sa.Column("envelope_version", sa.Integer(), nullable=False),
        sa.Column("raw_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("capture_token_id", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            "capture_method IN ('export', 'share', 'extension', 'x_api', 'muse', 'manual')",
            name=op.f("ck_captures_capture_method"),
        ),
        sa.CheckConstraint(
            "platform IN ('instagram', 'x', 'web')", name=op.f("ck_captures_platform")
        ),
        sa.ForeignKeyConstraint(
            ["capture_token_id"],
            ["capture_tokens.id"],
            name=op.f("fk_captures_capture_token_id_capture_tokens"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_captures_item_id_items"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_captures")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_captures_idempotency_key")),
    )
    op.create_index(op.f("ix_captures_item_id"), "captures", ["item_id"], unique=False)


def downgrade() -> None:
    """Downgrade schema. Leaves the vector extension installed."""
    op.drop_index(op.f("ix_captures_item_id"), table_name="captures")
    op.drop_table("captures")
    op.drop_index(
        "uq_items_platform_platform_item_id",
        table_name="items",
        postgresql_where="platform_item_id IS NOT NULL",
    )
    op.drop_index("ix_items_triage_status_last_saved_at", table_name="items")
    op.drop_index("ix_items_search_tsv", table_name="items", postgresql_using="gin")
    op.drop_index("ix_items_processing_status", table_name="items")
    op.drop_index(
        "ix_items_expires_on", table_name="items", postgresql_where="expires_on IS NOT NULL"
    )
    op.drop_table("items")
    op.drop_table("capture_tokens")
