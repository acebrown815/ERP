"""Mail: connecting a mailbox, copying it from the server (sync), and acting on messages.

Every action happens on the server first, then here; the next sync corrects anything that went out of step.
IMAP and SMTP calls block, so they run in a worker thread.
"""

import asyncio
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, getaddresses, make_msgid
from typing import Any, TypeVar

import structlog
from sqlalchemy import Select, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.errors import Conflict, NotFound, ValidationFailed, field_error
from app.modules.auth import api as auth
from app.modules.calendar import api as calendar
from app.modules.mail import alerts, crypto, parse, transport
from app.modules.mail.models import MailAccount, MailFolder, MailMessage

log = structlog.get_logger()
T = TypeVar("T")

FETCH_BATCH = 25  # messages per download at most
FETCH_BATCH_BYTES = 10 * 1024 * 1024  # and about this much mail per download
MAX_NEW_PER_RUN = 500  # per folder; the rest follow on the next runs
ROLE_ORDER = {"inbox": 0, "drafts": 1, "sent": 2, "archive": 3, "junk": 4, "trash": 5}


async def _blocking[T](fn: Callable[..., T], *args: Any) -> T:
    return await asyncio.to_thread(fn, *args)


def _problem(exc: Exception) -> str:
    if isinstance(exc, crypto.KeyChanged):
        return "The saved password can no longer be read. Sign out and in again with your mailbox password."
    return str(exc) or exc.__class__.__name__


# ---- the account ----------------------------------------------------------------------------------


async def account_for(session: AsyncSession, user_id: uuid.UUID) -> MailAccount | None:
    return (await session.execute(select(MailAccount).where(MailAccount.user_id == user_id))).scalar_one_or_none()


async def require_account(session: AsyncSession, user_id: uuid.UUID) -> MailAccount:
    account = await account_for(session, user_id)
    if account is None:
        raise NotFound("Connect your mailbox first")
    return account


async def connect_account(
    session: AsyncSession, *, user_id: uuid.UUID, email: str, password: str, display_name: str, username: str | None
) -> MailAccount:
    """Checks the address and password with the mail server, then saves them (the password encrypted)."""
    login = (username or email).strip()
    try:
        await _blocking(transport.check, login, password)
    except transport.LoginFailed as exc:
        raise ValidationFailed(str(exc), errors=[field_error("password", "Wrong address or password")]) from exc
    except transport.MailServerError as exc:
        raise ValidationFailed(str(exc), errors=[field_error("email", "Couldn't reach the mail server")]) from exc
    return await _save_account(
        session, user_id=user_id, email=email, password=password, display_name=display_name, login=login
    )


async def _save_account(
    session: AsyncSession, *, user_id: uuid.UUID, email: str, password: str, display_name: str, login: str
) -> MailAccount:
    account = await account_for(session, user_id)
    if account is not None and account.email.lower() != email.lower():
        # A different mailbox: start again, nothing of the old one is kept.
        await session.delete(account)
        await session.flush()
        account = None
    if account is None:
        account = MailAccount(user_id=user_id, email=email, display_name=display_name, username=login)
        session.add(account)
    account.email, account.display_name, account.username = email, display_name, login
    account.password_encrypted = crypto.encrypt(password)
    if account.last_synced_at is None or account.status == "error":
        account.status, account.last_error = "syncing", None
    await session.flush()
    return account


# ---- signing in to the ERP with the mailbox password ------------------------------------------------


def signs_in_with_mailbox(account: MailAccount, user_email: str) -> bool:
    """This mailbox is the person's ERP sign-in: it connects (and its password is refreshed) at every sign-in."""
    return auth.password_from_mailbox(user_email) and account.username.lower() == user_email.strip().lower()


def _imap_sign_in(username: str, password: str) -> None:
    transport.connect(username, password).close()


async def sign_in_check(session: AsyncSession, user: Any, password: str) -> auth.MailboxVerdict:
    """At ERP sign-in, for addresses at ERP_MAIL_LOGIN_DOMAIN: the mail server checks the password, and when it
    accepts it the mailbox is connected (or its saved password refreshed), so Mail works with nothing to set up.

    Once someone has signed in with their mailbox, the mail server decides: a password it refuses is refused here
    too, even one the ERP knew. Before that (no mailbox yet), their ERP password still works. While the mail
    server can't be reached, the password of their last successful sign-in works."""
    account = await account_for(session, user.id)
    linked = account is not None and signs_in_with_mailbox(account, user.email)
    try:
        await _blocking(_imap_sign_in, user.email, password)
    except transport.LoginFailed:
        return "rejected" if linked else "skip"
    except (transport.MailServerError, OSError):
        log.warning("mail.sign_in_server_unreachable", user=str(user.id))
        return "skip"
    try:
        await _save_account(
            session,
            user_id=user.id,
            email=user.email,
            password=password,
            display_name=account.display_name if account and linked else user.full_name,
            login=user.email,
        )
    except ValidationFailed:  # ERP_MAIL_SECRET_KEY not set: sign in, but the mailbox can't be saved
        log.warning("mail.sign_in_not_saved", user=str(user.id))
    return "accepted"


