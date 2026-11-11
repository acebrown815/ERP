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
from app.modules.mail import crypto, parse, transport
from app.modules.mail.models import MailAccount, MailFolder, MailMessage

log = structlog.get_logger()
T = TypeVar("T")

FETCH_BATCH = 25
MAX_NEW_PER_RUN = 500  # per folder; the rest follow on the next runs
ROLE_ORDER = {"inbox": 0, "drafts": 1, "sent": 2, "archive": 3, "junk": 4, "trash": 5}


async def _blocking[T](fn: Callable[..., T], *args: Any) -> T:
    return await asyncio.to_thread(fn, *args)


def _problem(exc: Exception) -> str:
    if isinstance(exc, crypto.KeyChanged):
        return "The saved password can no longer be read. Connect your mailbox again."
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
    fetched: list[transport.Fetched]


def _scan(mailbox: transport.Mailbox, path: str, local: set[int], floor: int | None, first: bool) -> Scan:
    validity = mailbox.uidvalidity(path)
    remote = mailbox.uids(path)
    new = sorted(set(remote) - local)
    if first:
        new = new[-get_settings().mail_initial_messages :]
    elif floor is not None:
        new = [u for u in new if u >= floor]
    new = new[-MAX_NEW_PER_RUN:]
    fetched: list[transport.Fetched] = []
    for i in range(0, len(new), FETCH_BATCH):
        fetched.extend(mailbox.fetch(path, new[i : i + FETCH_BATCH]))
    return Scan(validity, remote, set(mailbox.uids(path, "UNSEEN")), set(mailbox.uids(path, "FLAGGED")), fetched)


def _row(account: MailAccount, folder: MailFolder, item: transport.Fetched) -> dict[str, Any]:
    p = parse.parse(item.raw)
    sender = p.sender
    return {
        "id": uuid.uuid4(),
        "account_id": account.id,
        "folder_id": folder.id,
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
    remote_folders = [f for f in await _blocking(mailbox.folders) if f.selectable]
    existing = {
        f.path: f
        for f in (await session.execute(select(MailFolder).where(MailFolder.account_id == account.id))).scalars()
    }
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
        rows = [_row(account, folder, item) for item in scan.fetched]
        if rows:
            await session.execute(
                insert(MailMessage).values(rows).on_conflict_do_nothing(index_elements=["folder_id", "uid"])
            )
        if first:
            folder.floor_uid = min((r["uid"] for r in rows), default=(max(remote) + 1 if remote else 1))
        elif rf.role == "inbox":
            arrived.extend(r for r in rows if not r["seen"])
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


async def sync_account(session: AsyncSession, account_id: uuid.UUID, *, only: Iterable[str] | None = None) -> bool:
    """Bring the copy in line with the server. False if another sync of this mailbox is running or it failed."""
    account = (
        await session.execute(select(MailAccount).where(MailAccount.id == account_id).with_for_update(skip_locked=True))
    ).scalar_one_or_none()
    if account is None:
        return False
    try:
        mailbox = await _blocking(_open, account)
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
        await _blocking(mailbox.close)
    account.status, account.last_error, account.last_synced_at = "ok", None, datetime.now(UTC)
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


async def sync_all() -> int:
    """Worker job: every connected mailbox, one at a time, each in its own transaction."""
    async with SessionLocal() as session:
        ids = list((await session.execute(select(MailAccount.id))).scalars())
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
    account: MailAccount, *, folder_id: uuid.UUID | None, q: str | None, unread: bool, flagged: bool
) -> Select[MailMessage]:
    stmt = select(MailMessage).where(MailMessage.account_id == account.id).order_by(MailMessage.sent_at.desc())
    if folder_id:
        stmt = stmt.where(MailMessage.folder_id == folder_id)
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
    """To Trash; from Trash (or with no Trash folder), gone for good. Returns which."""
    account, folder, message = await message_for(session, user_id, message_id)
    trash = await folder_by_role(session, account, "trash")
    if trash is not None and folder.id != trash.id:
        await move(session, user_id, message_id, to_folder_id=trash.id)
        return "trash"
    await _on_server(account, lambda m: m.delete(folder.path, [message.uid]))
    await session.delete(message)
    folder.total = max(0, folder.total - 1)
    await session.flush()
    return "deleted"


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


