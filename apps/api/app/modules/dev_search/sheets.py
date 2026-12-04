"""Exporting developers to Google Sheets.

Each person adds their sheets as webhooks: the URL of the sheet's Apps Script web app (the doPost in
AI-Collaboration-Email_Invitation_Sender.gs, deployed as a Web app). An export sends the chosen developers to one of
them, in batches, from the background worker (export_once()): an Apps Script call can take half a minute, and a few
thousand developers take several calls. The script appends them to its "GitHub Users" tab, skipping emails it
already has, and answers how many it added.

Only script.google.com web app URLs are accepted: the server makes the request, so any other address could be used
to reach machines it shouldn't.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import secrets
from app.core.errors import NotFound, ValidationFailed, field_error
from app.modules.auth.api import CurrentUser, get_user
from app.modules.dev_search.audit_log import record
from app.modules.dev_search.models import (
    DevCandidate,
    DevCandidateExport,
    DevCandidateMark,
    DevSheetExport,
    SheetWebhook,
)

log = structlog.get_logger()

URL = re.compile(r"^https://script\.google\.com/(?:macros|a/macros/[A-Za-z0-9.-]+)/s/[A-Za-z0-9_-]{20,200}/exec$")
TARGET = "github"  # the script's "GitHub Users" tab; an older script without it would file them as Server Users
BATCH = 250  # developers per request (the script takes up to 500)
TIMEOUT_SECONDS = 90.0  # Apps Script answers slowly; it may run up to a few minutes
MAX_ATTEMPTS = 3  # a batch failing this many times in a row fails the export
RETRY_AFTER = timedelta(minutes=1)
MAX_EXPORT = 5000
ACTIVE = ("queued", "running")

transport: httpx.AsyncBaseTransport | None = None  # tests replace it with an httpx.MockTransport


# ---- talking to a sheet ---------------------------------------------------------------------------------------------


@dataclass
class SheetReply:
    ok: bool
    added: int = 0
    skipped: int = 0
    error: str = ""


def _unexpected(status: int) -> str:
    """Why Google answered with a page instead of the script's JSON, and what to change."""
    if status in (401, 403):
        return (
            "Google asks to sign in: in Apps Script, Deploy → Manage deployments → Edit, set Who has access to "
            "Anyone (not 'Anyone with a Google account'), choose New version, and Deploy"
        )
    if status == 404:
        return "Google doesn't know this web app: check the URL, or whether the deployment was archived"
    if status >= 500:
        return f"Google answered {status}: try again in a moment"
    return (
        "The sheet didn't answer as expected: check the URL is the web app's /exec URL, deployed with access for Anyone"
    )


async def _post(url: str, body: dict[str, Any]) -> SheetReply:
    """POSTs to the script. Its answer comes after a redirect (to script.googleusercontent.com), followed as GET."""
    try:
        async with httpx.AsyncClient(
            transport=transport, timeout=TIMEOUT_SECONDS, follow_redirects=True, max_redirects=3
        ) as client:
            res = await client.post(url, json=body)
    except httpx.HTTPError as e:
        return SheetReply(False, error=f"Couldn't reach the sheet: {type(e).__name__}")
    try:
        data = res.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return SheetReply(False, error=_unexpected(res.status_code))
    if not data.get("ok"):
        error = str(data.get("error") or "unknown error")
        if error == "unauthorized":
            error = "The sheet refused the secret: it must match IMPORT_SECRET in the script's properties"
        return SheetReply(False, error=f"The sheet said: {error}"[:300])
    if data.get("target") != TARGET:
        return SheetReply(
            False,
            error="The sheet's script is out of date (it would file them under Server Users): update its doPost",
        )
    return SheetReply(True, added=int(data.get("added") or 0), skipped=int(data.get("skipped") or 0))


def _plain(value: Any) -> Any:
    """Text a sheet won't run as a formula: GitHub users write their own name, company, bio and commit emails."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _row(c: DevCandidate, exported_by: str) -> dict[str, Any]:
    """One developer as the script takes it; the keys are the GitHub Users tab's column headings."""
    return {k: _plain(v) for k, v in _fields(c, exported_by).items()}


