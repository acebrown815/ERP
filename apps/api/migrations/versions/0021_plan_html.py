"""Weekly reports keep the plan as written in the editor (cleaned HTML), so it reopens the way it was typed

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-13 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Reports saved before: "" (the web app shows their plan lines, one per line).
    op.add_column("work_reports", sa.Column("plan_html", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("work_reports", "plan_html")
