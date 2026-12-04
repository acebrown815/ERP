"""Tasks picked under a project on a weekly report (optional)

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-04 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0049"
down_revision: str | None = "0048"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "work_report_tasks",
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["report_id", "project_id"],
            ["work_report_projects.report_id", "work_report_projects.project_id"],
            name=op.f("fk_work_report_tasks_report_id_work_report_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], name=op.f("fk_work_report_tasks_task_id_tasks"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("report_id", "task_id", name=op.f("pk_work_report_tasks")),
    )
    op.create_index("ix_work_report_tasks_task", "work_report_tasks", ["task_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_work_report_tasks_task", table_name="work_report_tasks")
    op.drop_table("work_report_tasks")