async def disconnect(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Forget the mailbox here: the password and the copied mail. Nothing changes on the mail server."""
    account = await require_account(session, user_id)
    await session.delete(account)
    await session.flush()


def _open(account: MailAccount) -> transport.Mailbox:
    return transport.connect(account.username, crypto.decrypt(account.password_encrypted))


# ---- sync -------------------------------------------------------------------------------------------


@dataclass
class Scan:
    uidvalidity: int
    remote: list[int]
    unseen: set[int]
    flagged: set[int]
    batches: list[list[int]]  # the new messages to copy, in downloads of bounded size


def _batches(uids: list[int], sizes: dict[int, int]) -> list[list[int]]:
    """Group messages so one download holds at most FETCH_BATCH of them and about FETCH_BATCH_BYTES (a single larger
    message goes alone): a few big attachments mustn't fill the server's memory."""
    out: list[list[int]] = []
    current: list[int] = []
    total = 0
    for uid in uids:
        size = sizes.get(uid, 0)
        if current and (len(current) >= FETCH_BATCH or total + size > FETCH_BATCH_BYTES):
            out.append(current)
            current, total = [], 0
        current.append(uid)
        total += size
    if current:
        out.append(current)
    return out


def _scan(mailbox: transport.Mailbox, path: str, local: set[int], floor: int | None, first: bool) -> Scan:
    validity = mailbox.uidvalidity(path)
    remote = mailbox.uids(path)
    new = sorted(set(remote) - local)
    if first:
        new = new[-get_settings().mail_initial_messages :]
    elif floor is not None:
        new = [u for u in new if u >= floor]
    new = new[-MAX_NEW_PER_RUN:]
    return Scan(
        validity,
        remote,
        set(mailbox.uids(path, "UNSEEN")),
        set(mailbox.uids(path, "FLAGGED")),
        _batches(new, mailbox.sizes(path, new)),
    )


def _download(
    mailbox: transport.Mailbox, path: str, uids: list[int], account_id: uuid.UUID, folder_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Fetch and read one batch (in a worker thread: parsing big messages takes a while)."""
    return [_row(account_id, folder_id, item) for item in mailbox.fetch(path, uids)]


def _row(account_id: uuid.UUID, folder_id: uuid.UUID, item: transport.Fetched) -> dict[str, Any]:
    p = parse.parse(item.raw)
    sender = p.sender
    return {
        "id": uuid.uuid4(),
        "account_id": account_id,
        "folder_id": folder_id,
        "uid": item.uid,
        "message_id": p.message_id,
        "in_reply_to": p.in_reply_to,
        "references": p.references,
        "thread_key": p.thread_key[:998],
        "subject": p.subject,
        "from_name": (sender.name if sender else "")[:300],
        "from_addr": (sender.email if sender else "")[:320],
        "to_addrs": [a.as_dict() for a in p.to],
        "cc_addrs": [a.as_dict() for a in p.cc],
        "bcc_addrs": [a.as_dict() for a in p.bcc],
        "reply_to": [a.as_dict() for a in p.reply_to],
        "sent_at": p.sent_at or datetime.now(UTC),
        "seen": transport.SEEN in item.flags,
        "flagged": transport.FLAGGED in item.flags,
        "answered": transport.ANSWERED in item.flags,
        "size": len(item.raw),
        "snippet": p.snippet,
        "body_text": p.text,
        "body_html": p.html,
        "attachments": p.attachments,
    }


async def _sync_folders(
    session: AsyncSession, account: MailAccount, mailbox: transport.Mailbox, only: set[str] | None
) -> list[dict[str, Any]]:
    """Returns the new unread messages that arrived in the inbox (not counting a first sync)."""
    existing = {
        f.path: f
        for f in (await session.execute(select(MailFolder).where(MailFolder.account_id == account.id))).scalars()
    }
    if only is not None and only <= existing.keys():
        # Folders we know (the Inbox, when new mail comes): no need to ask the server for its list of folders.
        remote_folders = [transport.Folder(path=p, name=existing[p].name, role=existing[p].role) for p in only]
    else:
        remote_folders = [f for f in await _blocking(mailbox.folders) if f.selectable]
    if only is None:
        for path, gone in existing.items():
            if path not in {f.path for f in remote_folders}:
                await session.delete(gone)
    arrived: list[dict[str, Any]] = []
    for rf in remote_folders:
        folder = existing.get(rf.path)
        if folder is None:
            folder = MailFolder(account_id=account.id, path=rf.path, name=rf.name, role=rf.role)
            session.add(folder)
            await session.flush()
        else:
            folder.name, folder.role = rf.name, rf.role
        if only is not None and rf.path not in only:
            continue
        local = dict(
            (
                await session.execute(select(MailMessage.uid, MailMessage.id).where(MailMessage.folder_id == folder.id))
            ).all()
        )
        first = folder.synced_at is None
        scan = await _blocking(_scan, mailbox, rf.path, set(local), folder.floor_uid, first)
        if folder.uidvalidity is not None and folder.uidvalidity != scan.uidvalidity:
            # The server renumbered the folder: copy it again from scratch.
            await session.execute(delete(MailMessage).where(MailMessage.folder_id == folder.id))
            local = {}
            folder.floor_uid, folder.synced_at = None, None
            scan = await _blocking(_scan, mailbox, rf.path, set(), None, True)
            first = True
        folder.uidvalidity = scan.uidvalidity
        remote = set(scan.remote)
        gone_ids = [mid for uid, mid in local.items() if uid not in remote]
        if gone_ids:
            await session.execute(delete(MailMessage).where(MailMessage.id.in_(gone_ids)))
        lowest: int | None = None
        for batch in scan.batches:
            # One batch in memory at a time: stored, then let go before the next is downloaded.
            rows = await _blocking(_download, mailbox, rf.path, batch, account.id, folder.id)
            if not rows:
                continue
            await session.execute(
                insert(MailMessage).values(rows).on_conflict_do_nothing(index_elements=["folder_id", "uid"])
            )
            lowest = min([r["uid"] for r in rows] + ([lowest] if lowest is not None else []))
            if not first and rf.role == "inbox":
                arrived.extend(
                    {k: r[k] for k in ("uid", "folder_id", "from_name", "from_addr", "subject", "reply_to")}
                    for r in rows
                    if not r["seen"]
                )
            del rows
        if first:
            folder.floor_uid = lowest if lowest is not None else (max(remote) + 1 if remote else 1)
        await session.execute(
            update(MailMessage)
            .where(MailMessage.folder_id == folder.id)
            .values(
                seen=~MailMessage.uid.in_(scan.unseen) if scan.unseen else True,
                flagged=MailMessage.uid.in_(scan.flagged) if scan.flagged else False,
            )
        )
        counts = (
            await session.execute(
                select(func.count(), func.count().filter(MailMessage.seen.is_(False))).where(
                    MailMessage.folder_id == folder.id
                )
            )
        ).one()
        folder.total, folder.unread = counts[0], counts[1]
        folder.synced_at = datetime.now(UTC)
    return arrived


async def sync_account(
    session: AsyncSession,
    account_id: uuid.UUID,
    *,
    only: Iterable[str] | None = None,
    connection: transport.Mailbox | None = None,
) -> bool:
    """Bring the copy in line with the server. False if another sync of this mailbox is running or it failed.
    `connection`: one already open to use (and leave open), instead of signing in again."""
    account = (
        await session.execute(select(MailAccount).where(MailAccount.id == account_id).with_for_update(skip_locked=True))
    ).scalar_one_or_none()
    if account is None:
        return False
    try:
        mailbox: transport.Mailbox = connection if connection is not None else await _blocking(_open, account)
    except (transport.LoginFailed, transport.MailServerError, crypto.KeyChanged) as exc:
        account.status, account.last_error = "error", _problem(exc)
        await session.flush()
        return False
    try:
        arrived = await _sync_folders(session, account, mailbox, set(only) if only is not None else None)
    except (transport.MailServerError, OSError) as exc:
        account.status, account.last_error = "error", _problem(exc)
        await session.flush()
        return False
    except Exception as exc:  # an IMAP protocol error, a message we couldn't store: keep the mailbox usable
        log.exception("mail.sync_failed", account=str(account.id))
        account.status, account.last_error = "error", f"Sync failed: {exc.__class__.__name__}"
        await session.flush()
        return False
    finally:
        if connection is None:
            await _blocking(mailbox.close)
    account.status, account.last_error, account.last_synced_at = "ok", None, datetime.now(UTC)
    # A notification email is already about a bell notification: it doesn't ring the bell again. Website inquiries
    # come from the same address but carry the visitor as Reply-To (notification emails never have one): they do.
    own = await alerts.own_address(session)
    arrived = [r for r in arrived if not own or (r["from_addr"] or "").lower() != own or r["reply_to"]]
    if arrived:
        newest = max(arrived, key=lambda r: r["uid"])
        who = newest["from_name"] or newest["from_addr"]
        await calendar.notify(
            session,
            user_id=account.user_id,
            kind="mail_new",
            title=f"New email from {who}" if len(arrived) == 1 else f"{len(arrived)} new emails",
            body=newest["subject"] or "(no subject)",
            link="/mail",
            dedupe_key=f"mail_new:{account.id}:{newest['folder_id']}:{newest['uid']}",
        )
    await session.flush()
    return True


async def active_account_ids(session: AsyncSession) -> set[uuid.UUID]:
    """Mailboxes of people who can still sign in. A deactivated person's mailbox isn't copied or watched."""
    rows = (await session.execute(select(MailAccount.id, MailAccount.user_id))).all()
    active = await auth.active_user_ids(session, {user_id for _, user_id in rows})
    return {account_id for account_id, user_id in rows if user_id in active}


async def forget_inactive_copies(session: AsyncSession) -> int:
    """Drop the copied mail of deactivated people (it stays on the mail server). The saved sign-in is kept, so if
    they come back, the next sync copies their mailbox again."""
    ids = set((await session.execute(select(MailAccount.id))).scalars()) - await active_account_ids(session)
    if not ids:
        return 0
    result = await session.execute(delete(MailFolder).where(MailFolder.account_id.in_(ids)))
    return int(getattr(result, "rowcount", 0) or 0)


async def sync_all() -> int:
    """Worker job: every connected mailbox of an active person, one at a time, each in its own transaction."""
    async with SessionLocal() as session:
        await forget_inactive_copies(session)
        await session.commit()
        ids = sorted(await active_account_ids(session))
    done = 0
    for account_id in ids:
        async with SessionLocal() as session:
            try:
                done += await sync_account(session, account_id)
                await session.commit()
            except Exception:
                log.exception("mail.sync_crashed", account=str(account_id))
                await session.rollback()
    return done


# ---- reading ---------------------------------------------------------------------------------------


async def folders(session: AsyncSession, account: MailAccount) -> list[MailFolder]:
    rows = list((await session.execute(select(MailFolder).where(MailFolder.account_id == account.id))).scalars())
    return sorted(rows, key=lambda f: (ROLE_ORDER.get(f.role or "", 9), f.name.lower()))


async def folder_by_role(session: AsyncSession, account: MailAccount, role: str) -> MailFolder | None:
    return (
        (await session.execute(select(MailFolder).where(MailFolder.account_id == account.id, MailFolder.role == role)))
        .scalars()
        .first()
    )


def list_stmt(
    account: MailAccount,
    *,
    folder_id: uuid.UUID | None,
    q: str | None,
    unread: bool,
    flagged: bool,
    not_in: Iterable[uuid.UUID] = (),
) -> Select[MailMessage]:
    stmt = select(MailMessage).where(MailMessage.account_id == account.id).order_by(MailMessage.sent_at.desc())
    if folder_id:
        stmt = stmt.where(MailMessage.folder_id == folder_id)
    skipped = list(not_in)
    if skipped:
        stmt = stmt.where(MailMessage.folder_id.not_in(skipped))
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                MailMessage.subject.ilike(like),
                MailMessage.from_name.ilike(like),
                MailMessage.from_addr.ilike(like),
                MailMessage.body_text.ilike(like),
            )
        )
    if unread:
        stmt = stmt.where(MailMessage.seen.is_(False))
    if flagged:
        stmt = stmt.where(MailMessage.flagged.is_(True))
    return stmt