_COMMIT_REPO = re.compile(r"^(https://github\.com/[^/\s]+/[^/\s]+)/commit/")


def _repository(c: DevCandidate) -> str:
    """Where to look at their code: the repository of the commit their email came from, else their repositories."""
    if c.email_commit_url and (m := _COMMIT_REPO.match(c.email_commit_url)):
        return m.group(1)
    return f"https://github.com/{c.login}?tab=repositories" if c.login else ""


def _fields(c: DevCandidate, exported_by: str) -> dict[str, Any]:
    return {
        "username": c.login or "",
        "name": c.name or "",
        "email": c.email,
        "email_source": c.email_source,
        "commit_url": c.email_commit_url or "",
        "country": c.found_location,
        "keyword": c.found_keyword,
        "location": c.location or "",
        "company": c.company or "",
        "title": c.title or "",
        "linkedin": c.linkedin_url or "",
        "source": c.source,
        "profile": c.profile_url,
        "repository": _repository(c),
        "repos": c.public_repos,
        "followers": c.followers,
        "hireable": "" if c.hireable is None else ("yes" if c.hireable else "no"),
        "blog": c.blog or "",
        "exported_by": exported_by,
    }


def _body(hook: SheetWebhook, users: list[dict[str, Any]]) -> dict[str, Any]:
    body: dict[str, Any] = {"target": TARGET, "users": users}
    if hook.secret_encrypted:
        body["secret"] = secrets.decrypt(hook.secret_encrypted)
    return body


# ---- webhooks -------------------------------------------------------------------------------------------------------


def _check_url(url: str) -> str:
    url = url.strip()
    if not URL.match(url):
        raise ValidationFailed(
            "Not an Apps Script web app URL",
            errors=[field_error("url", "Paste the web app URL: https://script.google.com/macros/s/…/exec")],
        )
    return url


async def webhooks_of(session: AsyncSession, user_id: uuid.UUID) -> list[SheetWebhook]:
    rows = await session.execute(
        select(SheetWebhook).where(SheetWebhook.user_id == user_id).order_by(SheetWebhook.created_at, SheetWebhook.id)
    )
    return list(rows.scalars())


@dataclass(frozen=True)
class Totals:
    """All a sheet's exports so far (running ones too, as far as they got)."""

    exports: int = 0
    added: int = 0  # new rows in the sheet
    skipped: int = 0  # already in the sheet (or no valid email)


async def totals(session: AsyncSession, webhook_ids: list[uuid.UUID]) -> dict[uuid.UUID, Totals]:
    if not webhook_ids:
        return {}
    rows = await session.execute(
        select(
            DevSheetExport.webhook_id,
            func.count(),
            func.coalesce(func.sum(DevSheetExport.added), 0),
            func.coalesce(func.sum(DevSheetExport.skipped), 0),
        )
        .where(DevSheetExport.webhook_id.in_(webhook_ids))
        .group_by(DevSheetExport.webhook_id)
    )
    return {w: Totals(int(n), int(a), int(s)) for w, n, a, s in rows.all() if w is not None}


async def _own(session: AsyncSession, user: CurrentUser, webhook_id: uuid.UUID) -> SheetWebhook:
    hook = await session.get(SheetWebhook, webhook_id)
    if hook is None or hook.user_id != user.id:  # someone else's: as if it didn't exist
        raise NotFound("Sheet not found")
    return hook


async def add_webhook(
    session: AsyncSession, *, user: CurrentUser, label: str, url: str, secret: str | None
) -> SheetWebhook:
    hook = SheetWebhook(
        user_id=user.id,
        label=label.strip() or "My sheet",
        url=_check_url(url),
        secret_encrypted=secrets.encrypt(secret.strip()) if secret and secret.strip() else None,
    )
    session.add(hook)
    await session.flush()
    return hook


