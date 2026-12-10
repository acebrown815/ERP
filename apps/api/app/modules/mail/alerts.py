"""Notifications by email too (Settings -> Notifications).

The bell stays where every notification lands. Every minute the worker looks at the ones at least WAIT old: still
unread, of a kind the person wants by email, and a sender set up -> emailed, several of one person's together in one
email. Otherwise skipped; either way decided once (Notification.email_state). Ones older than MAX_AGE are skipped, so
turning the sender on (or a long outage) never sends a backlog.

The sender is one mailbox an administrator saves: it signs in as `username` and sends as `from_address`, which may be
an alias of it (notifications@ on admin@'s mailbox). Its own mail landing in people's ERP Mail doesn't ring the bell
again (service.py skips mail from it).
"""

import asyncio
import html
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid, parseaddr

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import PreconditionFailed, ValidationFailed, field_error
from app.modules.audit import api as audit
from app.modules.auth import api as auth
from app.modules.calendar import api as calendar
from app.modules.mail import crypto, transport
from app.modules.mail.models import MailSender, NotificationEmailPrefs

log = structlog.get_logger()

WAIT = timedelta(minutes=10)  # read in the app by then: no email
MAX_AGE = timedelta(hours=2)  # older and still undecided (sender off, outage): skipped, never sent late
MAX_PER_EMAIL = 20  # one person's notifications listed in one email; more are counted


@dataclass(frozen=True)
class Group:
    key: str
    label: str
    description: str
    default: bool


GROUPS = (
    Group("leave", "Leave decisions", "Your leave approved or rejected", True),
    Group("reminders", "Reminders", "Calendar event reminders, and tasks due today", True),
    Group(
        "weekly_reports",
        "Weekly reports",
        "Due and missed reports, reviews, comments and help requests on them",
        True,
    ),
    Group("system", "System problems", "A failed nightly backup or consistency check (administrators)", True),
    Group("watchlist", "Watchlist", "New serious Watchlist findings (finance and administrators)", False),
    Group(
        "company_brief",
        "Company Brief",
        "The weekly AI brief on the company on Monday (finance and administrators), or on your group, and your "
        "group's month when a salary period closes (department managers)",
        True,
    ),
)
_BY_KEY = {g.key: g for g in GROUPS}


def group_of(kind: str) -> str | None:
    """The group a notification kind belongs to; None: never emailed (new mail is an email already; a kind added
    later is emailed only once it's given a group here)."""
    if kind.startswith("leave_"):
        return "leave"
    if kind in ("event_reminder", "task_due"):
        return "reminders"
    if kind.startswith("work_report_"):
        return "weekly_reports"
    if kind in ("system_check_failed", "backup_failed"):
        return "system"
    if kind == "watchlist":
        return "watchlist"
    if kind in ("company_brief", "group_brief", "group_month"):
        return "company_brief"
    return None


# ---- the sender -------------------------------------------------------------------------------------------------


async def sender_row(session: AsyncSession) -> MailSender | None:
    return (await session.execute(select(MailSender))).scalars().first()


@dataclass(frozen=True)
class Sender:
    from_address: str
    from_name: str
    username: str
    password: str


def _ready(row: MailSender | None) -> Sender | None:
    if row is None or not row.enabled or not row.password_encrypted:
        return None
    try:
        password = crypto.decrypt(row.password_encrypted)
    except crypto.KeyChanged:
        return None
    return Sender(row.from_address, row.from_name, row.username, password)


async def sender(session: AsyncSession) -> Sender | None:
    """The sender to use; None when emails are off (or its password can't be read: it needs saving again)."""
    return _ready(await sender_row(session))


async def own_address(session: AsyncSession) -> str | None:
    """The address notification emails come from, lower-case (None: no sender saved)."""
    row = await sender_row(session)
    return row.from_address.lower() if row else None


def _address(value: str, field: str) -> str:
    value = value.strip()
    _, addr = parseaddr(value)
    if not addr or addr != value or "@" not in addr or "." not in addr.split("@", 1)[1]:
        raise ValidationFailed("Not an email address", errors=[field_error(field, "Like notifications@chonryong.com")])
    return addr