async def message_for(
    session: AsyncSession, user_id: uuid.UUID, message_id: uuid.UUID
) -> tuple[MailAccount, MailFolder, MailMessage]:
    """Only the mailbox's owner gets it; to anyone else it doesn't exist."""
    account = await require_account(session, user_id)
    message = await session.get(MailMessage, message_id)
    if message is None or message.account_id != account.id:
        raise NotFound("Email not found")
    folder = await session.get(MailFolder, message.folder_id)
    assert folder is not None
    return account, folder, message


async def thread(session: AsyncSession, message: MailMessage) -> list[MailMessage]:
    rows = await session.execute(
        select(MailMessage)
        .where(MailMessage.account_id == message.account_id, MailMessage.thread_key == message.thread_key)
        .order_by(MailMessage.sent_at)
    )
    return list(rows.scalars())


# ---- acting on messages ----------------------------------------------------------------------------


async def _on_server(account: MailAccount, action: Callable[[transport.Mailbox], None]) -> None:
    def run() -> None:
        mailbox = _open(account)
        try:
            action(mailbox)
        finally:
            mailbox.close()

    try:
        await _blocking(run)
    except (transport.LoginFailed, transport.MailServerError, crypto.KeyChanged, OSError) as exc:
        raise Conflict(f"The mail server didn't accept that: {_problem(exc)}") from exc


