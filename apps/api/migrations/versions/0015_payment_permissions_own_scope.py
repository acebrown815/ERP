"""payments.create, .submit and .cancel can be granted for own records; payments.record_own is gone

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-09 18:00:00.000000

A role that had payments.record_own (recording and submitting one's own receipts and expenses) gets the same through
the three permissions with the Own records scope, plus cancelling and amending them. Roles with them already keep
what they had.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission, scope)
        SELECT role_id, p.permission, 'own'
        FROM role_permissions
        CROSS JOIN (VALUES ('payments.create'), ('payments.submit'), ('payments.cancel')) AS p(permission)
        WHERE role_permissions.permission = 'payments.record_own'
        ON CONFLICT DO NOTHING
        """
    )
    op.execute("DELETE FROM role_permissions WHERE permission = 'payments.record_own'")


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE permission LIKE 'payments.%' AND scope = 'own'")
