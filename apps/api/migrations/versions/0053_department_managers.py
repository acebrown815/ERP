"""Department managers: nested departments, a manager and share formula each, and frozen department salary

See docs/department-managers-plan.md.

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-09 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0053"
down_revision: str | None = "0052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("departments", sa.Column("parent_id", sa.Uuid(), nullable=True))
    op.add_column("departments", sa.Column("manager_employee_id", sa.Uuid(), nullable=True))
    op.add_column("departments", sa.Column("share_formula_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_departments_parent_id_departments"),
        "departments",
        "departments",
        ["parent_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        op.f("fk_departments_manager_employee_id_employees"),
        "departments",
        "employees",
        ["manager_employee_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        op.f("fk_departments_share_formula_id_comp_formulas"),
        "departments",
        "comp_formulas",
        ["share_formula_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_check_constraint(
        op.f("ck_departments_not_own_parent"), "departments", "parent_id IS NULL OR parent_id <> id"
    )
    op.create_index("ix_departments_parent", "departments", ["parent_id"], unique=False)
    op.create_index("ix_departments_manager", "departments", ["manager_employee_id"], unique=False)

    op.add_column(
        "salary_statements",
        sa.Column("department_revenue", sa.Numeric(precision=20, scale=4), server_default="0", nullable=False),
    )
    op.add_column(
        "salary_statements",
        sa.Column("department_amount", sa.Numeric(precision=20, scale=4), server_default="0", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("salary_statements", "department_amount")
    op.drop_column("salary_statements", "department_revenue")
    op.drop_index("ix_departments_manager", table_name="departments")
    op.drop_index("ix_departments_parent", table_name="departments")
    op.drop_constraint(op.f("ck_departments_not_own_parent"), "departments", type_="check")
    op.drop_constraint(op.f("fk_departments_share_formula_id_comp_formulas"), "departments", type_="foreignkey")
    op.drop_constraint(op.f("fk_departments_manager_employee_id_employees"), "departments", type_="foreignkey")
    op.drop_constraint(op.f("fk_departments_parent_id_departments"), "departments", type_="foreignkey")
    op.drop_column("departments", "share_formula_id")
    op.drop_column("departments", "manager_employee_id")
    op.drop_column("departments", "parent_id")
