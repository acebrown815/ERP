"""Weekly work reports: what an employee did, on which projects, what they plan next, and their manager's review.

A report covers one week (Monday to Sunday) and is due on Friday evening, company time. The plan lines of one week
are marked done / partly / not done in the next week's report, which gives the plan-completion measure.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Index, SmallInteger, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Authored, Base, Timestamps, UUIDPk

REPORT_STATUSES = ("draft", "submitted")
PROJECT_STATUSES = ("on_track", "at_risk", "blocked")
PLAN_OUTCOMES = ("done", "partly", "not_done")


class WorkReport(UUIDPk, Authored, Base):
    __tablename__ = "work_reports"
    __table_args__ = (
        CheckConstraint(f"status IN {REPORT_STATUSES}", name="status_valid"),
        CheckConstraint("extract(isodow from week_start) = 1", name="week_starts_monday"),
        CheckConstraint("week_rating IS NULL OR week_rating BETWEEN 1 AND 5", name="week_rating_range"),
        CheckConstraint("manager_rating IS NULL OR manager_rating BETWEEN 1 AND 5", name="manager_rating_range"),
        Index("uq_work_reports_employee_week", "employee_id", "week_start", unique=True),
        Index("ix_work_reports_week", "week_start"),
    )

    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"))
    week_start: Mapped[date]
    status: Mapped[str] = mapped_column(String(10), default="draft")
    done: Mapped[str] = mapped_column(Text, default="")
    # The plan as written in the editor (cleaned HTML), so it reopens as it was; WorkReportPlan holds its items.
    plan_html: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Which plan_html the plan items were read from by AI (a hash), so it's read again only when it changes;
    # "x:<hash>" when AI couldn't read it (tried again on the next save). None: items are the plan's lines.
    plan_items_hash: Mapped[str | None] = mapped_column(String(70))
    blockers: Mapped[str] = mapped_column(Text, default="")
    need_help: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    # Their blockers / help request, marked resolved by a reviewer (None: still open, or nothing was raised).
    help_resolved_at: Mapped[datetime | None]
    help_resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    week_rating: Mapped[int | None] = mapped_column(SmallInteger)  # how the week went, their own view
    submitted_at: Mapped[datetime | None]
    late: Mapped[bool] = mapped_column(default=False, server_default=text("false"))  # submitted after the deadline
    manager_rating: Mapped[int | None] = mapped_column(SmallInteger)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewed_at: Mapped[datetime | None]
    version: Mapped[int] = mapped_column(default=1)


class WorkReportProject(Base):
    """A project worked on that week: its state, and a rough share of the week's time."""

    __tablename__ = "work_report_projects"
    __table_args__ = (
        CheckConstraint(f"status IN {PROJECT_STATUSES}", name="status_valid"),
        CheckConstraint("share IS NULL OR share BETWEEN 0 AND 100", name="share_range"),
        Index("ix_work_report_projects_project", "project_id"),
    )

    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_reports.id", ondelete="CASCADE"), primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"), primary_key=True)
    status: Mapped[str] = mapped_column(String(10), default="on_track")
    share: Mapped[int | None] = mapped_column(SmallInteger)  # percent of the week
    note: Mapped[str | None] = mapped_column(String(500))


class WorkReportTask(Base):
    """A task of a project on the report, picked as worked on that week (optional)."""

    __tablename__ = "work_report_tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["report_id", "project_id"],
            ["work_report_projects.report_id", "work_report_projects.project_id"],
            ondelete="CASCADE",
        ),
        Index("ix_work_report_tasks_task", "task_id"),
    )

    report_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True)
    project_id: Mapped[uuid.UUID]


class WorkReportPlan(UUIDPk, Base):
    """One line of "what I plan next week". `outcome` is filled in the following week's report."""

    __tablename__ = "work_report_plans"
    __table_args__ = (
        CheckConstraint(f"outcome IS NULL OR outcome IN {PLAN_OUTCOMES}", name="outcome_valid"),
        Index("ix_work_report_plans_report", "report_id", "position"),
    )

    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_reports.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(SmallInteger)
    text: Mapped[str] = mapped_column(String(2000))  # inline rich text (app/core/rich_text.py: clean_inline)
    outcome: Mapped[str | None] = mapped_column(String(10))


class WorkReportComment(UUIDPk, Base):
    __tablename__ = "work_report_comments"
    __table_args__ = (Index("ix_work_report_comments_report", "report_id", "created_at"),)

    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_reports.id", ondelete="CASCADE"))
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DailyNote(UUIDPk, Timestamps, Base):
    """An optional one-line "today" note; the week's notes are shown while writing the weekly report."""

    __tablename__ = "work_daily_notes"
    __table_args__ = (Index("uq_work_daily_notes_employee_day", "employee_id", "day", unique=True),)

    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"))
    day: Mapped[date]
    text: Mapped[str] = mapped_column(String(1000))


class WorkReportMention(Base):
    """Who a submitted report says the work was for (mentions.py): the customers and projects its text names, read by
    AI, and clients it names that aren't in the app. For the Watchlist's "possible unrecorded income" checks. Read
    again only when the report's text changes (input_hash)."""

    __tablename__ = "work_report_mentions"

    report_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_reports.id", ondelete="CASCADE"), primary_key=True)
    input_hash: Mapped[str] = mapped_column(String(64))
    # {"mentions": [{"kind": "customer" | "project" | "unknown", "id": str | None, "name": str, "quote": str}]}
    content: Mapped[dict[str, Any]]
    model: Mapped[str] = mapped_column(String(100))
    read_at: Mapped[datetime] = mapped_column(server_default=func.now())


class NotClientName(UUIDPk, Base):
    """A name weekly reports mention that someone (on the Watchlist) said isn't a client: a person, a platform, a
    partner. Never flagged as "work for someone who isn't a customer" again, and the AI is told."""

    __tablename__ = "work_report_not_clients"

    name_key: Mapped[str] = mapped_column(String(200), unique=True)  # app/core/names.key
    name: Mapped[str] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class WorkReportInsight(UUIDPk, Base):
    """An AI summary of one person's recent weekly reports (insights.py): what's still open, what to focus on, how they
    prioritise, risks. Kept until their reports change (input_hash), so viewing it again costs nothing."""

    __tablename__ = "work_report_insights"

    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="CASCADE"), unique=True)
    input_hash: Mapped[str] = mapped_column(String(64))  # of the reports it was made from
    content: Mapped[dict[str, Any]]
    model: Mapped[str] = mapped_column(String(100))
    generated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CompanyInsight(UUIDPk, Base):
    """An AI analysis of everyone's weekly reports for one period (company.py): is the company moving forward, what
    stalled, projects at risk, recurring blockers, who needs attention. One per period and department ("8:all",
    "8:<department id>"), kept until the reports change (input_hash). Made in the background: `status` running,
    then ready or failed."""

    __tablename__ = "work_report_company_insights"

    scope_key: Mapped[str] = mapped_column(String(60), unique=True)
    status: Mapped[str] = mapped_column(String(10), default="running")
    input_hash: Mapped[str] = mapped_column(String(64), default="")  # of the reports it was made from
    content: Mapped[dict[str, Any] | None]
    model: Mapped[str] = mapped_column(String(100), default="")
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    generated_at: Mapped[datetime | None]
