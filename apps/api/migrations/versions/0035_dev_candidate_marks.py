"""Each person's status for a developer found (seen, contacted, replied, not a fit), shared with everyone.

Revision ID: 0035
Revises: 0034
Create Date: 2026-11-24
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dev_candidate_marks",
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('seen', 'contacted', 'replied', 'not_fit')", name=op.f("ck_dev_candidate_marks_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"],
            ["dev_candidates.id"],
            name=op.f("fk_dev_candidate_marks_candidate_id_dev_candidates"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_dev_candidate_marks_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("candidate_id", "user_id", name=op.f("pk_dev_candidate_marks")),
    )
    op.create_index("ix_dev_candidate_marks_user", "dev_candidate_marks", ["user_id", "status", "candidate_id"])
    op.create_index("ix_dev_candidate_marks_status", "dev_candidate_marks", ["status", "candidate_id"])


def downgrade() -> None:
    op.drop_table("dev_candidate_marks")
