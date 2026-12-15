"""Capture fields and source trust, for order-independent merging (ADR-004).

Revision ID: 0930620e244a
Revises: 6b16bd69f270
Create Date: 2026-12-15 18:10:05.138385

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0930620e244a"
down_revision: str | Sequence[str] | None = "6b16bd69f270"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "captures",
        sa.Column(
            "fields", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
    )
    # Existing rows (if any) get the lowest trust; new rows must state it.
    op.add_column(
        "captures", sa.Column("source_trust", sa.SmallInteger(), server_default="1", nullable=False)
    )
    op.alter_column("captures", "source_trust", server_default=None)
    op.create_check_constraint(
        op.f("ck_captures_source_trust"), "captures", "source_trust BETWEEN 1 AND 3"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_captures_source_trust"), "captures", type_="check")
    op.drop_column("captures", "source_trust")
    op.drop_column("captures", "fields")