async def update_webhook(
    session: AsyncSession,
    *,
    user: CurrentUser,
    webhook_id: uuid.UUID,
    label: str | None = None,
    url: str | None = None,
    secret: str | None = None,  # None: keep it; "": remove it
) -> SheetWebhook:
    hook = await _own(session, user, webhook_id)
    if label is not None:
        hook.label = label.strip() or hook.label
    if url is not None:
        hook.url = _check_url(url)
    if secret is not None:
        hook.secret_encrypted = secrets.encrypt(secret.strip()) if secret.strip() else None
    await session.flush()
    return hook


async def delete_webhook(session: AsyncSession, *, user: CurrentUser, webhook_id: uuid.UUID) -> None:
    await session.delete(await _own(session, user, webhook_id))
    await session.flush()


async def test_webhook(session: AsyncSession, *, user: CurrentUser, webhook_id: uuid.UUID) -> SheetWebhook:
    """Sends no developers: the script answers whether it's reachable, takes the secret, and is up to date."""
    hook = await _own(session, user, webhook_id)
    reply = await _post(hook.url, _body(hook, []))
    hook.last_used_at = datetime.now(UTC)
    hook.last_error = None if reply.ok else reply.error  # shown as its connection; last_result stays the last export's
    await session.flush()
    return hook


# ---- exports --------------------------------------------------------------------------------------------------------


async def start_export(
    session: AsyncSession, *, user: CurrentUser, webhook_id: uuid.UUID, candidate_ids: list[uuid.UUID]
) -> DevSheetExport:
    hook = await _own(session, user, webhook_id)
    if not candidate_ids:
        raise ValidationFailed("Choose at least one developer")
    if len(candidate_ids) > MAX_EXPORT:
        raise ValidationFailed(f"At most {MAX_EXPORT:,} developers at once: narrow the filters first")
    # Only developers that exist, in the order given, once each.
    existing = set(
        (await session.execute(select(DevCandidate.id).where(DevCandidate.id.in_(set(candidate_ids))))).scalars()
    )
    ids = [str(i) for i in dict.fromkeys(candidate_ids) if i in existing]
    if not ids:
        raise ValidationFailed("None of those developers exist any more")
    export = DevSheetExport(user_id=user.id, webhook_id=hook.id, webhook_label=hook.label, candidate_ids=ids)
    session.add(export)
    await session.flush()
    await record(
        session, user, "developers.export", "dev_sheet_export", export.id, {"sheet": hook.label, "developers": len(ids)}
    )
    return export


def exports_stmt(user: CurrentUser) -> Any:
    return (
        select(DevSheetExport)
        .where(DevSheetExport.user_id == user.id)
        .order_by(DevSheetExport.created_at.desc(), DevSheetExport.id)
    )


async def get_export(session: AsyncSession, user: CurrentUser, export_id: uuid.UUID) -> DevSheetExport:
    export = await session.get(DevSheetExport, export_id)
    if export is None or export.user_id != user.id:
        raise NotFound("Export not found")
    return export


@dataclass
class ExportedTo:
    label: str
    user_id: uuid.UUID
    exported_at: datetime


async def exported_to(session: AsyncSession, candidate_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[ExportedTo]]:
    """Where each of these developers was exported, by anyone, most recent first."""
    out: dict[uuid.UUID, list[ExportedTo]] = {cid: [] for cid in candidate_ids}
    if not candidate_ids:
        return out
    rows = await session.execute(
        select(DevCandidateExport.candidate_id, DevSheetExport.webhook_label, DevSheetExport.user_id)
        .add_columns(DevCandidateExport.exported_at)
        .join(DevSheetExport, DevSheetExport.id == DevCandidateExport.export_id)
        .where(DevCandidateExport.candidate_id.in_(candidate_ids))
        .order_by(DevCandidateExport.exported_at.desc())
    )
    for cid, label, uid, at in rows.all():
        out[cid].append(ExportedTo(label=label, user_id=uid, exported_at=at))
    return out


