"""GitHub developer search for every employee: the Employee and Project Manager roles get dev_search.use (own
searches), and the developers found are shared between everyone who has it.

Revision ID: 0033
Revises: 0032
Create Date: 2026-11-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ROLES = ("employee", "project_manager")


def upgrade() -> None:
    for role in ROLES:
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission, scope) "
                "SELECT id, 'dev_search.use', 'own' FROM roles WHERE key = :r ON CONFLICT DO NOTHING"
            ).bindparams(r=role)
        )


def downgrade() -> None:
    op.execute(
        "DELETE FROM role_permissions WHERE permission = 'dev_search.use' AND scope = 'own'"
        " AND role_id IN (SELECT id FROM roles WHERE key IN ('employee', 'project_manager'))"
    )
