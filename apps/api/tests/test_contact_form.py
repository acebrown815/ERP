"""The website's contact form: emailed to ERP_CONTACT_EMAIL through the notification sender, Reply-To the visitor,
no sign-in, limited per IP address. Runs against the in-memory mail server (ERP_MAIL_BACKEND=fake)."""

from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

import httpx
import pytest

from app.core.config import get_settings
from app.modules.mail.transport import FAKE
from tests.conftest import new_client

C = "/api/v1/public/contact"
SENDER = {
    "enabled": True,
    "from_address": "notifications@chonryong.com",
    "from_name": "ChonRyong ERP",
    "username": "admin@chonryong.com",
    "password": "mailbox-password-1",
}
FORM = {
    "name": "Jane Smith",
    "email": "jane@example.com",
    "service": "AI & automation",
    "budget": "$10k–$25k",
    "message": "We need a support assistant <b>for</b> our product.",
}


@pytest.fixture(autouse=True)
def fresh_server() -> None:
    FAKE.reset()


@pytest.fixture
async def visitor() -> httpx.AsyncClient:
    async with new_client() as c:
        yield c


def _sent() -> list[tuple[str, list[str], EmailMessage]]:
    parser = BytesParser(_class=EmailMessage, policy=policy.default)
    return [(user, to, parser.parsebytes(raw)) for user, to, raw in FAKE.sent]


async def test_an_inquiry_is_emailed_to_the_contact_address(
    admin: httpx.AsyncClient, visitor: httpx.AsyncClient
) -> None:
    assert (await admin.put("/api/v1/settings/notifications", json=SENDER)).status_code == 200
    res = await visitor.post(C, json=FORM)
    assert res.status_code == 204, res.text
    [(user, to, msg)] = _sent()
    assert user == "admin@chonryong.com" and to == [get_settings().contact_email] == ["contact@chonryong.com"]
    assert msg["From"] == "Jane Smith via website <notifications@chonryong.com>"
    assert msg["Reply-To"] == "Jane Smith <jane@example.com>"
    assert msg["Subject"] == "Project inquiry: AI & automation from Jane Smith"
    text = msg.get_body(("plain",)).get_content()
    assert "Budget: $10k–$25k" in text and "support assistant <b>for</b>" in text
    assert "&lt;b&gt;for&lt;/b&gt;" in msg.get_body(("html",)).get_content()  # escaped in the HTML part


async def test_visitors_cannot_add_headers(admin: httpx.AsyncClient, visitor: httpx.AsyncClient) -> None:
    await admin.put("/api/v1/settings/notifications", json=SENDER)
    res = await visitor.post(C, json={**FORM, "name": "Jane\r\nBcc: x@evil.test", "service": "Partnership\nX: y"})
    assert res.status_code == 204, res.text
    [(_, to, msg)] = _sent()
    assert to == ["contact@chonryong.com"] and msg["Bcc"] is None and msg["X"] is None
    assert msg["Subject"] == "Partnership inquiry from Jane Bcc: x@evil.test"


async def test_bad_input_is_refused_and_bots_get_nowhere(admin: httpx.AsyncClient, visitor: httpx.AsyncClient) -> None:
    await admin.put("/api/v1/settings/notifications", json=SENDER)
    assert (await visitor.post(C, json={**FORM, "email": "not-an-email"})).status_code == 422
    assert (await visitor.post(C, json={**FORM, "message": "short"})).status_code == 422
    assert (await visitor.post(C, json={**FORM, "name": ""})).status_code == 422
    assert (await visitor.post(C, json={**FORM, "website": "http://spam.test"})).status_code == 204
    assert _sent() == []


async def test_without_a_sender_the_form_says_it_could_not_send(visitor: httpx.AsyncClient) -> None:
    res = await visitor.post(C, json=FORM)
    assert res.status_code == 503 and "couldn't send" in res.json()["detail"]
    assert _sent() == []


async def test_a_mail_server_failure_is_reported(admin: httpx.AsyncClient, visitor: httpx.AsyncClient) -> None:
    # The mailbox password changed since it was saved.
    await admin.put("/api/v1/settings/notifications", json={**SENDER, "password": "wrong-password"})
    assert (await visitor.post(C, json=FORM)).status_code == 503


async def test_one_address_is_limited_per_hour(admin: httpx.AsyncClient, visitor: httpx.AsyncClient) -> None:
    await admin.put("/api/v1/settings/notifications", json=SENDER)
    limit = get_settings().contact_max_per_hour
    for _ in range(limit):
        assert (await visitor.post(C, json=FORM)).status_code == 204
    assert (await visitor.post(C, json=FORM)).status_code == 429
    assert len(_sent()) == limit
