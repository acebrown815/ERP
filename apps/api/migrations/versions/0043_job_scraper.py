"""job scraper: its settings, runs, the jobs it saved and the companies whose job board is gone

Revision ID: 0043
Revises: 0042
Create Date: 2026-11-27 14:51:33.194026
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:

    op.create_table(
        "job_scrape_dead_companies",
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("slug", sa.String(length=300), nullable=False),
        sa.Column("found_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("platform", "slug", name=op.f("pk_job_scrape_dead_companies")),
    )
    op.create_table(
        "job_scrape_runs",
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("trigger", sa.String(length=10), nullable=False),
        sa.Column("started_by", sa.Uuid(), nullable=True),
        sa.Column("platforms", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("max_companies", sa.Integer(), nullable=True),
        sa.Column("write_sheet", sa.Boolean(), nullable=False),
        sa.Column("stop_requested", sa.Boolean(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("progress", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("tabs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("proxies", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("resume", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("log", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'done', 'failed', 'stopped')", name=op.f("ck_job_scrape_runs_status_valid")
        ),
        sa.CheckConstraint("trigger IN ('manual', 'schedule')", name=op.f("ck_job_scrape_runs_trigger_valid")),
        sa.ForeignKeyConstraint(
            ["started_by"], ["users.id"], name=op.f("fk_job_scrape_runs_started_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_scrape_runs")),
    )
    op.create_index("ix_job_scrape_runs_status", "job_scrape_runs", ["status"], unique=False)
    op.create_table(
        "job_scrape_settings",
        sa.Column("singleton", sa.Boolean(), nullable=False),
        sa.Column("scheduled", sa.Boolean(), nullable=False),
        sa.Column("every_hours", sa.Integer(), nullable=False),
        sa.Column("platforms", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("max_companies", sa.Integer(), nullable=True),
        sa.Column("write_sheet", sa.Boolean(), nullable=False),
        sa.Column("use_direct", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("every_hours BETWEEN 1 AND 168", name=op.f("ck_job_scrape_settings_every_hours_range")),
        sa.CheckConstraint("singleton", name=op.f("ck_job_scrape_settings_singleton_true")),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name=op.f("fk_job_scrape_settings_updated_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_job_scrape_settings")),
        sa.UniqueConstraint("singleton", name=op.f("uq_job_scrape_settings_singleton")),
    )
    op.create_table(
        "scraped_jobs",
        sa.Column("tab", sa.String(length=100), nullable=False),
        sa.Column("key", sa.String(length=1000), nullable=False),
        sa.Column("identity", sa.String(length=600), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("company", sa.String(length=300), nullable=False),
        sa.Column("location", sa.String(length=300), nullable=False),
        sa.Column("country", sa.String(length=10), nullable=False),
        sa.Column("remote", sa.Boolean(), nullable=False),
        sa.Column("skill_level", sa.String(length=20), nullable=False),
        sa.Column("salary", sa.String(length=50), nullable=False),
        sa.Column("ats", sa.String(length=30), nullable=False),
        sa.Column("is_recruiter", sa.Boolean(), nullable=False),
        sa.Column("posted_at", sa.Date(), nullable=True),
        sa.Column("first_seen", sa.Date(), nullable=False),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["job_scrape_runs.id"], name=op.f("fk_scraped_jobs_run_id_job_scrape_runs"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scraped_jobs")),
    )
    op.create_index("ix_scraped_jobs_first_seen", "scraped_jobs", ["first_seen"], unique=False)
    op.create_index("uq_scraped_jobs_tab_key", "scraped_jobs", ["tab", "key"], unique=True)


def downgrade() -> None:

    op.drop_index("uq_scraped_jobs_tab_key", table_name="scraped_jobs")
    op.drop_index("ix_scraped_jobs_first_seen", table_name="scraped_jobs")
    op.drop_table("scraped_jobs")
    op.drop_table("job_scrape_settings")
    op.drop_index("ix_job_scrape_runs_status", table_name="job_scrape_runs")
    op.drop_table("job_scrape_runs")
    op.drop_table("job_scrape_dead_companies")
