"""Platform bids: proposals and applications on Upwork, micro1 and other platforms, with the list of platforms, and
tabs of the bids sheet assigned to a platform

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-16 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.schema import SchemaItem

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# New installs get these from rbac/defaults.py; existing roles get them here.
GRANTS = [
    ("employee", "platform_bids.read", "all"),
    ("employee", "platform_bids.write", "own"),
    ("project_manager", "platform_bids.read", "all"),
    ("project_manager", "platform_bids.write", "own"),
    ("finance_manager", "platform_bids.read", "all"),
    ("supervisor", "platform_bids.read", "all"),
]


def _authored(table: str) -> list[SchemaItem]:
    return [
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f(f"fk_{table}_created_by_users"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name=op.f(f"fk_{table}_updated_by_users"), ondelete="RESTRICT"
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "bid_platforms",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("system_key", sa.String(length=30), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("website", sa.String(length=200), nullable=True),
        sa.Column("uses_connects", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("position", sa.SmallInteger(), server_default=sa.text("100"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        *_authored("bid_platforms"),
        sa.CheckConstraint(
            "kind IN ('freelance', 'ai_training', 'job_board', 'other')", name=op.f("ck_bid_platforms_kind_valid")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bid_platforms")),
        sa.UniqueConstraint("system_key", name=op.f("uq_bid_platforms_system_key")),
    )
    op.create_index("uq_bid_platforms_name_lower", "bid_platforms", [sa.text("lower(name)")], unique=True)

    op.create_table(
        "platform_bids",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("platform_id", sa.Uuid(), nullable=False),
        sa.Column("account", sa.String(length=120), nullable=True),
        sa.Column("bid_date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("url", sa.String(length=1000), nullable=True),
        sa.Column("client", sa.String(length=200), nullable=True),
        sa.Column("rate_type", sa.String(length=10), nullable=False),
        sa.Column("amount", sa.Numeric(20, 4), nullable=True),
        sa.Column("currency", sa.String(length=10), nullable=False),
        sa.Column("connects", sa.SmallInteger(), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("status_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("source", sa.String(length=10), server_default="app", nullable=False),
        sa.Column("sheet_tab", sa.String(length=200), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        *_authored("platform_bids"),
        sa.CheckConstraint(
            "kind IN ('proposal', 'application', 'assessment')", name=op.f("ck_platform_bids_kind_valid")
        ),
        sa.CheckConstraint("rate_type IN ('fixed', 'hourly', 'none')", name=op.f("ck_platform_bids_rate_type_valid")),
        sa.CheckConstraint(
            "status IN ('submitted', 'viewed', 'replied', 'interview', 'offer', 'hired', 'declined', 'withdrawn',"
            " 'no_response')",
            name=op.f("ck_platform_bids_status_valid"),
        ),
        sa.CheckConstraint("amount IS NULL OR amount >= 0", name=op.f("ck_platform_bids_amount_positive")),
        sa.CheckConstraint("connects IS NULL OR connects >= 0", name=op.f("ck_platform_bids_connects_positive")),
        sa.CheckConstraint("source IN ('app', 'sheet')", name=op.f("ck_platform_bids_source_valid")),
        sa.CheckConstraint(
            "(source = 'sheet') = (sheet_tab IS NOT NULL)", name=op.f("ck_platform_bids_sheet_tab_iff_sheet")
        ),
        sa.ForeignKeyConstraint(
            ["employee_id"], ["employees.id"], name=op.f("fk_platform_bids_employee_id_employees"), ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["platform_id"],
            ["bid_platforms.id"],
            name=op.f("fk_platform_bids_platform_id_bid_platforms"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name=op.f("fk_platform_bids_project_id_projects"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_platform_bids")),
    )
    op.create_index("ix_platform_bids_date", "platform_bids", ["bid_date"])
    op.create_index("ix_platform_bids_employee_date", "platform_bids", ["employee_id", "bid_date"])
    op.create_index("ix_platform_bids_platform_date", "platform_bids", ["platform_id", "bid_date"])
    op.create_index("ix_platform_bids_sheet_tab", "platform_bids", ["sheet_tab"])

    op.create_table(
        "platform_bid_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("bid_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["bid_id"],
            ["platform_bids.id"],
            name=op.f("fk_platform_bid_events_bid_id_platform_bids"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["users.id"], name=op.f("fk_platform_bid_events_actor_id_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_platform_bid_events")),
    )
    op.create_index("ix_platform_bid_events_bid", "platform_bid_events", ["bid_id", "at"])

    op.create_table(
        "platform_bid_sheet_tabs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tab_key", sa.String(length=200), nullable=False),
        sa.Column("tab_name", sa.String(length=200), nullable=False),
        sa.Column("platform_id", sa.Uuid(), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_result", sa.String(length=500), nullable=True),
        *_authored("platform_bid_sheet_tabs"),
        sa.ForeignKeyConstraint(
            ["platform_id"],
            ["bid_platforms.id"],
            name=op.f("fk_platform_bid_sheet_tabs_platform_id_bid_platforms"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_platform_bid_sheet_tabs")),
        sa.UniqueConstraint("tab_key", name=op.f("uq_platform_bid_sheet_tabs_tab_key")),
    )

    # The starting list of platforms is seeded by `seed` (platform_bids/service.py: seed), which every deploy runs.
    for role, permission, scope in GRANTS:
        op.execute(
            sa.text(
                "INSERT INTO role_permissions (role_id, permission, scope) "
                "SELECT id, :p, :s FROM roles WHERE key = :r ON CONFLICT DO NOTHING"
            ).bindparams(p=permission, s=scope, r=role)
        )


def downgrade() -> None:
    op.execute("DELETE FROM role_permissions WHERE permission LIKE 'platform_bids.%'")
    op.drop_table("platform_bid_sheet_tabs")
    op.drop_table("platform_bid_events")
    op.drop_table("platform_bids")
    op.drop_table("bid_platforms")