async def set_flags(
    session: AsyncSession, user_id: uuid.UUID, message_id: uuid.UUID, *, seen: bool | None, flagged: bool | None
) -> MailMessage:
    account, folder, message = await message_for(session, user_id, message_id)
    changes = [(transport.SEEN, seen), (transport.FLAGGED, flagged)]
    wanted = [(flag, value) for flag, value in changes if value is not None]

    def act(mailbox: transport.Mailbox) -> None:
        for flag, value in wanted:
            mailbox.set_flag(folder.path, [message.uid], flag, bool(value))

    if wanted:
        await _on_server(account, act)
    if seen is not None and seen != message.seen:
        message.seen = seen
        folder.unread = max(0, folder.unread + (-1 if seen else 1))
    if flagged is not None:
        message.flagged = flagged
    await session.flush()
    return message


async def move(
    session: AsyncSession, user_id: uuid.UUID, message_id: uuid.UUID, *, to_folder_id: uuid.UUID
) -> MailFolder:
    account, folder, message = await message_for(session, user_id, message_id)
    target = await session.get(MailFolder, to_folder_id)
    if target is None or target.account_id != account.id:
        raise NotFound("Folder not found")
    if target.id == folder.id:
        return target
    await _on_server(account, lambda m: m.move(folder.path, [message.uid], target.path))
    await session.delete(message)
    await session.flush()
    await sync_account(session, account.id, only=[folder.path, target.path])
    return target


