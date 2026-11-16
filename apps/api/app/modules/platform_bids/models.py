"""Bids on every platform: Upwork, AI-training platforms like micro1, and the job boards.

Job-board applications stay in the bids Google Sheet (the bidding module reads them; they show here as the
"Job boards" platform). Bids on other platforms are stored here, from one of two sources:
  - app: entered in the form or uploaded as CSV, and changed in the app;
  - sheet: a tab of the bids sheet assigned to a platform (BidSheetTab). The sheet is their source: each refresh of
    the sheet brings them up to date, and the app shows them read-only.
Everyone signed in reads the platform bids, to compare platforms; people change their own.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, SmallInteger, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Authored, Base, UUIDPk

PLATFORM_KINDS = ("freelance", "ai_training", "job_board", "other")
JOB_BOARDS = "job_boards"  # the system platform the bids sheet's job-board applications are shown under
SOURCES = ("app", "sheet")
BID_KINDS = ("proposal", "application", "assessment")
RATE_TYPES = ("fixed", "hourly", "none")
# In the order a bid moves through them; the last four end it.
STATUSES = ("submitted", "viewed", "replied", "interview", "offer", "hired", "declined", "withdrawn", "no_response")


class BidPlatform(UUIDPk, Authored, Base):
    __tablename__ = "bid_platforms"
    __table_args__ = (
        CheckConstraint(f"kind IN {PLATFORM_KINDS}", name="kind_valid"),
        Index("uq_bid_platforms_name_lower", text("lower(name)"), unique=True),
    )

    name: Mapped[str] = mapped_column(String(80))
    system_key: Mapped[str | None] = mapped_column(String(30), unique=True)  # "job_boards"; can't be removed
    kind: Mapped[str] = mapped_column(String(20), default="freelance")
    website: Mapped[str | None] = mapped_column(String(200))
    uses_connects: Mapped[bool] = mapped_column(default=False, server_default=text("false"))  # Upwork's bid credits
    is_active: Mapped[bool] = mapped_column(default=True, server_default=text("true"))
    position: Mapped[int] = mapped_column(SmallInteger, default=100, server_default=text("100"))
    version: Mapped[int] = mapped_column(default=1)


class PlatformBid(UUIDPk, Authored, Base):
    __tablename__ = "platform_bids"
    __table_args__ = (
        CheckConstraint(f"kind IN {BID_KINDS}", name="kind_valid"),
        CheckConstraint(f"rate_type IN {RATE_TYPES}", name="rate_type_valid"),
        CheckConstraint(f"status IN {STATUSES}", name="status_valid"),
        CheckConstraint("amount IS NULL OR amount >= 0", name="amount_positive"),
        CheckConstraint("connects IS NULL OR connects >= 0", name="connects_positive"),
        CheckConstraint(f"source IN {SOURCES}", name="source_valid"),
        CheckConstraint("(source = 'sheet') = (sheet_tab IS NOT NULL)", name="sheet_tab_iff_sheet"),
        Index("ix_platform_bids_date", "bid_date"),
        Index("ix_platform_bids_sheet_tab", "sheet_tab"),
        Index("ix_platform_bids_employee_date", "employee_id", "bid_date"),
        Index("ix_platform_bids_platform_date", "platform_id", "bid_date"),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"))
    platform_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bid_platforms.id", ondelete="RESTRICT"))
    account: Mapped[str | None] = mapped_column(String(120))  # which of their profiles or accounts
    bid_date: Mapped[date]
    kind: Mapped[str] = mapped_column(String(20), default="proposal")
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[str | None] = mapped_column(String(1000))
    client: Mapped[str | None] = mapped_column(String(200))
    rate_type: Mapped[str] = mapped_column(String(10), default="fixed")
    amount: Mapped[Decimal | None]
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    connects: Mapped[int | None] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(String(20), default="submitted")
    status_at: Mapped[datetime] = mapped_column(server_default=func.now())  # when the status last changed
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"))
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(10), default="app", server_default="app")
    sheet_tab: Mapped[str | None] = mapped_column(String(200))  # the tab's key, for bids from the bids sheet
    version: Mapped[int] = mapped_column(default=1)


class PlatformBidEvent(UUIDPk, Base):
    """Each status a bid reached, and when: how far bids get, and how long it takes."""

    __tablename__ = "platform_bid_events"
    __table_args__ = (Index("ix_platform_bid_events_bid", "bid_id", "at"),)

    bid_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("platform_bids.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(20))
    at: Mapped[datetime] = mapped_column(server_default=func.now())
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class BidSheetTab(UUIDPk, Authored, Base):
    """A tab of the bids sheet assigned to a platform (Settings → Bidding Sheets). Its rows use the platform columns
    (importer.COLUMNS) and become that platform's bids, owned by whoever has the tab as a bidding profile name.
    Tabs not listed here are job-board applications, read by the bidding module."""

    __tablename__ = "platform_bid_sheet_tabs"

    tab_key: Mapped[str] = mapped_column(String(200), unique=True)  # bidding name_key of the tab name
    tab_name: Mapped[str] = mapped_column(String(200))
    platform_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bid_platforms.id", ondelete="RESTRICT"))
    last_synced_at: Mapped[datetime | None]
    last_result: Mapped[str | None] = mapped_column(String(500))