async def _mark_contacted(session: AsyncSession, user_id: uuid.UUID, ids: list[uuid.UUID], now: datetime) -> None:
    """In a sheet, they're on its way to being emailed: the exporter's status becomes Contacted where they had none.
    A status they set (Seen, Contacted, Replied, Not a fit) stays as it is."""
    stmt = insert(DevCandidateMark).values(
        [{"candidate_id": cid, "user_id": user_id, "status": "contacted", "updated_at": now} for cid in ids]
    )
    await session.execute(
        stmt.on_conflict_do_nothing(index_elements=[DevCandidateMark.candidate_id, DevCandidateMark.user_id])
    )


def _fail(export: DevSheetExport, now: datetime, error: str) -> None:
    export.status, export.error, export.finished_at, export.next_try_at = "failed", error[:300], now, None


async def export_step(session: AsyncSession, export: DevSheetExport, now: datetime | None = None) -> None:
    """Sends the export's next batch. Caller commits."""
    now = now or datetime.now(UTC)
    hook = await session.get(SheetWebhook, export.webhook_id) if export.webhook_id else None
    if hook is None:
        _fail(export, now, "The sheet was removed")
        return
    export.status = "running"
    batch_ids = export.candidate_ids[export.sent : export.sent + BATCH]
    found = {
        c.id: c
        for c in (
            await session.execute(select(DevCandidate).where(DevCandidate.id.in_([uuid.UUID(i) for i in batch_ids])))
        ).scalars()
    }
    batch = [found[uuid.UUID(i)] for i in batch_ids if uuid.UUID(i) in found]  # one removed meanwhile is skipped
    if batch:
        by = (await get_user(session, export.user_id)).full_name
        try:
            body = _body(hook, [_row(c, by) for c in batch])
        except secrets.SecretUnreadable:
            _fail(export, now, "The sheet's secret can't be read on this server: enter it again")
            return
        reply = await _post(hook.url, body)
        hook.last_used_at = now
        if not reply.ok:
            hook.last_error = reply.error
            export.attempts += 1
            export.error = reply.error
            if export.attempts >= MAX_ATTEMPTS:
                _fail(export, now, reply.error)
            else:
                export.next_try_at = now + RETRY_AFTER
            return
        hook.last_error = None
        export.added += reply.added
        export.skipped += reply.skipped
        await session.execute(
            insert(DevCandidateExport)
            .values([{"export_id": export.id, "candidate_id": c.id, "exported_at": now} for c in batch])
            .on_conflict_do_nothing()
        )
        await _mark_contacted(session, export.user_id, [c.id for c in batch], now)
    export.sent += len(batch_ids)
    export.attempts, export.error, export.next_try_at = 0, None, None
    if export.sent >= len(export.candidate_ids):
        export.status, export.finished_at = "done", now
        hook.last_result = f"{export.added:,} added, {export.skipped:,} already in the sheet"


async def export_once(session_factory: Any, now: datetime | None = None) -> int:
    """One batch of the oldest export that is due. Returns 1 if it sent one, else 0."""
    now = now or datetime.now(UTC)
    async with session_factory() as session:
        export = (
            await session.execute(
                select(DevSheetExport)
                .where(
                    DevSheetExport.status.in_(ACTIVE),
                    (DevSheetExport.next_try_at.is_(None)) | (DevSheetExport.next_try_at <= now),
                )
                .order_by(DevSheetExport.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if export is None:
            return 0
        export_id = export.id
        try:
            await export_step(session, export, now)
            await session.commit()
        except Exception:
            await session.rollback()
            log.exception("dev_search.export_failed", export_id=str(export_id))
            async with session_factory() as s2:
                failed = await s2.get(DevSheetExport, export_id)
                if failed and failed.status in ACTIVE:
                    failed.attempts += 1
                    if failed.attempts >= MAX_ATTEMPTS:
                        _fail(failed, now, "Something went wrong sending it")
                    else:
                        failed.next_try_at = now + RETRY_AFTER
                    await s2.commit()
        return 1
