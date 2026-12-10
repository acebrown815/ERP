"""Department managers over time, and group targets: who managed each department from when to when (the department
share of an open salary period is split by those dates, so a manager replaced or leaving keeps what they earned),
and each department's revenue and contribution target per salary period, from a date on.

Today's managers get a term from their own start date, so open periods are worked out as before.

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-10 22:00:00
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "0057"
down_revision: str | None = "0056"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _authored(table: str) -> list[sa.Column[Any] | sa.ForeignKeyConstraint]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f(f"fk_{table}_created_by_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name=op.f(f"fk_{table}_updated_by_users"), ondelete="RESTRICT"
        ),
    ]


def _fk(table: str, column: str, target: str, ondelete: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        [column], [f"{target}.id"], name=op.f(f"fk_{table}_{column}_{target}"), ondelete=ondelete
    )


def upgrade() -> None:
    op.create_table(
        "department_manager_terms",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column("manager_employee_id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        *_authored("department_manager_terms"),
        _fk("department_manager_terms", "department_id", "departments", "CASCADE"),
        _fk("department_manager_terms", "manager_employee_id", "employees", "RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_department_manager_terms")),
        sa.CheckConstraint(
            "end_date IS NULL OR end_date >= start_date", name=op.f("ck_department_manager_terms_dates_ordered")
        ),
    )
    op.create_index(
        "ix_department_manager_terms_department", "department_manager_terms", ["department_id", "start_date"]
    )
    op.create_index("ix_department_manager_terms_manager", "department_manager_terms", ["manager_employee_id"])
    op.execute(
        """
        INSERT INTO department_manager_terms (id, department_id, manager_employee_id, start_date)
        SELECT gen_random_uuid(), d.id, d.manager_employee_id, e.start_date
        FROM departments d JOIN employees e ON e.id = d.manager_employee_id
        """
    )
    op.create_table(
        "department_targets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("revenue", sa.Numeric(18, 4), nullable=True),
        sa.Column("contribution", sa.Numeric(18, 4), nullable=True),
        *_authored("department_targets"),
        _fk("department_targets", "department_id", "departments", "CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_department_targets")),
    )
    op.create_index(
        "uq_department_targets_department_from", "department_targets", ["department_id", "effective_from"], unique=True
    )


def downgrade() -> None:
    op.drop_table("department_targets")
    op.drop_table("department_manager_terms")
