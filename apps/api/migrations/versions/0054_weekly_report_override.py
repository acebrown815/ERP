"""Weekly report per person: as their role says (role), required, or not required (exempt), set on the employee record

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-10 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0054"
down_revision: str | None = "0053"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("employees", sa.Column("weekly_report", sa.String(length=16), nullable=False, server_default="role"))
    op.create_check_constraint(
        op.f("ck_employees_weekly_report_valid"), "employees", "weekly_report IN ('role', 'required', 'exempt')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_employees_weekly_report_valid"), "employees", type_="check")
    op.drop_column("employees", "weekly_report")
