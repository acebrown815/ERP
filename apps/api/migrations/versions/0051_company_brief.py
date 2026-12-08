"""The weekly Company Brief (reporting/brief.py), and the AI's explanation of a Watchlist finding (reporting/explain.py)

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-08 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0051"
down_revision: str | None = "0050"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "watchlist_findings", sa.Column("explanation", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("watchlist_findings", sa.Column("explained_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("watchlist_findings", sa.Column("explain_model", sa.String(length=100), nullable=True))
    op.create_table(
        "company_briefs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("facts", sa.Text(), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_briefs")),
        sa.UniqueConstraint("week_start", name=op.f("uq_company_briefs_week_start")),
    )


def downgrade() -> None:
    op.drop_table("company_briefs")
    op.drop_column("watchlist_findings", "explain_model")
    op.drop_column("watchlist_findings", "explained_at")
    op.drop_column("watchlist_findings", "explanation")
