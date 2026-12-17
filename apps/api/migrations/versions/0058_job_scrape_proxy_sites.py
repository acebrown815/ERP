"""What each site thinks of each saved proxy, kept from one job scrape to the next: when it last worked there, and
until when it's frozen there after the site refused it.

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-17 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0058"
down_revision: str | None = "0057"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "job_scrape_proxy_sites",
        sa.Column("proxy_id", sa.Uuid(), nullable=False),
        sa.Column("site", sa.String(length=100), nullable=False),
        sa.Column("worked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("frozen_until", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["proxy_id"],
            ["github_proxies.id"],
            name=op.f("fk_job_scrape_proxy_sites_proxy_id_github_proxies"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("proxy_id", "site", name=op.f("pk_job_scrape_proxy_sites")),
    )


def downgrade() -> None:
    op.drop_table("job_scrape_proxy_sites")
