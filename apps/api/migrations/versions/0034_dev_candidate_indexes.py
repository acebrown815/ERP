"""Indexes for the developer list's sorts and filters (newest, followers, repos, skill, searched location), which
holds thousands of developers.

Revision ID: 0034
Revises: 0033
Create Date: 2026-11-24
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDEXES = {
    "ix_dev_candidates_created": "created_at",
    "ix_dev_candidates_followers": "followers",
    "ix_dev_candidates_repos": "public_repos",
    "ix_dev_candidates_found_keyword": "found_keyword",
    "ix_dev_candidates_found_location": "found_location",
}


def upgrade() -> None:
    for name, column in INDEXES.items():
        op.create_index(name, "dev_candidates", [column])


def downgrade() -> None:
    for name in INDEXES:
        op.drop_index(name, table_name="dev_candidates")
