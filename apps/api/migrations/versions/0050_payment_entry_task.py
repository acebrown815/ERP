"""A payment's task (optional): which of its project's tasks the money is for

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-08 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0050"
down_revision: str | None = "0049"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("payment_entries", sa.Column("task_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_payment_entries_task_id_tasks"), "payment_entries", "tasks", ["task_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_payment_entries_task", "payment_entries", ["task_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_payment_entries_task", table_name="payment_entries")
    op.drop_constraint(op.f("fk_payment_entries_task_id_tasks"), "payment_entries", type_="foreignkey")
    op.drop_column("payment_entries", "task_id")
