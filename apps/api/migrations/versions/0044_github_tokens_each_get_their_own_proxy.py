"""github tokens each get their own proxy: no single proxy in use any more; a proxy with problems rests

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-01 03:53:38.893446
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("github_proxies", sa.Column("resting_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("github_proxies", sa.Column("rests_in_a_row", sa.Integer(), server_default="0", nullable=False))
    op.drop_index("uq_github_proxies_active", table_name="github_proxies", postgresql_where="active")
    op.drop_column("github_proxies", "active")
    # Tokens are given a proxy at their next request.
    op.add_column("github_tokens", sa.Column("proxy_id", sa.Uuid(), nullable=True))
    op.add_column("github_tokens", sa.Column("proxy_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("github_tokens", sa.Column("proxy_note", sa.String(length=300), nullable=True))
    op.create_foreign_key(
        op.f("fk_github_tokens_proxy_id_github_proxies"),
        "github_tokens",
        "github_proxies",
        ["proxy_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_github_tokens_proxy_id_github_proxies"), "github_tokens", type_="foreignkey")
    op.drop_column("github_tokens", "proxy_note")
    op.drop_column("github_tokens", "proxy_since")
    op.drop_column("github_tokens", "proxy_id")
    op.add_column(
        "github_proxies", sa.Column("active", sa.Boolean(), server_default=sa.false(), nullable=False)
    )  # none in use: direct, until one is chosen again
    op.create_index(
        "uq_github_proxies_active", "github_proxies", ["active"], unique=True, postgresql_where=sa.text("active")
    )
    op.drop_column("github_proxies", "rests_in_a_row")
    op.drop_column("github_proxies", "resting_until")
