"""the Watchlist remembers its findings: watchlist_findings

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-10 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "watchlist_findings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=300), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=10), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=True),
        sa.Column("subject", sa.String(length=200), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("usual", sa.Numeric(20, 4), nullable=True),
        sa.Column("now", sa.Numeric(20, 4), nullable=True),
        sa.Column("href", sa.String(length=500), nullable=False),
        sa.Column("first_seen", sa.Date(), nullable=False),
        sa.Column("last_seen", sa.Date(), nullable=False),
        sa.Column("resolved_on", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("snoozed_until", sa.Date(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("acted_by", sa.Uuid(), nullable=True),
        sa.Column("acted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('open', 'seen', 'snoozed')", name=op.f("ck_watchlist_findings_status_valid")),
        sa.ForeignKeyConstraint(
            ["acted_by"], ["users.id"], name=op.f("fk_watchlist_findings_acted_by_users"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_watchlist_findings")),
    )
    op.create_index(
        "uq_watchlist_findings_current",
        "watchlist_findings",
        ["key"],
        unique=True,
        postgresql_where=sa.text("resolved_on IS NULL"),
    )
    op.create_index("ix_watchlist_findings_subject", "watchlist_findings", ["subject_id"])


def downgrade() -> None:
    op.drop_index("ix_watchlist_findings_subject", table_name="watchlist_findings")
    op.drop_index("uq_watchlist_findings_current", table_name="watchlist_findings")
    op.drop_table("watchlist_findings")
