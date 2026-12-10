"""The Watchlist's memory (reporting/models.py): every run is matched with the stored findings by key.

- a finding seen for the first time is stored, open, from today;
- one still there gets today's figures and severity; seen or snoozed ones come back open if they got worse, and
  snoozed ones also when the snooze runs out;
- one no longer there is resolved today. If it returns later it is a new row, so recurrences show in the history.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, ValidationFailed, field_error
from app.modules.audit import api as audit
from app.modules.reporting.models import WatchlistFinding

SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}
SYNC_LOCK = 7_401_731  # one sync at a time (advisory lock key)
HISTORY_LIMIT = 500


class Cause(BaseModel):
    cause: str
    evidence: str
    likelihood: Literal["likely", "possible"]


class Explanation(BaseModel):
    """The AI's reading of a finding (explain.py), as last asked for."""

    summary: str
    likely_causes: list[Cause]
    next_steps: list[str]
    questions: list[str]
    urgency: Literal["act_now", "this_week", "watch"]
    model: str
    explained_at: datetime
    prompt_version: str | None = None  # explain.PROMPT_VERSION when it was made (none before versions were kept)


def stored(row: WatchlistFinding) -> Explanation | None:
    if not row.explanation or row.explained_at is None:
        return None
    return Explanation(**row.explanation, model=row.explain_model or "", explained_at=row.explained_at)


def finding_key(kind: str, code: str, subject_id: uuid.UUID | None, subject: str) -> str:
    return f"{kind}:{code}:{subject_id or subject.lower()}"[:300]


@dataclass
class Current:
    """A finding as stored, for the page: what someone did about it and how often it happened before."""

    row: WatchlistFinding
    earlier: int  # resolved rows with the same key: times it happened before

    @property
    def hidden(self) -> bool:
        return self.row.status != "open"


async def sync(session: AsyncSession, flags: list[Any], today: date) -> dict[str, Current]:
    """Match this run's flags (reporting.watchlist.Flag) with the stored findings; returns them by key."""
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": SYNC_LOCK})
    stored = {
        r.key: r
        for r in (
            await session.execute(select(WatchlistFinding).where(WatchlistFinding.resolved_on.is_(None)))
        ).scalars()
    }
    present: dict[str, WatchlistFinding] = {}
    for f in flags:
        key = finding_key(f.kind, f.code, f.subject_id, f.subject)
        # Two of the same kind for one subject: keep the more serious.
        if key in present and SEVERITY_RANK[f.severity] >= SEVERITY_RANK[present[key].severity]:
            continue
        row = stored.get(key) or present.get(key)
        if row is None:
            row = WatchlistFinding(key=key, first_seen=today, status="open")
            session.add(row)
        elif SEVERITY_RANK[f.severity] < SEVERITY_RANK.get(row.severity, 9) and row.status != "open":
            row.status, row.snoozed_until = "open", None  # it got worse: back to needing attention
        if row.status == "snoozed" and row.snoozed_until is not None and row.snoozed_until <= today:
            row.status, row.snoozed_until = "open", None
        row.kind, row.code, row.severity = f.kind, f.code, f.severity
        row.subject_id, row.subject, row.title, row.detail = f.subject_id, f.subject, f.title, f.detail
        row.employee_id = getattr(f, "employee_id", None)
        row.usual, row.now, row.href, row.last_seen = f.usual, f.now, f.href, today
        present[key] = row
    for key, row in stored.items():
        if key not in present:
            row.resolved_on = today
    await session.flush()
    earlier = await _earlier_counts(session, list(present))
    return {k: Current(row, earlier.get(k, 0)) for k, row in present.items()}


async def _earlier_counts(session: AsyncSession, keys: list[str]) -> dict[str, int]:
    if not keys:
        return {}
    rows = await session.execute(
        text(
            "SELECT key, count(*) FROM watchlist_findings"
            " WHERE key = ANY(:keys) AND resolved_on IS NOT NULL GROUP BY key"
        ),
        {"keys": keys},
    )
    return {k: n for k, n in rows.all()}


Action = Literal["seen", "snooze", "reopen"]


async def act(
    session: AsyncSession,
    *,
    finding_id: uuid.UUID,
    action: Action,
    days: int | None,
    note: str | None,
    actor_id: uuid.UUID,
    today: date,
) -> WatchlistFinding:
    """Mark a current finding seen (with an optional note), snooze it for some days, or open it again."""
    row = await session.get(WatchlistFinding, finding_id)
    if row is None or row.resolved_on is not None:
        raise NotFound("Finding not found, or it has already gone away")
    before = {"status": row.status, "snoozed_until": row.snoozed_until, "note": row.note}
    if action == "snooze":
        if not days or not 1 <= days <= 365:
            raise ValidationFailed("Snooze for 1 to 365 days", errors=[field_error("days", "Between 1 and 365")])
        row.status, row.snoozed_until = "snoozed", today + timedelta(days=days)
    elif action == "seen":
        row.status, row.snoozed_until = "seen", None
    else:
        row.status, row.snoozed_until = "open", None
    if note is not None:
        row.note = note.strip() or None
    row.acted_by, row.acted_at = actor_id, datetime.now(UTC)
    await session.flush()
    await audit.record(
        session,
        actor_id=actor_id,
        action=f"watchlist.{action}",
        entity_type="watchlist_finding",
        entity_id=row.id,
        before=before,
        after={"status": row.status, "snoozed_until": row.snoozed_until, "note": row.note, "subject": row.subject},
    )
    return row


async def history(session: AsyncSession, *, subject_id: uuid.UUID | None = None) -> list[WatchlistFinding]:
    """Every finding, newest first; for one subject when given."""
    stmt = select(WatchlistFinding).order_by(WatchlistFinding.last_seen.desc(), WatchlistFinding.first_seen.desc())
    if subject_id is not None:
        stmt = stmt.where(WatchlistFinding.subject_id == subject_id)
    return list((await session.execute(stmt.limit(HISTORY_LIMIT))).scalars())


async def current(session: AsyncSession, *, code: str) -> list[WatchlistFinding]:
    """Findings of one kind that are still there."""
    stmt = select(WatchlistFinding).where(WatchlistFinding.code == code, WatchlistFinding.resolved_on.is_(None))
    return list((await session.execute(stmt)).scalars())


async def to_notify(session: AsyncSession) -> list[WatchlistFinding]:
    """Serious current findings nobody has been told about yet, and not set aside."""
    stmt = select(WatchlistFinding).where(
        WatchlistFinding.resolved_on.is_(None),
        WatchlistFinding.severity == "high",
        WatchlistFinding.status == "open",
        WatchlistFinding.notified_at.is_(None),
    )
    return list((await session.execute(stmt.order_by(WatchlistFinding.subject))).scalars())
