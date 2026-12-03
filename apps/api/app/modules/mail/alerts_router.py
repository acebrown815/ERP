"""Notifications by email: the sender (Settings -> Notifications, administrators) and each person's own choice of
which notifications they get by email (the bell -> Email settings). The sender's password is never returned."""

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session
from app.modules.auth.api import CurrentUser, current_user, require
from app.modules.mail import alerts

router = APIRouter(tags=["notifications"])

Admin = Depends(require("settings.manage"))


class NotificationSenderOut(BaseModel):
    enabled: bool
    from_address: str
    from_name: str
    username: str  # the mailbox it signs in to
    has_password: bool
    last_sent_at: datetime | None
    last_error: str | None
    last_error_at: datetime | None
    links_to: str | None  # the site address links in the emails start with (None: no links)
    version: int | None


class NotificationSenderIn(BaseModel):
    version: int | None = None
    enabled: bool
    from_address: str = Field(max_length=254)
    from_name: str = Field(default="", max_length=200)
    username: str = Field(max_length=254)
    password: str | None = Field(default=None, max_length=500)  # None: keep the saved one; "": remove it


class NotificationSenderTestOut(BaseModel):
    ok: bool
    message: str


async def _sender_out(session: AsyncSession) -> NotificationSenderOut:
    row = await alerts.sender_row(session)
    domain = get_settings().mail_login_domain or "chonryong.com"
    return NotificationSenderOut(
        enabled=bool(row and row.enabled),
        from_address=row.from_address if row else f"notifications@{domain}",
        from_name=row.from_name if row else "",
        username=row.username if row else f"admin@{domain}",
        has_password=bool(row and row.password_encrypted),
        last_sent_at=row.last_sent_at if row else None,
        last_error=row.last_error if row else None,
        last_error_at=row.last_error_at if row else None,
        links_to=get_settings().public_url.rstrip("/") or None,
        version=row.version if row else None,
    )


@router.get("/settings/notifications", response_model=NotificationSenderOut)
async def get_sender(_: CurrentUser = Admin, session: AsyncSession = Depends(get_session)) -> NotificationSenderOut:
    return await _sender_out(session)


@router.put("/settings/notifications", response_model=NotificationSenderOut)
async def save_sender(
    body: NotificationSenderIn, user: CurrentUser = Admin, session: AsyncSession = Depends(get_session)
) -> NotificationSenderOut:
    await alerts.save_sender(
        session,
        actor_id=user.id,
        version=body.version,
        enabled=body.enabled,
        from_address=body.from_address,
        from_name=body.from_name,
        username=body.username,
        password=body.password,
    )
    await session.commit()
    return await _sender_out(session)


@router.post("/settings/notifications/test", response_model=NotificationSenderTestOut)
async def test_sender(
    user: CurrentUser = Admin, session: AsyncSession = Depends(get_session)
) -> NotificationSenderTestOut:
    """Sends a sample notification email to the administrator's own address."""
    result = await alerts.send_test(session, user.id)
    await session.commit()
    return NotificationSenderTestOut(ok=result.ok, message=result.message)


class EmailGroupOut(BaseModel):
    key: str
    label: str
    description: str
    on: bool


class EmailPrefsOut(BaseModel):
    email: str  # where they go
    sender_on: bool  # an administrator switched notification emails on
    groups: list[EmailGroupOut]


class EmailPrefsIn(BaseModel):
    groups: dict[str, bool]


async def _prefs_out(session: AsyncSession, user: CurrentUser) -> EmailPrefsOut:
    chosen = await alerts.prefs(session, user.id)
    row = await alerts.sender_row(session)
    return EmailPrefsOut(
        email=user.email,
        sender_on=bool(row and row.enabled),
        groups=[
            EmailGroupOut(key=g.key, label=g.label, description=g.description, on=chosen[g.key]) for g in alerts.GROUPS
        ],
    )


@router.get("/notifications/email", response_model=EmailPrefsOut)
async def get_email_prefs(
    user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> EmailPrefsOut:
    return await _prefs_out(session, user)


@router.put("/notifications/email", response_model=EmailPrefsOut)
async def save_email_prefs(
    body: EmailPrefsIn, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> EmailPrefsOut:
    await alerts.save_prefs(session, user.id, body.groups)
    await session.commit()
    return await _prefs_out(session, user)