async def save_sender(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    version: int | None,
    enabled: bool,
    from_address: str,
    from_name: str,
    username: str,
    password: str | None,
) -> MailSender:
    """`password` None keeps the saved one."""
    from_address = _address(from_address, "from_address")
    username = _address(username, "username")
    row = await sender_row(session)
    if row is None:
        row = MailSender(from_address=from_address, username=username, created_by=actor_id)
        session.add(row)
    elif version is not None and row.version != version:
        raise PreconditionFailed()
    else:
        row.version += 1
    if password is not None:
        row.password_encrypted = crypto.encrypt(password) if password else None
    elif row.username.lower() != username.lower():
        row.password_encrypted = None  # a password belongs to one mailbox
    if enabled and not row.password_encrypted:
        raise ValidationFailed("No password", errors=[field_error("password", "The mailbox password is needed")])
    row.enabled, row.from_address, row.username = enabled, from_address, username
    row.from_name, row.updated_by = from_name.strip()[:200], actor_id
    if password is not None or enabled:
        row.last_error = row.last_error_at = None
    await session.flush()
    await audit.record(
        session,
        actor_id=actor_id,
        action="update",
        entity_type="mail_sender",
        entity_id=row.id,
        after={
            "enabled": enabled,
            "from_address": from_address,
            "username": username,
            "password": "changed" if password is not None else "kept",
        },
    )
    return row


# ---- what each person wants ---------------------------------------------------------------------------------------


async def prefs(session: AsyncSession, user_id: uuid.UUID) -> dict[str, bool]:
    row = await session.get(NotificationEmailPrefs, user_id)
    chosen = row.groups if row else {}
    return {g.key: bool(chosen.get(g.key, g.default)) for g in GROUPS}


async def save_prefs(session: AsyncSession, user_id: uuid.UUID, groups: dict[str, bool]) -> dict[str, bool]:
    unknown = set(groups) - set(_BY_KEY)
    if unknown:
        raise ValidationFailed("Unknown kind", errors=[field_error("groups", f"Unknown: {', '.join(sorted(unknown))}")])
    row = await session.get(NotificationEmailPrefs, user_id)
    if row is None:
        row = NotificationEmailPrefs(user_id=user_id, groups={})
        session.add(row)
    # Only what differs from the default, so a default changed later still reaches those who never chose.
    row.groups = {k: v for k, v in {**row.groups, **groups}.items() if v != _BY_KEY[k].default}
    await session.flush()
    return await prefs(session, user_id)


# ---- the emails ---------------------------------------------------------------------------------------------------


def _link(path: str | None) -> str | None:
    base = get_settings().public_url.rstrip("/")
    if not base or not path or not path.startswith("/"):
        return None
    return f"{base}{path}"


_PAGE = "font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:14px;color:#111827;max-width:600px"
_CARD = "margin:0 0 16px;padding:12px 16px;border:1px solid #e5e7eb;border-radius:8px"
_TITLE = "font-weight:600;font-size:15px"
_BODY = "margin-top:4px;color:#4b5563;white-space:pre-line"
_LINK = "display:inline-block;margin-top:8px;color:#2563eb"
_FOOTER = "margin-top:24px;font-size:12px;color:#6b7280"


def message(s: Sender, to: str, items: list[calendar.Notification], *, test: bool = False) -> EmailMessage:
    """One email listing one person's notifications (newest first)."""
    shown = sorted(items, key=lambda n: n.created_at, reverse=True)[:MAX_PER_EMAIL]
    more = len(items) - len(shown)
    msg = EmailMessage()
    msg["From"] = formataddr((s.from_name, s.from_address)) if s.from_name else s.from_address
    msg["To"] = to
    msg["Subject"] = shown[0].title if len(items) == 1 else f"{len(items)} new notifications"
    msg["Date"] = format_datetime(datetime.now(UTC))
    msg["Message-ID"] = make_msgid(domain=s.from_address.split("@", 1)[1])
    msg["Auto-Submitted"] = "auto-generated"  # RFC 3834: no out-of-office replies to it
    msg["X-Auto-Response-Suppress"] = "All"

    footer = (
        "This is a test email from Settings -> Notifications."
        if test
        else "You get these when a notification is still unread in the ERP after 10 minutes. "
        "Choose which ones from the bell -> Email settings."
    )
    text_parts, html_parts = [], []
    for n in shown:
        url = _link(n.link)
        text_parts.append("\n".join(x for x in (n.title, n.body or "", url or "") if x))
        title = f'<div style="{_TITLE}">{html.escape(n.title)}</div>'
        body = f'<div style="{_BODY}">{html.escape(n.body)}</div>' if n.body else ""
        button = f'<a href="{html.escape(url)}" style="{_LINK}">Open in the ERP</a>' if url else ""
        html_parts.append(f'<div style="{_CARD}">{title}{body}{button}</div>')
    if more:
        text_parts.append(f"And {more} more in the ERP.")
        html_parts.append(f'<p style="color:#4b5563">And {more} more in the ERP.</p>')
    msg.set_content("\n\n".join(text_parts) + f"\n\n--\n{footer}\n")
    page = "".join(html_parts) + f'<p style="{_FOOTER}">{html.escape(footer)}</p>'
    msg.add_alternative(f'<div style="{_PAGE}">{page}</div>', subtype="html")
    return msg


