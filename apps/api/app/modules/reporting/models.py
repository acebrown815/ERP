"""What the Watchlist found, remembered: when each finding was first and last seen, when it went away, and what
someone did about it (seen with a note, or snoozed). A finding that comes back after resolving is a new row, so the
history shows how often something recurs.

The weekly Company Brief and the Group Briefs (brief.py) are kept here too: one per week each, made by the worker on
Monday or on demand."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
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
    # Whose work it is about, for possible unrecorded income (subject_id is then a made-up pair id): a department
    # manager's Watchlist and notifications follow it (watchlist.Group).
    employee_id: Mapped[uuid.UUID | None]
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
    # The AI's reading of it (explain.py): likely causes and next steps, as last asked for.
    explanation: Mapped[dict[str, Any] | None]
    explained_at: Mapped[datetime | None]
    explain_model: Mapped[str | None] = mapped_column(String(100))


class CompanyBrief(UUIDPk, Base):
    """The weekly Company Brief (brief.py): the company's money, customers, forecast, bids, Watchlist and weekly
    reports read by the AI. One per week (its Monday); made again on demand. `facts` is what the AI read, kept so an
    admin can check the brief against it. Made in the background: `status` running, then ready or failed."""

    __tablename__ = "company_briefs"
    __table_args__ = (
        # One company brief per week, and one Group Brief per week for each department manager.
        Index("uq_company_briefs_company_week", "week_start", unique=True, postgresql_where=text("manager_id IS NULL")),
        Index(
            "uq_company_briefs_group_week",
            "week_start",
            "manager_id",
            unique=True,
            postgresql_where=text("manager_id IS NOT NULL"),
        ),
    )

    week_start: Mapped[date]
    # The department manager (employee) whose Group Brief this is; None for the Company Brief.
    manager_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(10), default="running")
    content: Mapped[dict[str, Any] | None]
    facts: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(100), default="")
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    generated_at: Mapped[datetime | None]
    notified_at: Mapped[datetime | None]


class AskQuestion(UUIDPk, Base):
    """A question someone asked the ERP (ask.py) and the AI's answer, worked out in the background from the same report
    functions the pages use, with that person's permissions. Follow-ups share the first question's `conversation_id`.
    Private: only the person who asked sees them."""

    __tablename__ = "ask_questions"
    __table_args__ = (Index("ix_ask_questions_user", "user_id", "created_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    conversation_id: Mapped[uuid.UUID]
    question: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="running")  # running, ready, failed
    answer: Mapped[str | None] = mapped_column(Text)
    calls: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)  # the lookups it made: [{tool, args, ok}]
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(20))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    answered_at: Mapped[datetime | None]
