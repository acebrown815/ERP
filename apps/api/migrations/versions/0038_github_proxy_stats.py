"""How GitHub answered the requests sent through each proxy, per hour (GitHub -> Proxies).

Revision ID: 0038
Revises: 0037
Create Date: 2026-11-25 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "github_proxy_stats",
        sa.Column("proxy_id", sa.Uuid(), nullable=False),
        sa.Column("hour", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False),
        sa.Column("limited", sa.Integer(), nullable=False),
        sa.Column("blocked", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["proxy_id"],
            ["github_proxies.id"],
            name=op.f("fk_github_proxy_stats_proxy_id_github_proxies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("proxy_id", "hour", name=op.f("pk_github_proxy_stats")),
    )


def downgrade() -> None:
    op.drop_table("github_proxy_stats")
