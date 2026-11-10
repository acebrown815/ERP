"""weekly work reports; employees report to a manager

Revision ID: 0018
Revises: 0017
Create Date: 2026-11-10 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _authored() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    ]


def upgrade() -> None:
    op.add_column("employees", sa.Column("reports_to_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_employees_reports_to_id_employees"),
        "employees",
        "employees",
        ["reports_to_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        op.f("ck_employees_not_own_manager"), "employees", "reports_to_id IS NULL OR reports_to_id <> id"
    )
    op.create_index("ix_employees_reports_to", "employees", ["reports_to_id"])

    op.create_table(
        "work_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("done", sa.Text(), nullable=False),
        sa.Column("blockers", sa.Text(), nullable=False),
        sa.Column("need_help", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("week_rating", sa.SmallInteger(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("late", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("manager_rating", sa.SmallInteger(), nullable=True),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        *_authored(),
        sa.CheckConstraint("status IN ('draft', 'submitted')", name=op.f("ck_work_reports_status_valid")),
        sa.CheckConstraint("extract(isodow from week_start) = 1", name=op.f("ck_work_reports_week_starts_monday")),
        sa.CheckConstraint(
            "week_rating IS NULL OR week_rating BETWEEN 1 AND 5", name=op.f("ck_work_reports_week_rating_range")
        ),
        sa.CheckConstraint(
            "manager_rating IS NULL OR manager_rating BETWEEN 1 AND 5",
            name=op.f("ck_work_reports_manager_rating_range"),
        ),
        sa.ForeignKeyConstraint(
            ["employee_id"], ["employees.id"], name=op.f("fk_work_reports_employee_id_employees"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"], ["users.id"], name=op.f("fk_work_reports_reviewed_by_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_work_reports_created_by_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name=op.f("fk_work_reports_updated_by_users"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_reports")),
    )
    op.create_index("uq_work_reports_employee_week", "work_reports", ["employee_id", "week_start"], unique=True)
    op.create_index("ix_work_reports_week", "work_reports", ["week_start"])

    op.create_table(
        "work_report_projects",
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("share", sa.SmallInteger(), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.CheckConstraint(
            "status IN ('on_track', 'at_risk', 'blocked')", name=op.f("ck_work_report_projects_status_valid")
        ),
        sa.CheckConstraint(
            "share IS NULL OR share BETWEEN 0 AND 100", name=op.f("ck_work_report_projects_share_range")
        ),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["work_reports.id"],
            name=op.f("fk_work_report_projects_report_id_work_reports"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_work_report_projects_project_id_projects"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("report_id", "project_id", name=op.f("pk_work_report_projects")),
    )
    op.create_index("ix_work_report_projects_project", "work_report_projects", ["project_id"])

    op.create_table(
        "work_report_plans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.SmallInteger(), nullable=False),
        sa.Column("text", sa.String(length=500), nullable=False),
        sa.Column("outcome", sa.String(length=10), nullable=True),
        sa.CheckConstraint(
            "outcome IS NULL OR outcome IN ('done', 'partly', 'not_done')",
            name=op.f("ck_work_report_plans_outcome_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["work_reports.id"],
            name=op.f("fk_work_report_plans_report_id_work_reports"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_report_plans")),
    )
    op.create_index("ix_work_report_plans_report", "work_report_plans", ["report_id", "position"])

    op.create_table(
        "work_report_comments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("report_id", sa.Uuid(), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["work_reports.id"],
            name=op.f("fk_work_report_comments_report_id_work_reports"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["author_id"], ["users.id"], name=op.f("fk_work_report_comments_author_id_users"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_report_comments")),
    )
    op.create_index("ix_work_report_comments_report", "work_report_comments", ["report_id", "created_at"])

    op.create_table(
        "work_daily_notes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("text", sa.String(length=1000), nullable=False),
        *_authored(),
        sa.ForeignKeyConstraint(
            ["employee_id"],
            ["employees.id"],
            name=op.f("fk_work_daily_notes_employee_id_employees"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_daily_notes")),
    )
    op.create_index("uq_work_daily_notes_employee_day", "work_daily_notes", ["employee_id", "day"], unique=True)


def downgrade() -> None:
    op.drop_table("work_daily_notes")
    op.drop_table("work_report_comments")
    op.drop_table("work_report_plans")
    op.drop_table("work_report_projects")
    op.drop_table("work_reports")
    op.drop_index("ix_employees_reports_to", table_name="employees")
    op.drop_constraint(op.f("ck_employees_not_own_manager"), "employees", type_="check")
    op.drop_constraint(op.f("fk_employees_reports_to_id_employees"), "employees", type_="foreignkey")
    op.drop_column("employees", "reports_to_id")
