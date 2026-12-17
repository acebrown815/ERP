"""The job scraper (Bidding -> Job scraper): its settings, each run, and the jobs it found.

Jobs are kept per tab ("US - Software", ...), like the Google Sheet they're also written to; the same job can be in
more than one tab (a plain "Remote" job goes to every region). Bidding -> Jobs reads them from here.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk

RUN_STATUSES = ("queued", "running", "done", "failed", "stopped")
TRIGGERS = ("manual", "schedule")


class JobScrapeSettings(UUIDPk, Timestamps, Base):
    """Single row. Missing: the defaults (service.DEFAULTS)."""

    __tablename__ = "job_scrape_settings"
    __table_args__ = (
        CheckConstraint("singleton", name="singleton_true"),
        CheckConstraint("every_hours BETWEEN 1 AND 168", name="every_hours_range"),
    )

    singleton: Mapped[bool] = mapped_column(default=True, unique=True)
    scheduled: Mapped[bool] = mapped_column(default=False)  # a run every_hours after the last one started
    every_hours: Mapped[int] = mapped_column(default=24)
    platforms: Mapped[list[str]] = mapped_column(JSONB)
    max_companies: Mapped[int | None]  # per platform, for a quick test run; None: all
    write_sheet: Mapped[bool] = mapped_column(default=True)  # to the job-list sheet (Bidding -> Bidding Sheets) too
    use_direct: Mapped[bool] = mapped_column(default=False)  # the server's own address too, next to the proxies
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    version: Mapped[int] = mapped_column(default=1)


class JobScrapeRun(UUIDPk, Timestamps, Base):
    __tablename__ = "job_scrape_runs"
    __table_args__ = (
        CheckConstraint(f"status IN {RUN_STATUSES}", name="status_valid"),
        CheckConstraint(f"trigger IN {TRIGGERS}", name="trigger_valid"),
        Index("ix_job_scrape_runs_status", "status"),
    )

    status: Mapped[str] = mapped_column(String(10), default="queued")
    trigger: Mapped[str] = mapped_column(String(10), default="manual")
    started_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    platforms: Mapped[list[str]] = mapped_column(JSONB)
    max_companies: Mapped[int | None]
    write_sheet: Mapped[bool] = mapped_column(default=True)
    stop_requested: Mapped[bool] = mapped_column(default=False)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    heartbeat_at: Mapped[datetime | None]  # the scraper process says it's still on it
    # {platform: {companies, checked, active, jobs, errors, newly_dead, skipped_dead, done}}
    progress: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # {tab: {matched, saved, sheet, sheet_rows_before, sheet_removed, imported}}
    tabs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # [{id, label, requests, blocked, failed, resting_for}]
    proxies: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # What happened, newest last: [{at, level: info|warn|error, text, count, detail}] (service.log), capped.
    # Companies already checked, by platform: carried over from the scrape a restart interrupted (a deploy),
    # and skipped, so a long crawl goes on where it was rather than starting over.
    resume: Mapped[dict[str, list[str]]] = mapped_column(JSONB, default=dict)
    log: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    error: Mapped[str | None] = mapped_column(Text)


class ScrapedJob(UUIDPk, Base):
    __tablename__ = "scraped_jobs"
    __table_args__ = (
        Index("uq_scraped_jobs_tab_key", "tab", "key", unique=True),
        Index("ix_scraped_jobs_first_seen", "first_seen"),
    )

    tab: Mapped[str] = mapped_column(String(100))
    key: Mapped[str] = mapped_column(String(1000))  # the job's link, or a stable id (Workday, Paylocity)
    identity: Mapped[str] = mapped_column(String(600))  # company + title, normalized (engine.filters.job_identity)
    title: Mapped[str] = mapped_column(String(500))
    company: Mapped[str] = mapped_column(String(300))
    location: Mapped[str] = mapped_column(String(300), default="")
    country: Mapped[str] = mapped_column(String(10), default="")
    remote: Mapped[bool] = mapped_column(default=False)
    skill_level: Mapped[str] = mapped_column(String(20), default="")
    salary: Mapped[str] = mapped_column(String(50), default="")
    ats: Mapped[str] = mapped_column(String(30), default="")
    is_recruiter: Mapped[bool] = mapped_column(default=False)
    posted_at: Mapped[date | None]
    first_seen: Mapped[date]
    url: Mapped[str] = mapped_column(String(2000))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("job_scrape_runs.id", ondelete="SET NULL"))


class DeadCompany(Base):
    """A company whose job board is gone (HTTP 404 / 410): skipped by the runs of the next 12 hours, then checked again
    (service.RECHECK_DEAD_AFTER). Cleared from Bidding -> Job scraper to check them all with the next run."""

    __tablename__ = "job_scrape_dead_companies"

    platform: Mapped[str] = mapped_column(String(20), primary_key=True)
    slug: Mapped[str] = mapped_column(String(300), primary_key=True)
    found_at: Mapped[datetime]


class ProxySite(Base):
    """What a site thinks of a saved proxy, kept from run to run (engine/net.py): when it last worked there, and
    until when it's frozen there after the site refused it (Cloudflare in front of Workday refuses most datacenter
    addresses). A frozen proxy is skipped for that site only, and unfrozen by itself when the time is up."""

    __tablename__ = "job_scrape_proxy_sites"

    proxy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("github_proxies.id", ondelete="CASCADE"), primary_key=True)
    site: Mapped[str] = mapped_column(String(100), primary_key=True)  # its domain, e.g. myworkdayjobs.com
    worked_at: Mapped[datetime | None]
    frozen_until: Mapped[datetime | None]
