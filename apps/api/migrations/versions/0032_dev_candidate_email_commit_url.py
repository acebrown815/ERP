"""Store the source commit URL for a developer candidate's email.

Revision ID: 0032
Revises: 0031
Create Date: 2026-11-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Also works if the standalone SQL was already applied.
    op.execute("ALTER TABLE dev_candidates ADD COLUMN IF NOT EXISTS email_commit_url VARCHAR(500)")


def downgrade() -> None:
    op.drop_column("dev_candidates", "email_commit_url")