async def delete_message(session: AsyncSession, user_id: uuid.UUID, message_id: uuid.UUID) -> str:
    """To Trash; from Trash (or with no Trash folder), gone for good, and a draft is discarded. Returns which."""
    account, folder, message = await message_for(session, user_id, message_id)
    trash = await folder_by_role(session, account, "trash")
    if trash is not None and folder.id != trash.id and folder.role != "drafts":
        await move(session, user_id, message_id, to_folder_id=trash.id)
        return "trash"
    await _on_server(account, lambda m: m.delete(folder.path, [message.uid]))
    await session.delete(message)
    folder.total = max(0, folder.total - 1)
    await session.flush()
    return "deleted"


BULK_ACTIONS = ("read", "unread", "star", "unstar", "move", "archive", "spam", "not_spam", "trash")
_MOVE_TO_ROLE = {"archive": "archive", "spam": "junk", "not_spam": "inbox"}
_ROLE_LABEL = {"archive": "Archive", "junk": "Spam", "inbox": "Inbox"}


@dataclass
class BulkResult:
    count: int
    moved_to: str | None = None  # the folder they went to
    deleted: int = 0  # deleted for good: they were in Trash already


async def _recount(session: AsyncSession, folder_ids: Iterable[uuid.UUID]) -> None:
    for fid in folder_ids:
        folder = await session.get(MailFolder, fid)
        if folder is None:
            continue
        total, unread = (
            await session.execute(
                select(func.count(), func.count().filter(MailMessage.seen.is_(False))).where(
                    MailMessage.folder_id == fid
                )
            )
        ).one()
        folder.total, folder.unread = total, unread


