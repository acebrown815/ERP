"""Developer search: finding GitHub developers by location and skill (a port of the AI-Collaboration GitHub User
Collector Apps Script; see collector.py).

- GithubToken: a person's GitHub tokens (encrypted). Every search uses any of them (a random working one per
  request); only the owner checks or removes one.
- GithubProxy: proxies GitHub requests can go through; at most one active, switched by administrators.
- DevSearchRun: one search, its conditions and its place in them, worked through by the background worker.
- ContactOutKey: the company's ContactOut API key (encrypted), set by an administrator (contactout.py).
- DevCandidate: a developer found with an email: on GitHub (a public profile or commit email, once per account) or
  through ContactOut (source "contactout": once per LinkedIn profile, the email revealed on request), or uploaded
  from a CSV file (importer.py: "contactout" for a ContactOut export, otherwise "csv").
- DevCheckedLogin: users looked up who showed no email, so searches never look them up again.
- DevCandidateMark: each person's status for a developer (seen, contacted, replied, not a fit), shared.
- SheetWebhook: a person's Google Sheets (their Apps Script web app URL) to export developers to; private.
- DevSheetExport / DevCandidateExport: developers sent to a sheet, and which ones went where.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, Computed, ForeignKey, Index, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPk

TOKEN_STATUSES = ("ok", "invalid")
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
# Built with || and coalesce (immutable), not concat_ws (stable), as a stored generated column requires.
SEARCH_TEXT = "lower(" + " || ' ' || ".join(f"coalesce({c}, '')" for c in SEARCH_COLUMNS) + ")"
RUN_STATUSES = ("running", "paused", "stopped", "done")
# A person's mark on a developer, in the order outreach goes.
MARK_STATUSES = ("seen", "contacted", "replied", "not_fit")
EXPORT_STATUSES = ("queued", "running", "done", "failed")


class GithubToken(UUIDPk, Timestamps, Base):
    __tablename__ = "github_tokens"
    __table_args__ = (
        CheckConstraint(f"status IN {TOKEN_STATUSES}", name="status_valid"),
        Index("ix_github_tokens_user", "user_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(80))
    token_encrypted: Mapped[str] = mapped_column(Text)  # app/core/secrets.py; never returned by the API
    hint: Mapped[str] = mapped_column(String(8))  # last 4 characters, to recognise it
    github_login: Mapped[str | None] = mapped_column(String(100))  # the account it belongs to
    status: Mapped[str] = mapped_column(String(10), default="ok")  # invalid: GitHub refused it (revoked/expired)
    limited_until: Mapped[datetime | None]  # out of its rate limit until then; used again after
    expires_at: Mapped[datetime | None]  # as GitHub reports it; None: no expiry date (or not known yet)
    last_used_at: Mapped[datetime | None]
    last_error: Mapped[str | None] = mapped_column(String(300))
    # The proxy its requests go through, so GitHub always sees the account at one address; given out and changed by
    # proxies.exit_for() (none yet: given one at its next request; no proxies saved: direct).
    proxy_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("github_proxies.id", ondelete="SET NULL"))
    proxy_since: Mapped[datetime | None]
    proxy_note: Mapped[str | None] = mapped_column(String(300))  # why it last moved to another proxy


class GithubProxy(UUIDPk, Timestamps, Base):
    """A proxy GitHub requests can go through. Each token is given one (GithubToken.proxy_id); none saved: direct.
    The address is kept encrypted (it holds the password) and only host:port is ever shown."""

    __tablename__ = "github_proxies"

    label: Mapped[str] = mapped_column(String(80))
    url_encrypted: Mapped[str] = mapped_column(Text)  # app/core/secrets.py; never returned by the API
    address: Mapped[str] = mapped_column(String(300))  # scheme://host:port, no username or password
    added_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_checked_at: Mapped[datetime | None]
    last_ok: Mapped[bool | None]
    last_ip: Mapped[str | None] = mapped_column(String(64))  # the address GitHub sees, from the last check
    last_error: Mapped[str | None] = mapped_column(String(300))
    # Not given to tokens until then, after problems (it couldn't carry requests, or GitHub refused its address);
    # each rest in a row is longer. A check that works ends it.
    resting_until: Mapped[datetime | None]
    rests_in_a_row: Mapped[int] = mapped_column(default=0, server_default="0")


class GithubProxyStat(Base):
    """How GitHub answered the requests sent through a proxy, per hour: to tell when its address is limited or
    refused often (Sourcing -> Keys & Proxies)."""

    __tablename__ = "github_proxy_stats"

    proxy_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("github_proxies.id", ondelete="CASCADE"), primary_key=True)
    hour: Mapped[datetime] = mapped_column(primary_key=True)  # the start of the hour (UTC)
    requests: Mapped[int] = mapped_column(default=0)
    limited: Mapped[int] = mapped_column(default=0)  # GitHub's rate limits (primary or secondary)
    blocked: Mapped[int] = mapped_column(default=0)  # GitHub refused the address (HTTP 451, or 403 without a limit)
    failed: Mapped[int] = mapped_column(default=0)  # the proxy itself: unreachable, login refused (expired), ...


class DevSearchRun(UUIDPk, Timestamps, Base):
    __tablename__ = "dev_search_runs"
    __table_args__ = (
        CheckConstraint(f"status IN {RUN_STATUSES}", name="status_valid"),
        Index("ix_dev_search_runs_user", "user_id"),
        Index("ix_dev_search_runs_status", "status"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    locations: Mapped[list[str]] = mapped_column(JSONB)
    keywords: Mapped[list[str]] = mapped_column(JSONB)
    # Its place: which location and keyword, the next search page, and the users of the last page still to check.
    location_index: Mapped[int] = mapped_column(default=0)
    keyword_index: Mapped[int] = mapped_column(default=0)
    page: Mapped[int] = mapped_column(default=1)
    queue: Mapped[list[str]] = mapped_column(JSONB, default=list)
    queue_location: Mapped[str] = mapped_column(String(200), default="")
    queue_keyword: Mapped[str] = mapped_column(String(200), default="")
    searches_done: Mapped[int] = mapped_column(default=0)  # location and keyword pairs finished
    checked: Mapped[int] = mapped_column(default=0)  # users looked at
    saved: Mapped[int] = mapped_column(default=0)  # new developers saved (each has an email)
    status: Mapped[str] = mapped_column(String(10), default="running")
    note: Mapped[str | None] = mapped_column(String(300))  # why it is paused, or what went wrong
    resume_at: Mapped[datetime | None]  # paused: tried again then
    last_activity_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    # What happened, newest last: [{at, level: info|warn|error, text, count, detail}] (service._log), for the
    # Searches page. Capped (service.RUN_LOG_KEEP).
    log: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")


class ContactOutKey(UUIDPk, Timestamps, Base):
    """The company's ContactOut API key: one, used by everyone's ContactOut searches. Administrators set it."""

    __tablename__ = "contactout_keys"

    singleton: Mapped[bool] = mapped_column(default=True, unique=True)
    key_encrypted: Mapped[str] = mapped_column(Text)  # app/core/secrets.py; never returned by the API
    hint: Mapped[str] = mapped_column(String(8))  # last 4 characters, to recognise it
    updated_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


# csv: uploaded from a file (importer.py), e.g. one exported from ContactOut's own site but not marked as such.
CANDIDATE_SOURCES = ("github", "contactout", "csv")


class DevCandidate(UUIDPk, Base):
    __tablename__ = "dev_candidates"
    __table_args__ = (
        Index("uq_dev_candidates_login", func.lower("login"), unique=True),
        Index("uq_dev_candidates_linkedin", func.lower("linkedin_url"), unique=True),
        Index("ix_dev_candidates_source", "source"),
        Index("ix_dev_candidates_run", "run_id"),
        Index("ix_dev_candidates_found_by", "found_by"),
        # The developer list's sorts and filters (migration 0034).
        Index("ix_dev_candidates_created", "created_at"),
        Index("ix_dev_candidates_followers", "followers"),
        Index("ix_dev_candidates_repos", "public_repos"),
        Index("ix_dev_candidates_found_keyword", "found_keyword"),
        Index("ix_dev_candidates_found_location", "found_location"),
        # The search box: every word "anywhere in" search_text, served by a trigram index (migration 0045).
        Index(
            "ix_dev_candidates_search",
            "search_text",
            postgresql_using="gin",
            postgresql_ops={"search_text": "gin_trgm_ops"},
        ),
        Index("ix_dev_candidates_name_sort", text("lower(coalesce(name, login))"), "id"),  # the Name sort
    )

    source: Mapped[str] = mapped_column(String(20), default="github", server_default="github")
    login: Mapped[str | None] = mapped_column(String(100))  # GitHub only
    linkedin_url: Mapped[str | None] = mapped_column(String(500))  # ContactOut only: who they are there
    title: Mapped[str | None] = mapped_column(String(300))  # their job title (ContactOut)
    github_id: Mapped[int | None]
    name: Mapped[str | None] = mapped_column(String(300))
    email: Mapped[str] = mapped_column(String(320))
    email_commit_url: Mapped[str | None] = mapped_column(String(500))  # null for profile emails
    location: Mapped[str | None] = mapped_column(String(300))
    company: Mapped[str | None] = mapped_column(String(300))
    bio: Mapped[str | None] = mapped_column(Text)
    blog: Mapped[str | None] = mapped_column(String(500))
    twitter: Mapped[str | None] = mapped_column(String(100))
    hireable: Mapped[bool | None]
    public_repos: Mapped[int] = mapped_column(default=0)
    followers: Mapped[int] = mapped_column(default=0)
    profile_url: Mapped[str] = mapped_column(String(500))
    found_location: Mapped[str] = mapped_column(String(200))
    found_keyword: Mapped[str] = mapped_column(String(200))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dev_search_runs.id", ondelete="SET NULL"))
    found_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # What the search box looks in, lower case: kept up to date by the database itself.
    search_text: Mapped[str | None] = mapped_column(Text, Computed(SEARCH_TEXT, persisted=True))

    @property
    def email_source(self) -> str:
        """profile: public on their GitHub profile; commit: from a public commit; contactout: revealed there (or
        uploaded from a ContactOut export); csv: uploaded from another file."""
        if self.source in ("contactout", "csv"):
            return self.source
        return "commit" if self.email_commit_url else "profile"


class DevCandidateMark(Base):
    """Where one person is with one developer (seen, contacted, ...). Everyone sees everyone's marks; each person
    sets only their own. No row: that person hasn't marked them."""

    __tablename__ = "dev_candidate_marks"
    __table_args__ = (
        CheckConstraint(f"status IN {MARK_STATUSES}", name="status_valid"),
        # "Not marked by me" / "contacted by me" across thousands of developers.
        Index("ix_dev_candidate_marks_user", "user_id", "status", "candidate_id"),
        Index("ix_dev_candidate_marks_status", "status", "candidate_id"),
    )

    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dev_candidates.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(12))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SheetWebhook(UUIDPk, Timestamps, Base):
    """A person's Google Sheet to export developers to: the sheet's Apps Script web app (its /exec URL). Only its
    owner sees, uses or changes it."""

    __tablename__ = "sheet_webhooks"
    __table_args__ = (Index("ix_sheet_webhooks_user", "user_id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(80))
    url: Mapped[str] = mapped_column(String(300))
    secret_encrypted: Mapped[str | None] = mapped_column(Text)  # the script's IMPORT_SECRET; never returned
    last_used_at: Mapped[datetime | None]
    last_result: Mapped[str | None] = mapped_column(String(200))  # e.g. "120 added, 5 already in the sheet"
    last_error: Mapped[str | None] = mapped_column(String(300))


class DevSheetExport(UUIDPk, Timestamps, Base):
    """Developers sent to a sheet, in batches by the background worker."""

    __tablename__ = "dev_sheet_exports"
    __table_args__ = (
        CheckConstraint(f"status IN {EXPORT_STATUSES}", name="status_valid"),
        Index("ix_dev_sheet_exports_user", "user_id", "created_at"),
        Index("ix_dev_sheet_exports_status", "status"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    webhook_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("sheet_webhooks.id", ondelete="SET NULL"))
    webhook_label: Mapped[str] = mapped_column(String(80))  # kept when the webhook is removed
    candidate_ids: Mapped[list[str]] = mapped_column(JSONB)
    sent: Mapped[int] = mapped_column(default=0)  # of candidate_ids, how many were sent (they go in order)
    added: Mapped[int] = mapped_column(default=0)  # new rows in the sheet
    skipped: Mapped[int] = mapped_column(default=0)  # already in the sheet (or no valid email)
    status: Mapped[str] = mapped_column(String(10), default="queued")
    attempts: Mapped[int] = mapped_column(default=0)  # failures in a row of the current batch
    next_try_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(String(300))
    finished_at: Mapped[datetime | None]


class DevCandidateExport(Base):
    """A developer sent to a sheet (by that export): shown on the list, and filtered on."""

    __tablename__ = "dev_candidate_exports"
    __table_args__ = (Index("ix_dev_candidate_exports_candidate", "candidate_id"),)

    export_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dev_sheet_exports.id", ondelete="CASCADE"), primary_key=True
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dev_candidates.id", ondelete="CASCADE"), primary_key=True
    )
    exported_at: Mapped[datetime] = mapped_column(server_default=func.now())


class DevCheckedLogin(Base):
    """A GitHub user looked up with no usable profile or commit email (or no profile any more).

    Searches skip them from then on, like the developers saved.
    """

    __tablename__ = "dev_checked_logins"

    login: Mapped[str] = mapped_column(String(100), primary_key=True)  # lower case
    checked_at: Mapped[datetime]
