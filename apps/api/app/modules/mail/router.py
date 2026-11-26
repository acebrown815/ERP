import json
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import SessionLocal, get_session
from app.core.errors import Conflict, NotFound, ValidationFailed, field_error
from app.core.pagination import Page, PageParams, page_params, paginate
from app.modules.auth.api import CurrentUser, current_user
from app.modules.employees import api as employees
from app.modules.mail import service
from app.modules.mail.models import MailAccount, MailFolder, MailMessage

router = APIRouter(tags=["mail"])


# ---- schemas ---------------------------------------------------------------------------------------


class MailServerOut(BaseModel):
    imap: str
    smtp: str


class MailAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    email: str
    display_name: str
    username: str
    status: str
    last_error: str | None
    last_synced_at: datetime | None
    signature: str
    signs_in_with_erp: bool = False  # connected at ERP sign-in: no password or removal here


class MailboxOut(BaseModel):
    account: MailAccountOut | None
    server: MailServerOut


class MailConnectIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=500)
    display_name: str = Field(min_length=1, max_length=200)
    username: str | None = Field(default=None, max_length=254)  # only if the sign-in isn't the address
    signature: str = Field(default="", max_length=5000)


class MailSettingsIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=200)
    signature: str = Field(default="", max_length=5000)


class MailFolderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    role: str | None
    unread: int
    total: int


class MailAddressOut(BaseModel):
    name: str
    email: str


class MailAttachmentOut(BaseModel):
    index: int
    filename: str
    content_type: str
    size: int
    inline: bool


class MailMessageRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    folder_id: uuid.UUID
    subject: str
    from_name: str
    from_addr: str
    to_addrs: list[MailAddressOut]
    sent_at: datetime
    seen: bool
    flagged: bool
    answered: bool
    snippet: str
    has_attachments: bool = False


class MailMessageOut(MailMessageRow):
    cc_addrs: list[MailAddressOut]
    bcc_addrs: list[MailAddressOut]  # only in your own copies (Sent, Drafts)
    reply_to: list[MailAddressOut]
    message_id: str | None
    body_text: str
    body_html: str
    attachments: list[MailAttachmentOut]
    folder_role: str | None
    thread: list[MailMessageRow]


class MailFlagsIn(BaseModel):
    seen: bool | None = None
    flagged: bool | None = None


class MailMoveIn(BaseModel):
    folder_id: uuid.UUID


class MailComposeIn(BaseModel):
    to: str = Field(default="", max_length=5000)
    cc: str = Field(default="", max_length=5000)
    bcc: str = Field(default="", max_length=5000)
    subject: str = Field(default="", max_length=998)
    body: str = Field(default="", max_length=1_000_000)
    in_reply_to: uuid.UUID | None = None  # the email being answered
    forward_of: uuid.UUID | None = None  # the email being forwarded: its attachments go along
    draft_id: uuid.UUID | None = None  # the draft this continues: replaced when saving again, removed once sent
    keep_attachments: list[int] | None = Field(default=None, max_length=200)  # of the draft's; None: all


class MailDraftOut(BaseModel):
    id: uuid.UUID
    attachments: list[MailAttachmentOut]


class MailBulkIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    action: Literal["read", "unread", "star", "unstar", "move", "archive", "spam", "not_spam", "trash"]
    folder_id: uuid.UUID | None = None  # for "move"


class MailBulkOut(BaseModel):
    count: int
    moved_to: str | None
    deleted: int


def _server() -> MailServerOut:
    s = get_settings()
    return MailServerOut(imap=f"{s.mail_imap_host}:{s.mail_imap_port}", smtp=f"{s.mail_smtp_host}:{s.mail_smtp_port}")


def _row(m: MailMessage) -> MailMessageRow:
    row = MailMessageRow.model_validate(m)
    row.has_attachments = any(not a.get("inline") for a in m.attachments)
    return row


def _account_out(account: MailAccount, user: CurrentUser) -> MailAccountOut:
    out = MailAccountOut.model_validate(account)
    out.signs_in_with_erp = service.signs_in_with_mailbox(account, user.email)
    return out


async def _sync_later(account_id: uuid.UUID) -> None:
    async with SessionLocal() as session:
        await service.sync_account(session, account_id)
        await session.commit()