async def bulk(
    session: AsyncSession,
    user_id: uuid.UUID,
    ids: list[uuid.UUID],
    action: str,
    *,
    to_folder_id: uuid.UUID | None = None,
) -> BulkResult:
    """One action on several emails (from any folders), in one visit to the mail server. "trash" moves them to
    Trash, and deletes for good the ones already there."""
    account = await require_account(session, user_id)
    messages = list(
        (
            await session.execute(
                select(MailMessage).where(MailMessage.account_id == account.id, MailMessage.id.in_(ids))
            )
        ).scalars()
    )
    if not messages:
        raise NotFound("Email not found")
    by_id = {f.id: f for f in await folders(session, account)}
    groups: dict[uuid.UUID, list[MailMessage]] = {}
    for m in messages:
        groups.setdefault(m.folder_id, []).append(m)

    if action in ("read", "unread", "star", "unstar"):
        flag = transport.SEEN if action in ("read", "unread") else transport.FLAGGED
        value = action in ("read", "star")

        def set_flags_on_server(mailbox: transport.Mailbox) -> None:
            for fid, msgs in groups.items():
                mailbox.set_flag(by_id[fid].path, [m.uid for m in msgs], flag, value)

        await _on_server(account, set_flags_on_server)
        for m in messages:
            if flag == transport.SEEN:
                m.seen = value
            else:
                m.flagged = value
        await session.flush()
        await _recount(session, groups)
        await session.flush()
        return BulkResult(len(messages))

    target: MailFolder | None
    if action == "move":
        target = by_id.get(to_folder_id) if to_folder_id else None
        if target is None:
            raise NotFound("Folder not found")
    elif action in _MOVE_TO_ROLE:
        role = _MOVE_TO_ROLE[action]
        target = next((f for f in by_id.values() if f.role == role), None)
        if target is None:
            raise Conflict(f"Your mailbox has no {_ROLE_LABEL[role]} folder")
    elif action == "trash":
        target = next((f for f in by_id.values() if f.role == "trash"), None)
    else:
        raise ValidationFailed("Unknown action", errors=[field_error("action", f"One of: {', '.join(BULK_ACTIONS)}")])

    moving = {fid: msgs for fid, msgs in groups.items() if target is not None and fid != target.id}
    erasing = {fid: msgs for fid, msgs in groups.items() if action == "trash" and (target is None or fid == target.id)}

    def move_on_server(mailbox: transport.Mailbox) -> None:
        for fid, msgs in moving.items():
            assert target is not None
            mailbox.move(by_id[fid].path, [m.uid for m in msgs], target.path)
        for fid, msgs in erasing.items():
            mailbox.delete(by_id[fid].path, [m.uid for m in msgs])

    await _on_server(account, move_on_server)
    for msgs in [*moving.values(), *erasing.values()]:
        for m in msgs:
            await session.delete(m)
    await session.flush()
    await _recount(session, groups)
    if moving and target is not None:
        await sync_account(session, account.id, only=[*(by_id[f].path for f in moving), target.path])
    await session.flush()
    return BulkResult(
        len(messages),
        moved_to=target.name if moving and target is not None else None,
        deleted=sum(len(v) for v in erasing.values()),
    )


async def attachment(
    session: AsyncSession, user_id: uuid.UUID, message_id: uuid.UUID, index: int
) -> tuple[str, str, bytes]:
    account, folder, message = await message_for(session, user_id, message_id)
    if not any(a["index"] == index for a in message.attachments):
        raise NotFound("Attachment not found")
    found: list[transport.Fetched] = []
    await _on_server(account, lambda m: found.extend(m.fetch(folder.path, [message.uid])))
    part = parse.attachment(found[0].raw, index) if found else None
    if part is None:
        raise NotFound("Attachment not found on the mail server any more")
    return part


# ---- sending and drafts ----------------------------------------------------------------------------


@dataclass
class Upload:
    filename: str
    content_type: str
    content: bytes


@dataclass
class Compose:
    to: str = ""
    cc: str = ""
    bcc: str = ""
    subject: str = ""
    body: str = ""
    in_reply_to: uuid.UUID | None = None  # the email being answered
    forward_of: uuid.UUID | None = None  # the email being forwarded: its attachments go along
    draft_id: uuid.UUID | None = None  # the draft this continues: replaced when saving, removed once sent
    keep_attachments: list[int] | None = None  # of that draft's attachments, the ones that stay (None: all)


def _recipients(field: str, value: str, *, strict: bool = True) -> list[tuple[str, str]]:
    pairs = [(n.strip(), a.strip()) for n, a in getaddresses([value]) if a.strip()]
    bad = [a for _, a in pairs if "@" not in a or " " in a or a.count("@") != 1]
    if bad and strict:
        raise ValidationFailed("Check the addresses", errors=[field_error(field, f"Not an email address: {bad[0]}")])
    return pairs


