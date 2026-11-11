"""reports.my_performance: employees see their own performance report; given to the Employee and Project Manager roles

Revision ID: 0019
Revises: 0018
Create Date: 2026-11-10 18:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # New installs get it from rbac/defaults.py; existing roles get it here. Administrators can take it away
    # (or give it to other roles) under Settings → Roles.
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission, scope)
        SELECT id, 'reports.my_performance', 'own' FROM roles WHERE key IN ('employee', 'project_manager')
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE permission = 'reports.my_performance'")
