"""Notifications by email too: the sender an administrator saves (an alias of a mailbox), each person's choice, and
the worker's job deciding once on each notification. Runs against the in-memory mail server (ERP_MAIL_BACKEND=fake)."""

import uuid
from datetime import UTC, datetime, timedelta
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

import httpx
import pytest
from sqlalchemy import select, update

from app.core.db import SessionLocal
from app.modules.calendar import api as calendar
from app.modules.calendar.models import Notification
from app.modules.mail import alerts
from app.modules.mail.transport import FAKE, sample_message
from tests.conftest import ClientFactory

S = "/api/v1/settings/notifications"
P = "/api/v1/notifications/email"
SENDER = {
    "enabled": True,
    "from_address": "notifications@chonryong.com",
    "from_name": "ChonRyong ERP",
    "username": "admin@chonryong.com",
    "password": "mailbox-password-1",
}


@pytest.fixture(autouse=True)
def fresh_server() -> None:
    FAKE.reset()


def _sent() -> list[tuple[str, list[str], EmailMessage]]:
    parser = BytesParser(_class=EmailMessage, policy=policy.default)
    return [(user, to, parser.parsebytes(raw)) for user, to, raw in FAKE.sent]


async def _notify(user_id: str, kind: str, title: str, *, age: timedelta, read: bool = False) -> uuid.UUID:
    async with SessionLocal() as s:
        await calendar.notify(
            s,
            user_id=uuid.UUID(user_id),
            kind=kind,
            title=title,
            body=f"About {title}",
            link="/calendar/me",
            dedupe_key=f"{kind}:{title}:{uuid.uuid4()}",
        )
        row = (await s.execute(select(Notification).where(Notification.title == title))).scalar_one()
        row.created_at = datetime.now(UTC) - age
        if read:
            row.read_at = datetime.now(UTC)
        await s.commit()
        return row.id


async def _states() -> dict[str, str | None]:
    async with SessionLocal() as s:
        return {n.title: n.email_state for n in (await s.execute(select(Notification))).scalars()}


async def _email(c: httpx.AsyncClient) -> str:
    return str((await c.get("/api/v1/auth/me")).json()["email"])


async def _run() -> int:
    async with SessionLocal() as s:
        sent = await alerts.email_due(s)
        await s.commit()
        return sent


async def test_administrators_set_up_the_sender_and_never_see_its_password(
    admin: httpx.AsyncClient, client_as: ClientFactory
) -> None:
    blank = (await admin.get(S)).json()
    assert blank["enabled"] is False and blank["from_address"].startswith("notifications@")
    assert blank["has_password"] is False
    # On needs a password; addresses must be addresses.
    assert (await admin.put(S, json={**SENDER, "password": None})).status_code == 422
    assert (await admin.put(S, json={**SENDER, "from_address": "notifications"})).status_code == 422
    saved = await admin.put(S, json=SENDER)
    assert saved.status_code == 200, saved.text
    assert saved.json()["has_password"] is True and "mailbox-password-1" not in saved.text
    # Kept when not sent again; dropped when the mailbox it belongs to changes.
    again = (await admin.put(S, json={**SENDER, "password": None, "version": saved.json()["version"]})).json()
    assert again["has_password"] is True

    employee = await client_as("employee")
    assert (await employee.get(S)).status_code == 403
    assert (await employee.put(S, json=SENDER)).status_code == 403
    assert (await employee.post(f"{S}/test")).status_code == 403

    # The test email: signed in as the mailbox, sent as its alias, to the administrator.
    test = (await admin.post(f"{S}/test")).json()
    assert test["ok"] is True, test
    [(user, to, msg)] = _sent()
    assert user == "admin@chonryong.com" and to == [await _email(admin)]
    assert msg["From"] == "ChonRyong ERP <notifications@chonryong.com>" and msg["Auto-Submitted"] == "auto-generated"

    # A wrong password shows on the page.
    await admin.put(S, json={**SENDER, "password": "wrong-password", "version": again["version"]})
    failed = (await admin.post(f"{S}/test")).json()
    assert failed["ok"] is False and "refused" in failed["message"]
    assert (await admin.get(S)).json()["last_error"]


