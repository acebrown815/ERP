"""Developer search (GitHub): people's GitHub tokens, search runs, the developers found (with an email) and the users
checked without one.

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-24 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")
TZ = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "github_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("token_encrypted", sa.Text(), nullable=False),
        sa.Column("hint", sa.String(8), nullable=False),
        sa.Column("github_login", sa.String(100), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("limited_until", TZ, nullable=True),
        sa.Column("expires_at", TZ, nullable=True),
        sa.Column("last_used_at", TZ, nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("created_at", TZ, server_default=NOW, nullable=False),
        sa.Column("updated_at", TZ, server_default=NOW, nullable=False),
        sa.CheckConstraint("status IN ('ok', 'invalid')", name=op.f("ck_github_tokens_status_valid")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_github_tokens_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_github_tokens")),
    )
    op.create_index("ix_github_tokens_user", "github_tokens", ["user_id"])

    op.create_table(
        "dev_search_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("locations", postgresql.JSONB(), nullable=False),
        sa.Column("keywords", postgresql.JSONB(), nullable=False),
        sa.Column("location_index", sa.Integer(), nullable=False),
        sa.Column("keyword_index", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("queue", postgresql.JSONB(), nullable=False),
        sa.Column("queue_location", sa.String(200), nullable=False),
        sa.Column("queue_keyword", sa.String(200), nullable=False),
        sa.Column("searches_done", sa.Integer(), nullable=False),
        sa.Column("checked", sa.Integer(), nullable=False),
        sa.Column("saved", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("note", sa.String(300), nullable=True),
        sa.Column("resume_at", TZ, nullable=True),
        sa.Column("last_activity_at", TZ, nullable=True),
        sa.Column("finished_at", TZ, nullable=True),
        sa.Column("created_at", TZ, server_default=NOW, nullable=False),
        sa.Column("updated_at", TZ, server_default=NOW, nullable=False),
        sa.CheckConstraint(
            "status IN ('running', 'paused', 'stopped', 'done')", name=op.f("ck_dev_search_runs_status_valid")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_dev_search_runs_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dev_search_runs")),
    )
    op.create_index("ix_dev_search_runs_user", "dev_search_runs", ["user_id"])
    op.create_index("ix_dev_search_runs_status", "dev_search_runs", ["status"])

    op.create_table(
        "dev_candidates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("login", sa.String(100), nullable=False),
        sa.Column("github_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(300), nullable=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("location", sa.String(300), nullable=True),
        sa.Column("company", sa.String(300), nullable=True),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("blog", sa.String(500), nullable=True),
        sa.Column("twitter", sa.String(100), nullable=True),
        sa.Column("hireable", sa.Boolean(), nullable=True),
        sa.Column("public_repos", sa.Integer(), nullable=False),
        sa.Column("followers", sa.Integer(), nullable=False),
        sa.Column("profile_url", sa.String(500), nullable=False),
        sa.Column("found_location", sa.String(200), nullable=False),
        sa.Column("found_keyword", sa.String(200), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("found_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", TZ, server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["dev_search_runs.id"],
            name=op.f("fk_dev_candidates_run_id_dev_search_runs"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["found_by"], ["users.id"], name=op.f("fk_dev_candidates_found_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dev_candidates")),
    )
    op.create_index("uq_dev_candidates_login", "dev_candidates", [sa.text("lower(login)")], unique=True)
    op.create_index("ix_dev_candidates_run", "dev_candidates", ["run_id"])
    op.create_index("ix_dev_candidates_found_by", "dev_candidates", ["found_by"])

    op.create_table(
        "dev_checked_logins",
        sa.Column("login", sa.String(100), nullable=False),
        sa.Column("checked_at", TZ, nullable=False),
        sa.PrimaryKeyConstraint("login", name=op.f("pk_dev_checked_logins")),
    )


def downgrade() -> None:
    op.drop_table("dev_checked_logins")
    op.drop_table("dev_candidates")
    op.drop_table("dev_search_runs")
    op.drop_table("github_tokens")
