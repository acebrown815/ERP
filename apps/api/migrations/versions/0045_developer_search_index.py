"""developer list: a lower-case search column with a trigram index, and an index for the Name sort

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-02 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0045"
down_revision: str | None = "0044"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEARCH_COLUMNS = (
    "login",
    "name",
    "title",
    "email",
    "location",
    "company",
    "bio",
    "blog",
    "found_keyword",
    "found_location",
)
SEARCH_TEXT = "lower(" + " || ' ' || ".join(f"coalesce({c}, '')" for c in SEARCH_COLUMNS) + ")"


def upgrade() -> None:
    # Trusted since PostgreSQL 13: the database owner may add it; the postgres images ship it.
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.add_column(
        "dev_candidates", sa.Column("search_text", sa.Text(), sa.Computed(SEARCH_TEXT, persisted=True), nullable=True)
    )
    op.create_index(
        "ix_dev_candidates_search",
        "dev_candidates",
        ["search_text"],
        postgresql_using="gin",
        postgresql_ops={"search_text": "gin_trgm_ops"},
    )
    op.create_index("ix_dev_candidates_name_sort", "dev_candidates", [sa.text("lower(coalesce(name, login))"), "id"])
    # Adding the column rewrote the table: fresh statistics now, or the planner picks slow plans (a Name sort went
    # from 55 ms to 2 s on 300,000 developers) until autovacuum gets round to it.
    op.execute("ANALYZE dev_candidates")


def downgrade() -> None:
    op.drop_index("ix_dev_candidates_name_sort", table_name="dev_candidates")
    op.drop_index("ix_dev_candidates_search", table_name="dev_candidates")
    op.drop_column("dev_candidates", "search_text")
    # pg_trgm is left installed: other things may use it.
