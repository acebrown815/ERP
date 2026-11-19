"""The Employee role sees no parties or projects: its party, project and project-task grants are removed (including
ones an administrator added). The Project Manager role views and edits every party; its projects stay scoped to
the projects they're on.

Revision ID: 0029
Revises: 0028
Create Date: 2026-11-18 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REMOVED = ("parties.read", "parties.manage", "projects.read", "projects.manage", "projects.create_own", "tasks.manage")
PM_PARTIES = ("parties.read", "parties.manage")
OLD_DESCRIPTION = "Own profile, tasks, calendar, revenue and salary (read-only)."
NEW_DESCRIPTION = "Own profile, calendar, revenue and salary (read-only). No parties or projects."


def upgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM role_permissions WHERE permission = ANY(:p)"
            " AND role_id IN (SELECT id FROM roles WHERE key = 'employee')"
        ).bindparams(p=list(REMOVED))
    )
    op.execute(
        sa.text("UPDATE roles SET description = :new WHERE key = 'employee' AND description = :old").bindparams(
            new=NEW_DESCRIPTION, old=OLD_DESCRIPTION
        )
    )
    for permission in PM_PARTIES:
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission, scope) "
                "SELECT id, :p, 'all' FROM roles WHERE key = 'project_manager' "
                "ON CONFLICT (role_id, permission) DO UPDATE SET scope = 'all'"
            ).bindparams(p=permission)
        )


def downgrade() -> None:
    op.execute(
        "DELETE FROM role_permissions WHERE permission = 'parties.manage'"
        " AND role_id IN (SELECT id FROM roles WHERE key = 'project_manager')"
    )
    op.execute(
        "UPDATE role_permissions SET scope = 'project' WHERE permission = 'parties.read'"
        " AND role_id IN (SELECT id FROM roles WHERE key = 'project_manager')"
    )
    # Back to the shipped defaults (an administrator's own additions are not restored).
    for permission, scope in (("projects.read", "project"), ("projects.create_own", "own")):
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission, scope) "
                "SELECT id, :p, :s FROM roles WHERE key = 'employee' ON CONFLICT DO NOTHING"
            ).bindparams(p=permission, s=scope)
        )
    op.execute(
        sa.text("UPDATE roles SET description = :old WHERE key = 'employee' AND description = :new").bindparams(
            new=NEW_DESCRIPTION, old=OLD_DESCRIPTION
        )
    )