async def test_unread_notifications_are_emailed_once_after_ten_minutes(
    admin: httpx.AsyncClient, client_as: ClientFactory
) -> None:
    bob = await client_as("employee")
    bob_id, bob_email = bob.user_id, await _email(bob)  # type: ignore[attr-defined]
    await _notify(bob_id, "leave_approved", "Old, sender off", age=timedelta(minutes=30))
    assert await _run() == 0  # no sender yet: decided, never sent later
    assert (await _states())["Old, sender off"] == "skipped"

    await admin.put(S, json=SENDER)
    await _notify(bob_id, "leave_approved", "Leave approved", age=timedelta(minutes=11))
    await _notify(bob_id, "task_due", "Task due", age=timedelta(minutes=15))
    await _notify(bob_id, "event_reminder", "Already read", age=timedelta(minutes=12), read=True)
    await _notify(bob_id, "watchlist", "Watchlist finding", age=timedelta(minutes=12))  # off unless chosen
    await _notify(bob_id, "mail_new", "New email", age=timedelta(minutes=12))  # an email already
    await _notify(bob_id, "event_reminder", "Too old", age=timedelta(hours=3))
    await _notify(bob_id, "event_reminder", "Too new", age=timedelta(minutes=2))

    assert await _run() == 1  # both of Bob's in one email
    [(_, to, msg)] = _sent()
    assert to == [bob_email]
    assert msg["Subject"] == "2 new notifications"
    plain = msg.get_body(preferencelist=("plain",))
    assert plain is not None
    text = plain.get_content()
    assert "Leave approved" in text and "Task due" in text and "Watchlist" not in text
    states = await _states()
    assert states["Leave approved"] == states["Task due"] == "sent"
    for title in ("Already read", "Watchlist finding", "New email", "Too old"):
        assert states[title] == "skipped", title
    assert states["Too new"] is None  # its turn comes

    assert await _run() == 0 and len(FAKE.sent) == 1  # never twice
    assert (await admin.get(S)).json()["last_sent_at"] is not None


async def test_each_person_chooses_what_they_get_by_email(admin: httpx.AsyncClient, client_as: ClientFactory) -> None:
    await admin.put(S, json=SENDER)
    bob = await client_as("employee")
    mine = (await bob.get(P)).json()
    assert mine["sender_on"] is True and mine["email"] == await _email(bob)
    on = {g["key"]: g["on"] for g in mine["groups"]}
    assert on == {
        "leave": True,
        "reminders": True,
        "weekly_reports": True,
        "system": True,
        "watchlist": False,
        "company_brief": True,
    }
    assert (await bob.put(P, json={"groups": {"nonsense": True}})).status_code == 422
    changed = (await bob.put(P, json={"groups": {"reminders": False, "watchlist": True}})).json()
    assert {g["key"]: g["on"] for g in changed["groups"]}["reminders"] is False

    await _notify(bob.user_id, "event_reminder", "Meeting soon", age=timedelta(minutes=11))  # type: ignore[attr-defined]
    await _notify(bob.user_id, "watchlist", "Finding", age=timedelta(minutes=11))  # type: ignore[attr-defined]
    assert await _run() == 1
    assert (await _states()) == {"Meeting soon": "skipped", "Finding": "sent"}


async def test_a_deactivated_person_gets_no_email_and_mail_from_the_sender_rings_no_bell(
    admin: httpx.AsyncClient, client_as: ClientFactory
) -> None:
    await admin.put(S, json=SENDER)
    gone = await client_as("employee")
    await _notify(gone.user_id, "leave_approved", "For someone gone", age=timedelta(minutes=11))  # type: ignore[attr-defined]
    async with SessionLocal() as s:
        from app.modules.auth.models import User

        gone_id = uuid.UUID(gone.user_id)  # type: ignore[attr-defined]
        await s.execute(update(User).where(User.id == gone_id).values(is_active=False))
        await s.commit()
    assert await _run() == 0
    assert (await _states())["For someone gone"] == "skipped"

    # A notification email arriving in someone's ERP Mail doesn't ring their bell again; other mail still does.
    alice = await client_as("employee")
    put = await alice.put(
        "/api/v1/mail/account",
        json={"email": "alice@chonryong.com", "password": "pw-alice-123", "display_name": "Alice"},
    )
    assert put.status_code == 200, put.text
    FAKE.deliver(
        "alice@chonryong.com",
        sample_message(
            "alice@chonryong.com", "Leave approved", "x", sender="ChonRyong ERP <notifications@chonryong.com>"
        ),
    )
    FAKE.deliver("alice@chonryong.com", sample_message("alice@chonryong.com", "Invoice", "y"))
    await alice.post("/api/v1/mail/sync")
    notes = (await alice.get("/api/v1/notifications")).json()["items"]
    assert [n["title"] for n in notes if n["kind"] == "mail_new"] == ["New email from Chonryong Team"]
