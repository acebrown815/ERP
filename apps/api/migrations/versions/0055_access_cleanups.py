"""Access cleanups: Watchlist findings remember the employee whose work they are about; "restricted access" becomes a
setting of each employment type (on for Contractor and Freelancer, as the code had it); the Hired Manager role, which
granted nothing (a hire's access comes from their employee record), is removed

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-10 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0055"
down_revision: str | None = "0054"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("watchlist_findings", sa.Column("employee_id", sa.Uuid(), nullable=True))
    op.execute(
        """
        UPDATE categories SET config = config || '{"restricted_access": true}'::jsonb
        WHERE group_key = 'employment_type' AND system_key IN ('contractor', 'freelancer')
          AND NOT (config ? 'restricted_access')
        """
    )
    op.execute("DELETE FROM user_roles WHERE role_id IN (SELECT id FROM roles WHERE key = 'hired_manager')")
    op.execute("DELETE FROM role_permissions WHERE role_id IN (SELECT id FROM roles WHERE key = 'hired_manager')")
    op.execute("DELETE FROM roles WHERE key = 'hired_manager'")


def downgrade() -> None:
    op.execute(
        """
        INSERT INTO roles (id, key, name, description, is_system, grants_all)
        VALUES (gen_random_uuid(), 'hired_manager', 'Hired Manager',
                'Label only: access comes from the linked employee being marked as a hired manager.', true, false)
        """
    )
    op.execute("UPDATE categories SET config = config - 'restricted_access' WHERE group_key = 'employment_type'")
    op.drop_column("watchlist_findings", "employee_id")
