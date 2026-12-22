"""Expense categories can be left out of salary ("Not in salary"): tagged expenses and shares of split expenses
remember their payment's expense category, so salary can skip the flagged ones. Office Expenses and Base Receipt
start flagged.

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-22 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0060"
down_revision: str | None = "0059"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("employee_expenses", sa.Column("category_id", sa.Uuid(), nullable=True))
    op.add_column("revenue_allocations", sa.Column("category_id", sa.Uuid(), nullable=True))
    # A submitted payment's category no longer changes: copy it once.
    op.execute(
        "UPDATE employee_expenses e SET category_id = p.category_id FROM payment_entries p WHERE p.id = e.payment_entry_id"
    )
    op.execute(
        "UPDATE revenue_allocations a SET category_id = p.category_id FROM payment_entries p "
        "WHERE p.id = a.payment_entry_id AND a.kind = 'expense'"
    )
    op.execute(
        "UPDATE categories SET config = config || '{\"not_in_salary\": true}'::jsonb "
        "WHERE group_key = 'expense_category' AND (system_key = 'office' OR name = 'Base Receipt')"
    )


def downgrade() -> None:
    op.execute("UPDATE categories SET config = config - 'not_in_salary' WHERE group_key = 'expense_category'")
    op.drop_column("revenue_allocations", "category_id")
    op.drop_column("employee_expenses", "category_id")
