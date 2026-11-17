"""audit.read gets an "own" scope: employees see the audit log of what they did, changes to their own records, and
their hired managers' work on their projects. Given to the Employee and Project Manager roles.

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-17 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES = ("employee", "project_manager")


def upgrade() -> None:
    for role in ROLES:
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission, scope) "
                "SELECT id, 'audit.read', 'own' FROM roles WHERE key = :r ON CONFLICT DO NOTHING"
            ).bindparams(r=role)
        )


def downgrade() -> None:
    op.execute(
        "DELETE FROM role_permissions WHERE permission = 'audit.read' AND scope = 'own'"
        " AND role_id IN (SELECT id FROM roles WHERE key IN ('employee', 'project_manager'))"
    )
