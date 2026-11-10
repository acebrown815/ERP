"""What the Watchlist found, remembered: when each finding was first and last seen, when it went away, and what
someone did about it (seen with a note, or snoozed). A finding that comes back after resolving is a new row, so the
history shows how often something recurs."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk

FINDING_STATUSES = ("open", "seen", "snoozed")


class WatchlistFinding(UUIDPk, Timestamps, Base):
    __tablename__ = "watchlist_findings"
    __table_args__ = (
        CheckConstraint(f"status IN {FINDING_STATUSES}", name="status_valid"),
        # One unresolved row per finding; resolved ones are history.
        Index("uq_watchlist_findings_current", "key", unique=True, postgresql_where=text("resolved_on IS NULL")),
        Index("ix_watchlist_findings_subject", "subject_id"),
    )

    key: Mapped[str] = mapped_column(String(300))  # kind:code:subject, stable across runs
    kind: Mapped[str] = mapped_column(String(20))
    code: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(10))
    subject_id: Mapped[uuid.UUID | None]
    subject: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[str] = mapped_column(Text)
    usual: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    now: Mapped[Decimal | None] = mapped_column(Numeric(20, 4))
    href: Mapped[str] = mapped_column(String(500))
    first_seen: Mapped[date]
    last_seen: Mapped[date]
    resolved_on: Mapped[date | None]
    status: Mapped[str] = mapped_column(String(10), default="open")
    snoozed_until: Mapped[date | None]
    note: Mapped[str | None] = mapped_column(Text)
    acted_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    acted_at: Mapped[datetime | None]
    notified_at: Mapped[datetime | None]
