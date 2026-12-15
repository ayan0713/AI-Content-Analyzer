"""AI analysis columns on items and the llm_usage table (budget guard).

Revision ID: b99bbd67d7b5
Revises: aab78380bf28
Create Date: 2026-12-15 18:31:55.073744

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b99bbd67d7b5"
down_revision: str | Sequence[str] | None = "aab78380bf28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "llm_usage",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("item_id", sa.BigInteger(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=10, scale=6), nullable=False),
        sa.Column("request_id", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_llm_usage_item_id_items"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_usage")),
    )
    op.create_index(op.f("ix_llm_usage_created_at"), "llm_usage", ["created_at"], unique=False)
    op.add_column("items", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column(
        "items", sa.Column("topics", sa.ARRAY(sa.Text()), server_default="{}", nullable=False)
    )
    op.add_column("items", sa.Column("relevance", sa.SmallInteger(), nullable=True))
    op.add_column("items", sa.Column("suggested_action", sa.Text(), nullable=True))
    op.add_column(
        "items", sa.Column("analysis", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("items", sa.Column("analysis_model", sa.Text(), nullable=True))
    op.add_column("items", sa.Column("analyzed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_items_relevance",
        "items",
        ["relevance"],
        unique=False,
        postgresql_where="relevance IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_items_relevance"), "items", "relevance IS NULL OR relevance BETWEEN 0 AND 3"
    )
    op.create_check_constraint(
        op.f("ck_items_suggested_action"),
        "items",
        "suggested_action IS NULL OR suggested_action IN"
        " ('apply', 'build', 'learn', 'read', 'get_link', 'none')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_items_suggested_action"), "items", type_="check")
    op.drop_constraint(op.f("ck_items_relevance"), "items", type_="check")
    op.drop_index(
        "ix_items_relevance", table_name="items", postgresql_where="relevance IS NOT NULL"
    )
    op.drop_column("items", "analyzed_at")
    op.drop_column("items", "analysis_model")
    op.drop_column("items", "analysis")
    op.drop_column("items", "suggested_action")
    op.drop_column("items", "relevance")
    op.drop_column("items", "topics")
    op.drop_column("items", "summary")
    op.drop_index(op.f("ix_llm_usage_created_at"), table_name="llm_usage")
    op.drop_table("llm_usage")
