"""Group Briefs: the weekly brief per department manager, about their group, kept with the Company Briefs
(company_briefs.manager_id; none for the company's). One per week each.

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-10 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0056"
down_revision: str | None = "0055"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("company_briefs", sa.Column("manager_id", sa.Uuid(), nullable=True))
    op.drop_constraint("uq_company_briefs_week_start", "company_briefs", type_="unique")
    op.create_index(
        "uq_company_briefs_company_week",
        "company_briefs",
        ["week_start"],
        unique=True,
        postgresql_where=sa.text("manager_id IS NULL"),
    )
    op.create_index(
        "uq_company_briefs_group_week",
        "company_briefs",
        ["week_start", "manager_id"],
        unique=True,
        postgresql_where=sa.text("manager_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.execute("DELETE FROM company_briefs WHERE manager_id IS NOT NULL")
    op.drop_index("uq_company_briefs_group_week", table_name="company_briefs")
    op.drop_index("uq_company_briefs_company_week", table_name="company_briefs")
    op.create_unique_constraint("uq_company_briefs_week_start", "company_briefs", ["week_start"])
    op.drop_column("company_briefs", "manager_id")