async def _draft(session: AsyncSession, user_id: uuid.UUID, draft_id: uuid.UUID) -> tuple[MailFolder, MailMessage]:
    _, folder, message = await message_for(session, user_id, draft_id)
    if folder.role != "drafts":
        raise ValidationFailed("Not a draft", errors=[field_error("draft_id", "This email isn't in Drafts")])
    return folder, message


@dataclass
class _Built:
    message: EmailMessage
    recipients: list[str]
    original: tuple[MailFolder, MailMessage] | None  # the email answered, marked as such once this is sent
    draft: tuple[MailFolder, MailMessage] | None


async def _answered_by_draft(
    session: AsyncSession, account: MailAccount, draft: tuple[MailFolder, MailMessage]
) -> tuple[MailFolder, MailMessage] | None:
    found = (
        (
            await session.execute(
                select(MailMessage).where(
                    MailMessage.account_id == account.id,
                    MailMessage.message_id == draft[1].in_reply_to,
                    MailMessage.folder_id != draft[0].id,
                )
            )
        )
        .scalars()
        .first()
    )
    if found is None:
        return None
    folder = await session.get(MailFolder, found.folder_id)
    return (folder, found) if folder is not None else None


async def _build(
    session: AsyncSession, account: MailAccount, user_id: uuid.UUID, c: Compose, uploads: list[Upload], *, strict: bool
) -> _Built:
    """The email as it will be sent, or saved as a draft (which may be unfinished: no recipients, odd addresses)."""
    to_list = _recipients("to", c.to, strict=strict)
    cc_list = _recipients("cc", c.cc, strict=strict)
    bcc_list = _recipients("bcc", c.bcc, strict=strict)
    everyone = [a for _, a in to_list + cc_list + bcc_list]
    if strict and not everyone:
        raise ValidationFailed("Who is it to?", errors=[field_error("to", "Add at least one recipient", "required")])
    if len(everyone) > 50:
        raise ValidationFailed("Too many recipients", errors=[field_error("to", "At most 50 recipients")])
    draft = await _draft(session, user_id, c.draft_id) if c.draft_id else None

    msg = EmailMessage()
    msg["From"] = formataddr((account.display_name, account.email))
    if to_list:
        msg["To"] = ", ".join(formataddr(p) for p in to_list)
    if cc_list:
        msg["Cc"] = ", ".join(formataddr(p) for p in cc_list)
    if bcc_list:
        msg["Bcc"] = ", ".join(formataddr(p) for p in bcc_list)  # kept in your own copy, never transmitted
    msg["Subject"] = c.subject.strip()
    msg["Date"] = format_datetime(datetime.now(UTC))
    msg["Message-ID"] = make_msgid(domain=account.email.rsplit("@", 1)[-1])
    original: tuple[MailFolder, MailMessage] | None = None
    if c.in_reply_to:
        _, o_folder, o = await message_for(session, user_id, c.in_reply_to)
        original = (o_folder, o)
        if o.message_id:
            msg["In-Reply-To"] = o.message_id
            msg["References"] = " ".join(x for x in [o.references or "", o.message_id] if x).strip()[:4000]
    elif draft is not None and draft[1].in_reply_to:
        # A reply saved as a draft and continued later still answers the same email.
        msg["In-Reply-To"] = draft[1].in_reply_to
        if draft[1].references:
            msg["References"] = draft[1].references[:4000]
        original = await _answered_by_draft(session, account, draft)
    msg.set_content(c.body)

    files = list(uploads)
    carry: tuple[MailFolder, MailMessage, list[int] | None] | None = None
    if draft is not None:
        carry = (draft[0], draft[1], c.keep_attachments)
    elif c.forward_of:
        _, f_folder, f_msg = await message_for(session, user_id, c.forward_of)
        carry = (f_folder, f_msg, None)
    if carry is not None:
        source_folder, source, keep = carry
        wanted = [a for a in source.attachments if not a.get("inline") and (keep is None or a["index"] in keep)]
        if wanted:
            found: list[transport.Fetched] = []
            await _on_server(account, lambda m: found.extend(m.fetch(source_folder.path, [source.uid])))
            for a in wanted if found else []:
                part = parse.attachment(found[0].raw, a["index"])
                if part:
                    files.append(Upload(*part))
    total = sum(len(f.content) for f in files) + len(c.body.encode())
    if total > get_settings().mail_max_send_bytes:
        mb = get_settings().mail_max_send_bytes // (1024 * 1024)
        raise ValidationFailed("Too large to send", errors=[field_error("attachments", f"At most {mb} MB in all")])
    for f in files:
        maintype, _, subtype = (f.content_type or "application/octet-stream").partition("/")
        msg.add_attachment(
            f.content, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=f.filename
        )
    return _Built(msg, everyone, original, draft)


