"""Weekly reports become a duty given by role: work_reports.submit ("Write a weekly report every week"). The Project
Manager role gets it; the Employee role doesn't, so employees with only that role stop being reminded and flagged.

Revision ID: 0039
Revises: 0038
Create Date: 2026-11-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission, scope) "
            "SELECT id, 'work_reports.submit', 'own' FROM roles WHERE key = 'project_manager' ON CONFLICT DO NOTHING"
        )
    )


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE permission = 'work_reports.submit'")