# ---- sending ---------------------------------------------------------------------------------------


@dataclass
class Upload:
    filename: str
    content_type: str
    content: bytes


def _recipients(field: str, value: str) -> list[tuple[str, str]]:
    pairs = [(n.strip(), a.strip()) for n, a in getaddresses([value]) if a.strip()]
    bad = [a for _, a in pairs if "@" not in a or " " in a or a.count("@") != 1]
    if bad:
        raise ValidationFailed("Check the addresses", errors=[field_error(field, f"Not an email address: {bad[0]}")])
    return pairs


async def send(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    to: str,
    cc: str,
    bcc: str,
    subject: str,
    body: str,
    in_reply_to: uuid.UUID | None,
    forward_of: uuid.UUID | None,
    uploads: list[Upload],
) -> None:
    account = await require_account(session, user_id)
    to_list, cc_list, bcc_list = _recipients("to", to), _recipients("cc", cc), _recipients("bcc", bcc)
    everyone = [a for _, a in to_list + cc_list + bcc_list]
    if not everyone:
        raise ValidationFailed("Who is it to?", errors=[field_error("to", "Add at least one recipient", "required")])
    if len(everyone) > 50:
        raise ValidationFailed("Too many recipients", errors=[field_error("to", "At most 50 recipients")])

    msg = EmailMessage()
    msg["From"] = formataddr((account.display_name, account.email))
    if to_list:
        msg["To"] = ", ".join(formataddr(p) for p in to_list)
    if cc_list:
        msg["Cc"] = ", ".join(formataddr(p) for p in cc_list)
    if bcc_list:
        msg["Bcc"] = ", ".join(formataddr(p) for p in bcc_list)  # kept in the Sent copy, never transmitted
    msg["Subject"] = subject.strip()
    msg["Date"] = format_datetime(datetime.now(UTC))
    msg["Message-ID"] = make_msgid(domain=account.email.rsplit("@", 1)[-1])
    original: tuple[MailAccount, MailFolder, MailMessage] | None = None
    if in_reply_to:
        original = await message_for(session, user_id, in_reply_to)
        o = original[2]
        if o.message_id:
            msg["In-Reply-To"] = o.message_id
            msg["References"] = " ".join(x for x in [o.references or "", o.message_id] if x).strip()[:4000]
    msg.set_content(body)

    files = list(uploads)
    if forward_of:
        _, f_folder, f_msg = await message_for(session, user_id, forward_of)
        if f_msg.attachments:
            found: list[transport.Fetched] = []
            await _on_server(account, lambda m: found.extend(m.fetch(f_folder.path, [f_msg.uid])))
            for a in f_msg.attachments if found else []:
                if a.get("inline"):
                    continue
                part = parse.attachment(found[0].raw, a["index"])
                if part:
                    files.append(Upload(*part))
    total = sum(len(f.content) for f in files) + len(body.encode())
    if total > get_settings().mail_max_send_bytes:
        mb = get_settings().mail_max_send_bytes // (1024 * 1024)
        raise ValidationFailed("Too large to send", errors=[field_error("attachments", f"At most {mb} MB in all")])
    for f in files:
        maintype, _, subtype = (f.content_type or "application/octet-stream").partition("/")
        msg.add_attachment(
            f.content, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=f.filename
        )

    password = crypto.decrypt(account.password_encrypted)
    try:
        await _blocking(transport.send, account.username, password, msg, everyone)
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
            mailbox.set_flag(original[1].path, [original[2].uid], transport.ANSWERED, True)

    try:
        await _on_server(account, after)
    except Conflict:
        log.warning("mail.sent_copy_failed", account=str(account.id))  # it was sent; only the copy is missing
    if original is not None:
        original[2].answered = True
    await session.flush()
    if sent is not None:
        await sync_account(session, account.id, only=[sent.path])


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
