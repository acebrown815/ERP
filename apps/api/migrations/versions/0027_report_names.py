"""Names in weekly reports: a project's other names ("also known as": the customer's clients, products, ticket keys),
and names someone said aren't clients. Both teach the "possible unrecorded income" checks (work_reports/mentions.py)

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-17 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("aliases", sa.String(length=1000), nullable=True))
    op.create_table(
        "work_report_not_clients",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name_key", sa.String(length=200), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_work_report_not_clients_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_report_not_clients")),
        sa.UniqueConstraint("name_key", name=op.f("uq_work_report_not_clients_name_key")),
    )


def downgrade() -> None:
    op.drop_table("work_report_not_clients")
    op.drop_column("projects", "aliases")
