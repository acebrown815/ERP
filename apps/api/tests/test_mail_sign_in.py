"""Signing in to the ERP with the company mailbox password (ERP_MAIL_LOGIN_DOMAIN): the mail server checks it, and
the mailbox connects by itself. Runs against the in-memory mail server (ERP_MAIL_BACKEND=fake)."""

from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.modules.mail import crypto, transport
from app.modules.mail.transport import FAKE
from tests.conftest import PASSWORD, create_user, login, new_client

M = "/api/v1/mail"
MAILBOX_PASSWORD = "mailbox-Pass-1"


@pytest.fixture(autouse=True)
def mail_domain(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    FAKE.reset()
    monkeypatch.setattr(get_settings(), "mail_login_domain", "chonryong.com")
    yield


async def signed_in(email: str, password: str) -> tuple[httpx.AsyncClient, httpx.Response]:
    client = new_client()
    return client, await login(client, email, password)


async def stored_password() -> str:
    async with SessionLocal() as s:
        token = (await s.execute(text("SELECT password_encrypted FROM mail_accounts"))).scalar_one()
    return crypto.decrypt(token)


async def test_signing_in_with_the_mailbox_password_connects_the_mailbox() -> None:
    await create_user("alice@chonryong.com", "employee", name="Alice")
    FAKE.user("alice@chonryong.com", MAILBOX_PASSWORD)  # her mailbox exists, with its own password

    client, res = await signed_in("alice@chonryong.com", MAILBOX_PASSWORD)
    assert res.status_code == 200, res.text
    assert res.json()["password_from_mailbox"] is True
    account = (await client.get(f"{M}/account")).json()["account"]
    assert account["email"] == "alice@chonryong.com" and account["signs_in_with_erp"] is True
    assert account["display_name"] == "Alice"
    assert await stored_password() == MAILBOX_PASSWORD

    # Nothing to set up: the mail is there.
    await client.post(f"{M}/sync")
    items = (await client.get(f"{M}/messages")).json()["items"]
    assert [m["subject"] for m in items] == ["Welcome to your mailbox"]
    # It can't be removed or have its password changed in the ERP: it is the sign-in.
    assert (await client.delete(f"{M}/account")).status_code == 409
    change = await client.post(
        "/api/v1/auth/change-password", json={"current_password": MAILBOX_PASSWORD, "new_password": "something-else-1"}
    )
    assert change.status_code == 422 and change.json()["errors"][0]["code"] == "managed_by_mailbox"
    await client.aclose()


async def test_the_mail_server_decides_once_the_mailbox_is_the_sign_in() -> None:
    await create_user("alice@chonryong.com", "employee")
    FAKE.user("alice@chonryong.com", MAILBOX_PASSWORD)
    first, _ = await signed_in("alice@chonryong.com", MAILBOX_PASSWORD)

    # The password is changed in Namecheap: the new one works, the old one no longer does.
    FAKE.users["alice@chonryong.com"].password = "changed-In-Mail-2"
    old, res = await signed_in("alice@chonryong.com", MAILBOX_PASSWORD)
    assert res.status_code == 401
    new, res = await signed_in("alice@chonryong.com", "changed-In-Mail-2")
    assert res.status_code == 200
    assert await stored_password() == "changed-In-Mail-2"
    # Their original ERP password doesn't get round it either.
    erp, res = await signed_in("alice@chonryong.com", PASSWORD)
    assert res.status_code == 401
    for c in (first, old, new, erp):
        await c.aclose()


async def test_while_the_mail_server_is_down_the_last_good_password_works(monkeypatch: pytest.MonkeyPatch) -> None:
    await create_user("alice@chonryong.com", "employee")
    FAKE.user("alice@chonryong.com", MAILBOX_PASSWORD)
    c, _ = await signed_in("alice@chonryong.com", MAILBOX_PASSWORD)
    await c.aclose()

    def down(*_: object) -> None:
        raise transport.MailServerError("unreachable")

    monkeypatch.setattr(transport, "connect", down)
    c, res = await signed_in("alice@chonryong.com", MAILBOX_PASSWORD)
    assert res.status_code == 200
    await c.aclose()
    c, res = await signed_in("alice@chonryong.com", "a-wrong-guess-1")
    assert res.status_code == 401
    await c.aclose()


async def test_before_their_mailbox_exists_the_erp_password_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    await create_user("bob@chonryong.com", "employee")

    def no_mailbox(*_: object) -> None:
        raise transport.LoginFailed("refused")

    monkeypatch.setattr(transport, "connect", no_mailbox)
    c, res = await signed_in("bob@chonryong.com", PASSWORD)
    assert res.status_code == 200
    assert (await c.get(f"{M}/account")).json()["account"] is None
    await c.aclose()


async def test_only_the_company_domain_and_known_users(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real = transport.connect

    def counting(username: str, password: str) -> transport.Mailbox:
        calls.append(username)
        return real(username, password)

    monkeypatch.setattr(transport, "connect", counting)
    await create_user("partner@example.com", "employee")
    c, res = await signed_in("partner@example.com", PASSWORD)  # another domain: the ERP password, as before
    assert res.status_code == 200 and res.json()["password_from_mailbox"] is False
    await c.aclose()
    c, res = await signed_in("nobody@chonryong.com", MAILBOX_PASSWORD)  # not an ERP user: never asked
    assert res.status_code == 401
    await c.aclose()
    assert calls == []


async def test_off_without_a_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "mail_login_domain", "")
    await create_user("alice@chonryong.com", "employee")
    FAKE.user("alice@chonryong.com", MAILBOX_PASSWORD)
    c, res = await signed_in("alice@chonryong.com", MAILBOX_PASSWORD)
    assert res.status_code == 401  # the ERP's own password only
    c2, res = await signed_in("alice@chonryong.com", PASSWORD)
    assert res.status_code == 200 and res.json()["password_from_mailbox"] is False
    await c.aclose()
    await c2.aclose()
