"""A weekly report's blockers / help request can be marked resolved, by its author.

Until now a rating closed it (it left the reviewer's "Needs your attention" list), so reports already rated that
raised something start resolved, at the time of the rating, with no one named as having marked it.

Revision ID: 0030
Revises: 0029
Create Date: 2026-11-20 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("work_reports", sa.Column("help_resolved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("work_reports", sa.Column("help_resolved_by", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_work_reports_help_resolved_by_users"),
        "work_reports",
        "users",
        ["help_resolved_by"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.execute(
        "UPDATE work_reports SET help_resolved_at = reviewed_at"
        " WHERE manager_rating IS NOT NULL AND (need_help OR btrim(blockers) <> '')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_work_reports_help_resolved_by_users"), "work_reports", type_="foreignkey")
    op.drop_column("work_reports", "help_resolved_by")
    op.drop_column("work_reports", "help_resolved_at")