async def _send(s: Sender, msg: EmailMessage, to: str) -> None:
    await asyncio.to_thread(transport.send, s.username, s.password, msg, [to])


def _failed(row: MailSender | None, exc: Exception, now: datetime) -> None:
    if row is not None:
        row.last_error, row.last_error_at = str(exc)[:500], now


async def email_due(session: AsyncSession, now: datetime | None = None) -> int:
    """Worker job (every minute): decides on each notification at least WAIT old, and emails the ones to send.
    Returns how many emails went out. Flushes; the caller commits."""
    now = now or datetime.now(UTC)
    rows = await calendar.to_email(session, created_before=now - WAIT)
    if not rows:
        return 0
    row = await sender_row(session)
    s = _ready(row)
    user_ids = {n.user_id for n in rows}
    active = await auth.active_user_ids(session, user_ids)
    wanted = {uid: await prefs(session, uid) for uid in active}
    to_send: dict[uuid.UUID, list[calendar.Notification]] = {}
    for n in rows:
        group = group_of(n.kind)
        send = (
            s is not None
            and n.read_at is None
            and n.created_at >= now - MAX_AGE
            and group is not None
            and n.user_id in active
            and wanted[n.user_id].get(group, False)
        )
        if send:
            to_send.setdefault(n.user_id, []).append(n)
        else:
            n.email_state = "skipped"
    sent = 0
    for user_id, items in to_send.items():
        assert s is not None
        user = await auth.get_user(session, user_id)
        try:
            await _send(s, message(s, user.email, items), user.email)
        except transport.LoginFailed as exc:
            _failed(row, exc, now)  # the same for everyone: try again next minute, until MAX_AGE
            log.warning("mail.notification_login_failed", error=str(exc))
            break
        except transport.MailServerError as exc:
            _failed(row, exc, now)  # maybe this address only: the others still go
            log.warning("mail.notification_send_failed", user_id=str(user_id), error=str(exc))
            continue
        for n in items:
            n.email_state, n.emailed_at = "sent", now
        sent += 1
        if row is not None:
            row.last_sent_at = now
    await session.flush()
    if sent:
        log.info("mail.notifications_emailed", emails=sent)
    return sent


@dataclass
class TestResult:
    ok: bool
    message: str


async def send_test(session: AsyncSession, user_id: uuid.UUID) -> TestResult:
    """A sample notification to the administrator's own address, with the saved sender (on or off)."""
    row = await sender_row(session)
    if row is None or not row.password_encrypted:
        raise ValidationFailed("No sender", errors=[field_error("password", "Save the mailbox and its password first")])
    try:
        password = crypto.decrypt(row.password_encrypted)
    except crypto.KeyChanged:
        raise ValidationFailed(
            "Password unreadable", errors=[field_error("password", "The saved password can't be read: save it again")]
        ) from None
    s = Sender(row.from_address, row.from_name, row.username, password)
    user = await auth.get_user(session, user_id)
    sample = calendar.Notification(
        id=uuid.uuid4(),
        user_id=user_id,
        kind="test",
        title="Test notification",
        body="Notification emails work: this one came from Settings -> Notifications.",
        link="/settings/notifications",
        dedupe_key="test",
        data={},
        created_at=datetime.now(UTC),
    )
    now = datetime.now(UTC)
    try:
        await _send(s, message(s, user.email, [sample], test=True), user.email)
    except (transport.LoginFailed, transport.MailServerError) as exc:
        _failed(row, exc, now)
        await session.flush()
        return TestResult(False, str(exc))
    row.last_error = row.last_error_at = None
    await session.flush()
    return TestResult(True, f"Sent to {user.email} from {s.from_address}")