async def _sync_for_sure(session: AsyncSession, account_id: uuid.UUID, paths: list[str]) -> None:
    """Sync these folders now. If the worker is syncing this mailbox at this moment, wait for it to finish."""
    for _ in range(10):
        if await sync_account(session, account_id, only=paths):
            return
        await asyncio.sleep(1)


async def send(session: AsyncSession, *, user_id: uuid.UUID, compose: Compose, uploads: list[Upload]) -> None:
    account = await require_account(session, user_id)
    built = await _build(session, account, user_id, compose, uploads, strict=True)
    msg, original, draft = built.message, built.original, built.draft
    password = crypto.decrypt(account.password_encrypted)
    try:
        await _blocking(transport.send, account.username, password, msg, built.recipients)
    except transport.LoginFailed as exc:
        raise Conflict(str(exc)) from exc
    except transport.MailServerError as exc:
        raise Conflict(str(exc)) from exc

    sent = await folder_by_role(session, account, "sent")
    raw = msg.as_bytes()

    def after(mailbox: transport.Mailbox) -> None:
        if sent is not None:
            mailbox.append(sent.path, raw, [transport.SEEN])
        if original is not None:
            mailbox.set_flag(original[0].path, [original[1].uid], transport.ANSWERED, True)
        if draft is not None:
            mailbox.delete(draft[0].path, [draft[1].uid])

    try:
        await _on_server(account, after)
    except Conflict:
        log.warning("mail.sent_copy_failed", account=str(account.id))  # it was sent; only the copy is missing
    if original is not None:
        original[1].answered = True
    if draft is not None:
        await session.delete(draft[1])
        await session.flush()
        await _recount(session, [draft[0].id])
    await session.flush()
    if sent is not None:
        await sync_account(session, account.id, only=[sent.path])


async def save_draft(
    session: AsyncSession, *, user_id: uuid.UUID, compose: Compose, uploads: list[Upload]
) -> MailMessage:
    """Save to Drafts on the mail server (so it is in webmail too), replacing the earlier save of the same draft.
    Returns the draft as copied back."""
    account = await require_account(session, user_id)
    drafts = await folder_by_role(session, account, "drafts")
    if drafts is None:
        raise Conflict("Your mailbox has no Drafts folder")
    built = await _build(session, account, user_id, compose, uploads, strict=False)
    raw = built.message.as_bytes()
    message_id = built.message["Message-ID"]
    previous = built.draft

    def act(mailbox: transport.Mailbox) -> None:
        mailbox.append(drafts.path, raw, [transport.SEEN, transport.DRAFT])
        if previous is not None:
            mailbox.delete(previous[0].path, [previous[1].uid])

    await _on_server(account, act)
    if previous is not None:
        await session.delete(previous[1])
        await session.flush()
    await _sync_for_sure(session, account.id, [drafts.path])
    saved = (
        (
            await session.execute(
                select(MailMessage).where(MailMessage.folder_id == drafts.id, MailMessage.message_id == message_id)
            )
        )
        .scalars()
        .first()
    )
    if saved is None:
        raise Conflict("The draft was saved on the mail server but couldn't be read back. Open it from Drafts.")
    return saved


async def contacts(
    session: AsyncSession, account: MailAccount, q: str, extra: list[tuple[str, str]]
) -> list[dict[str, str]]:
    """Addresses to suggest while writing: people you've emailed or heard from, then colleagues."""
    like = f"%{q.strip().lower()}%"
    rows = await session.execute(
        select(MailMessage.from_name, MailMessage.from_addr)
        .where(
            MailMessage.account_id == account.id,
            or_(func.lower(MailMessage.from_addr).like(like), func.lower(MailMessage.from_name).like(like)),
        )
        .distinct()
        .limit(20)
    )
    seen: dict[str, dict[str, str]] = {}
    for name, addr in [*rows.all(), *extra]:
        fresh = addr and addr.lower() != account.email.lower() and addr.lower() not in seen
        if fresh and q.strip().lower() in f"{name} {addr}".lower():
            seen[addr.lower()] = {"name": name or "", "email": addr}
    return list(seen.values())[:10]