# ---- the mailbox -----------------------------------------------------------------------------------


@router.get("/mail/account", response_model=MailboxOut)
async def get_mailbox(user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)) -> Any:
    account = await service.account_for(session, user.id)
    return MailboxOut(account=_account_out(account, user) if account else None, server=_server())


@router.put("/mail/account", response_model=MailAccountOut)
async def connect_mailbox(
    body: MailConnectIn,
    background: BackgroundTasks,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> MailAccountOut:
    """Connect your mailbox (or change its password). The mail is copied in the background."""
    account = await service.connect_account(
        session,
        user_id=user.id,
        email=str(body.email),
        password=body.password,
        display_name=body.display_name.strip(),
        username=body.username,
    )
    account.signature = body.signature
    await session.commit()
    background.add_task(_sync_later, account.id)
    return _account_out(account, user)


@router.patch("/mail/account", response_model=MailAccountOut)
async def update_mailbox(
    body: MailSettingsIn, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> MailAccountOut:
    account = await service.require_account(session, user.id)
    account.display_name, account.signature = body.display_name.strip(), body.signature
    await session.commit()
    return _account_out(account, user)


@router.delete("/mail/account", status_code=204)
async def disconnect_mailbox(
    user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> None:
    """Remove the mailbox from the ERP. The mail stays on the mail server."""
    account = await service.require_account(session, user.id)
    if service.signs_in_with_mailbox(account, user.email):
        raise Conflict("This mailbox is your ERP sign-in: it connects again every time you sign in")
    await service.disconnect(session, user.id)
    await session.commit()


@router.post("/mail/sync", response_model=MailAccountOut)
async def sync_now(
    user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> MailAccountOut:
    account = await service.require_account(session, user.id)
    await service.sync_account(session, account.id)
    await session.commit()
    await session.refresh(account)
    return _account_out(account, user)


@router.get("/mail/folders", response_model=list[MailFolderOut])
async def list_folders(
    user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> list[MailFolder]:
    return await service.folders(session, await service.require_account(session, user.id))


# ---- messages --------------------------------------------------------------------------------------


@router.get("/mail/messages", response_model=Page[MailMessageRow])
async def list_messages(
    params: PageParams = Depends(page_params),
    folder_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    unread: bool = False,
    flagged: bool = False,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Page[MailMessageRow]:
    """A folder's emails, newest first. With `q` and no folder, a search of the whole mailbox; with `flagged` and no
    folder, Starred: the starred emails of every folder except Spam and Trash."""
    account = await service.require_account(session, user.id)
    not_in: list[uuid.UUID] = []
    if folder_id is None and not q:
        if flagged:
            not_in = [f.id for f in await service.folders(session, account) if f.role in ("junk", "trash")]
        else:
            inbox = await service.folder_by_role(session, account, "inbox")
            folder_id = inbox.id if inbox else None
    stmt = service.list_stmt(account, folder_id=folder_id, q=q, unread=unread, flagged=flagged, not_in=not_in)
    rows, total = await paginate(session, stmt, params)
    return Page(items=[_row(r) for r in rows], total=total, page=params.page, page_size=params.page_size)


@router.get("/mail/messages/{message_id}", response_model=MailMessageOut)
async def read_message(
    message_id: uuid.UUID, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> MailMessageOut:
    """Opening an email marks it read, here and on the mail server."""
    _, folder, message = await service.message_for(session, user.id, message_id)
    if not message.seen:
        await service.set_flags(session, user.id, message_id, seen=True, flagged=None)
        await session.commit()
    out = MailMessageOut(
        **_row(message).model_dump(),
        cc_addrs=[MailAddressOut(**a) for a in message.cc_addrs],
        bcc_addrs=[MailAddressOut(**a) for a in message.bcc_addrs],
        reply_to=[MailAddressOut(**a) for a in message.reply_to],
        message_id=message.message_id,
        body_text=message.body_text,
        body_html=message.body_html,
        attachments=[MailAttachmentOut(**a) for a in message.attachments],
        folder_role=folder.role,
        thread=[_row(m) for m in await service.thread(session, message) if m.id != message.id],
    )
    return out


@router.post("/mail/messages/{message_id}/flags", response_model=MailMessageRow)
async def flag_message(
    message_id: uuid.UUID,
    body: MailFlagsIn,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> MailMessageRow:
    message = await service.set_flags(session, user.id, message_id, seen=body.seen, flagged=body.flagged)
    await session.commit()
    return _row(message)


@router.post("/mail/messages/{message_id}/move", response_model=MailFolderOut)
async def move_message(
    message_id: uuid.UUID,
    body: MailMoveIn,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> MailFolder:
    target = await service.move(session, user.id, message_id, to_folder_id=body.folder_id)
    await session.commit()
    return target


@router.post("/mail/messages/bulk", response_model=MailBulkOut)
async def bulk_action(
    body: MailBulkIn, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> MailBulkOut:
    """One action on several emails: mark read or unread, star, move, archive, spam, or Trash (which deletes for
    good the ones already in Trash)."""
    result = await service.bulk(session, user.id, body.ids, body.action, to_folder_id=body.folder_id)
    await session.commit()
    return MailBulkOut(count=result.count, moved_to=result.moved_to, deleted=result.deleted)


@router.delete("/mail/messages/{message_id}")
async def delete_message(
    message_id: uuid.UUID, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> dict[str, str]:
    """To Trash; from Trash, deleted for good."""
    result = await service.delete_message(session, user.id, message_id)
    await session.commit()
    return {"result": result}


@router.get("/mail/messages/{message_id}/attachments/{index}")
async def download_attachment(
    message_id: uuid.UUID,
    index: int,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    filename, _, content = await service.attachment(session, user.id, message_id, index)
    safe = "".join(c for c in filename if c.isprintable() and c not in '"\\/') or "attachment"
    # Always a download, never shown in the browser: an attachment is untrusted content.
    return Response(
        content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(safe)}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


async def _compose_form(message: str, files: list[UploadFile] | None) -> tuple[service.Compose, list[service.Upload]]:
    try:
        body = MailComposeIn.model_validate(json.loads(message))
    except (ValidationError, json.JSONDecodeError) as exc:
        raise ValidationFailed("Invalid email", errors=[field_error("message", "Not a valid email")]) from exc
    limit = get_settings().mail_max_send_bytes
    uploads: list[service.Upload] = []
    for f in files or []:
        content = await f.read(limit + 1)
        if len(content) > limit:
            raise ValidationFailed(
                "Too large to send", errors=[field_error("attachments", "An attachment is too large")]
            )
        uploads.append(
            service.Upload(f.filename or "attachment", f.content_type or "application/octet-stream", content)
        )
    return service.Compose(**body.model_dump()), uploads


@router.post("/mail/send", status_code=204)
async def send_message(
    message: Annotated[str, Form(description="MailComposeIn as JSON")],
    files: Annotated[list[UploadFile] | None, File()] = None,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    """Send an email (multipart: `message` as JSON, plus any attachments as `files`). A copy goes to Sent; the
    draft it was written from, if any, is removed."""
    compose, uploads = await _compose_form(message, files)
    await service.send(session, user_id=user.id, compose=compose, uploads=uploads)
    await session.commit()


@router.post("/mail/drafts", response_model=MailDraftOut)
async def save_draft(
    message: Annotated[str, Form(description="MailComposeIn as JSON")],
    files: Annotated[list[UploadFile] | None, File()] = None,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> MailDraftOut:
    """Save an unfinished email to Drafts on the mail server. With `draft_id`, it replaces that earlier save:
    the new files are added to the `keep_attachments` of the earlier one."""
    compose, uploads = await _compose_form(message, files)
    saved = await service.save_draft(session, user_id=user.id, compose=compose, uploads=uploads)
    await session.commit()
    return MailDraftOut(id=saved.id, attachments=[MailAttachmentOut(**a) for a in saved.attachments])


@router.get("/mail/contacts", response_model=list[MailAddressOut])
async def suggest_contacts(
    q: Annotated[str, Query(min_length=1, max_length=100)],
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[dict[str, str]]:
    account = await service.account_for(session, user.id)
    if account is None:
        raise NotFound("Connect your mailbox first")
    colleagues = [(e.full_name, e.email) for e in await employees.active_in(session) if e.email]
    return await service.contacts(session, account, q, colleagues)
