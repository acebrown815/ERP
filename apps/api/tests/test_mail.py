"""Mail: connecting a mailbox, the copy kept in step with the server, reading, flags, moving, deleting, sending, and
privacy. Runs against the in-memory server in mail/transport.py (ERP_MAIL_BACKEND=fake, set in conftest)."""

import json
from email.message import EmailMessage
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text, update

from app.core.db import SessionLocal
from app.modules.mail import parse, service, transport
from app.modules.mail.transport import FAKE, sample_message
from tests.conftest import ClientFactory

M = "/api/v1/mail"
PASSWORD = "mailbox-password-1"


@pytest.fixture(autouse=True)
def fresh_server() -> None:
    FAKE.reset()


async def connect(c: httpx.AsyncClient, email: str, name: str = "Someone") -> httpx.Response:
    return await c.put(f"{M}/account", json={"email": email, "password": PASSWORD, "display_name": name})


async def folders(c: httpx.AsyncClient) -> dict[str, dict]:
    return {f["role"]: f for f in (await c.get(f"{M}/folders")).json()}


async def inbox(c: httpx.AsyncClient) -> list[dict]:
    return (await c.get(f"{M}/messages")).json()["items"]


async def in_folder(c: httpx.AsyncClient, role: str) -> list[dict]:
    fid = (await folders(c))[role]["id"]
    return (await c.get(f"{M}/messages", params={"folder_id": fid})).json()["items"]


async def send(
    c: httpx.AsyncClient, files: list[tuple[str, bytes, str]] | None = None, **fields: object
) -> httpx.Response:
    return await c.post(
        f"{M}/send",
        data={"message": json.dumps(fields)},
        files=[("files", f) for f in files or []] or None,
    )


@pytest.fixture
async def alice(client_as: ClientFactory) -> httpx.AsyncClient:
    c = await client_as("employee")
    assert (await connect(c, "alice@chonryong.com", "Alice")).status_code == 200
    return c


# ---- parsing and cleaning --------------------------------------------------------------------------


def test_incoming_html_is_cleaned() -> None:
    msg = EmailMessage()
    msg["From"] = "Eve <eve@example.com>"
    msg["Subject"] = "Hi"
    msg.set_content("plain")
    msg.add_alternative(
        "<html><head><title>T</title><style>p{color:red}</style><script>alert(1)</script></head><body>"
        '<p onclick="steal()" style="font-weight:bold">Hello</p>'
        '<a href="javascript:alert(1)">bad</a><a href="https://example.com">good</a>'
        '<img src="x" onerror="alert(1)"><iframe src="https://evil"></iframe><form><input></form>'
        '<img src="cid:logo"></body></html>',
        subtype="html",
    )
    msg.get_payload()[1].add_related(b"\x89PNG fake", maintype="image", subtype="png", cid="<logo>")  # type: ignore[union-attr]
    p = parse.parse(msg.as_bytes())
    assert "<script" not in p.html and "alert(1)" not in p.html.replace("javascript", "")
    assert "onclick" not in p.html and "onerror" not in p.html and "<iframe" not in p.html and "<form" not in p.html
    assert "javascript:" not in p.html
    assert 'href="https://example.com"' in p.html and "noopener" in p.html
    assert "<style>p{color:red}</style>" in p.html and 'style="font-weight:bold"' in p.html
    assert "<title>" not in p.html and ">T<" not in p.html
    assert "data:image/png;base64," in p.html  # the inline image is embedded
    assert p.sender and p.sender.email == "eve@example.com"
    assert [a["inline"] for a in p.attachments] == [True]


def test_attachments_and_threads() -> None:
    msg = EmailMessage()
    msg["From"] = "a@example.com"
    msg["Subject"] = "Re: Quote"
    msg["Message-ID"] = "<3@x>"
    msg["In-Reply-To"] = "<2@x>"
    msg["References"] = "<1@x> <2@x>"
    msg.set_content("See attached")
    msg.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="quote.pdf")
    raw = msg.as_bytes()
    p = parse.parse(raw)
    assert p.thread_key == "<1@x>"
    assert p.text.strip() == "See attached" and p.snippet == "See attached"
    [a] = p.attachments
    assert (a["filename"], a["content_type"], a["size"], a["inline"]) == ("quote.pdf", "application/pdf", 8, False)
    assert parse.attachment(raw, a["index"]) == ("quote.pdf", "application/pdf", b"%PDF-1.4")


def test_a_broken_message_still_parses() -> None:
    p = parse.parse(b"From: =?bogus?Q?x?= <<<\r\nSubject: \xff\xfe odd\r\nDate: not a date\r\n\r\nbody")
    assert p.sent_at is None and "body" in p.text


# ---- connecting ------------------------------------------------------------------------------------


async def test_connecting_checks_the_password_and_stores_it_encrypted(client_as: ClientFactory) -> None:
    c = await client_as("employee")
    assert (await c.get(f"{M}/account")).json()["account"] is None
    wrong = await c.put(
        f"{M}/account", json={"email": "a@chonryong.com", "password": "wrong-password", "display_name": "A"}
    )
    assert wrong.status_code == 422 and wrong.json()["errors"][0]["field"] == "password"

    ok = await connect(c, "a@chonryong.com", "Alice")
    assert ok.status_code == 200
    async with SessionLocal() as s:
        stored = (await s.execute(text("SELECT password_encrypted FROM mail_accounts"))).scalar_one()
    assert PASSWORD.encode() not in stored
    account = (await c.get(f"{M}/account")).json()["account"]
    assert account["status"] == "ok" and account["last_synced_at"]  # synced right after connecting
    assert account["email"] == "a@chonryong.com"


async def test_the_mailbox_is_copied_with_its_folders(alice: httpx.AsyncClient) -> None:
    f = await folders(alice)
    assert list(f) == ["inbox", "drafts", "sent", "archive", "junk", "trash"]
    assert f["inbox"]["unread"] == 1 and f["inbox"]["total"] == 1
    [welcome] = await inbox(alice)
    assert welcome["subject"] == "Welcome to your mailbox" and welcome["seen"] is False


async def test_only_the_owner_can_read_a_mailbox(alice: httpx.AsyncClient, client_as: ClientFactory) -> None:
    [welcome] = await inbox(alice)
    for other in (await client_as("admin"), await client_as("employee")):
        assert (await other.get(f"{M}/messages/{welcome['id']}")).status_code == 404
        assert (await other.post(f"{M}/messages/{welcome['id']}/flags", json={"seen": True})).status_code == 404
        assert (await other.delete(f"{M}/messages/{welcome['id']}")).status_code == 404
        assert (await other.get(f"{M}/messages")).status_code == 404  # they have no mailbox of their own


# ---- reading and acting ---------------------------------------------------------------------------


async def test_opening_marks_read_on_the_server(alice: httpx.AsyncClient) -> None:
    [welcome] = await inbox(alice)
    detail = (await alice.get(f"{M}/messages/{welcome['id']}")).json()
    assert detail["seen"] is True and "Mail now works" in detail["body_text"] and "<p>" in detail["body_html"]
    assert transport.SEEN in FAKE.users["alice@chonryong.com"].folders["INBOX"].messages[1][0]
    assert (await folders(alice))["inbox"]["unread"] == 0

    flagged = (await alice.post(f"{M}/messages/{welcome['id']}/flags", json={"flagged": True, "seen": False})).json()
    assert flagged["flagged"] is True and flagged["seen"] is False
    assert FAKE.users["alice@chonryong.com"].folders["INBOX"].messages[1][0] == {transport.FLAGGED}


async def test_changes_made_elsewhere_come_back_on_sync(alice: httpx.AsyncClient) -> None:
    box = FAKE.users["alice@chonryong.com"].folders["INBOX"]
    box.messages[1][0].add(transport.SEEN)  # read on a phone
    FAKE.deliver("alice@chonryong.com", sample_message("alice@chonryong.com", "Invoice 42", "Please pay"))
    await alice.post(f"{M}/sync")
    subjects = {m["subject"]: m for m in await inbox(alice)}
    assert subjects["Welcome to your mailbox"]["seen"] is True and subjects["Invoice 42"]["seen"] is False
    notes = (await alice.get("/api/v1/notifications")).json()["items"]
    assert [n["title"] for n in notes if n["kind"] == "mail_new"] == ["New email from Chonryong Team"]

    del box.messages[1]  # deleted on a phone
    await alice.post(f"{M}/sync")
    assert [m["subject"] for m in await inbox(alice)] == ["Invoice 42"]

    box.uidvalidity = 2  # the server renumbered the folder
    await alice.post(f"{M}/sync")
    assert [m["subject"] for m in await inbox(alice)] == ["Invoice 42"]


async def test_move_delete_and_search(alice: httpx.AsyncClient) -> None:
    FAKE.deliver("alice@chonryong.com", sample_message("alice@chonryong.com", "Quarterly numbers", "Revenue is up"))
    await alice.post(f"{M}/sync")
    found = (await alice.get(f"{M}/messages", params={"q": "revenue"})).json()["items"]
    assert [m["subject"] for m in found] == ["Quarterly numbers"]

    archive = (await folders(alice))["archive"]["id"]
    assert (await alice.post(f"{M}/messages/{found[0]['id']}/move", json={"folder_id": archive})).status_code == 200
    assert [m["subject"] for m in await in_folder(alice, "archive")] == ["Quarterly numbers"]
    assert len(FAKE.users["alice@chonryong.com"].folders["Archive"].messages) == 1

    [welcome] = await inbox(alice)
    assert (await alice.delete(f"{M}/messages/{welcome['id']}")).json() == {"result": "trash"}
    [trashed] = await in_folder(alice, "trash")
    assert (await alice.delete(f"{M}/messages/{trashed['id']}")).json() == {"result": "deleted"}
    assert await in_folder(alice, "trash") == []
    assert FAKE.users["alice@chonryong.com"].folders["Trash"].messages == {}


async def test_bulk_actions_and_starred(alice: httpx.AsyncClient) -> None:
    for subject in ("One", "Two", "Three"):
        FAKE.deliver("alice@chonryong.com", sample_message("alice@chonryong.com", subject, "x"))
    await alice.post(f"{M}/sync")
    server = FAKE.users["alice@chonryong.com"].folders

    async def bulk(action: str, *subjects: str, **extra: object) -> dict:
        # A moved email is copied back into its new folder under a new id: look them up each time.
        ids = {m["subject"]: m["id"] for role in (await folders(alice)) for m in await in_folder(alice, role)}
        r = await alice.post(f"{M}/messages/bulk", json={"ids": [ids[s] for s in subjects], "action": action, **extra})
        assert r.status_code == 200, r.text
        return r.json()

    async def starred() -> list[str]:
        return sorted(
            m["subject"] for m in (await alice.get(f"{M}/messages", params={"flagged": True})).json()["items"]
        )

    assert (await bulk("read", "One", "Two"))["count"] == 2
    assert (await folders(alice))["inbox"]["unread"] == 2  # Three and the welcome message
    assert sum(transport.SEEN in f for f, _ in server["INBOX"].messages.values()) == 2

    # Starred: from every folder (Three is in Archive now), never Spam or Trash.
    await bulk("star", "One", "Three")
    assert (await bulk("archive", "Three"))["moved_to"] == "Archive"
    assert await starred() == ["One", "Three"]
    assert (await bulk("spam", "One"))["moved_to"] == "Spam"
    assert await starred() == ["Three"]
    assert (await bulk("not_spam", "One"))["moved_to"] == "Inbox"

    # Trash from two folders at once; from Trash, gone for good.
    assert await bulk("trash", "One", "Three") == {"count": 2, "moved_to": "Trash", "deleted": 0}
    assert await bulk("trash", "One", "Three") == {"count": 2, "moved_to": None, "deleted": 2}
    assert server["Trash"].messages == {} and await in_folder(alice, "trash") == []

    target = (await folders(alice))["archive"]["id"]
    assert (await bulk("move", "Two", folder_id=target))["moved_to"] == "Archive"
    [two] = await in_folder(alice, "archive")
    assert (await alice.post(f"{M}/messages/bulk", json={"ids": [two["id"]], "action": "move"})).status_code == 404


async def test_bulk_is_only_your_own_mail(alice: httpx.AsyncClient, client_as: ClientFactory) -> None:
    [welcome] = await inbox(alice)
    bob = await client_as("employee")
    await connect(bob, "bob@chonryong.com", "Bob")
    r = await bob.post(f"{M}/messages/bulk", json={"ids": [welcome["id"]], "action": "trash"})
    assert r.status_code == 404
    assert len(await inbox(alice)) == 1


async def save_draft(
    c: httpx.AsyncClient, files: list[tuple[str, bytes, str]] | None = None, **fields: object
) -> httpx.Response:
    return await c.post(
        f"{M}/drafts",
        data={"message": json.dumps(fields)},
        files=[("files", f) for f in files or []] or None,
    )


async def test_drafts_are_saved_on_the_server_and_sent_from(alice: httpx.AsyncClient) -> None:
    # Unfinished is fine: no recipient yet, an address half typed.
    first = await save_draft(alice, to="bob@", subject="Plan", body="Draft one", files=[("a.txt", b"A", "text/plain")])
    assert first.status_code == 200, first.text
    draft = first.json()
    assert [a["filename"] for a in draft["attachments"]] == ["a.txt"]
    server = FAKE.users["alice@chonryong.com"].folders["Drafts"].messages
    assert len(server) == 1 and transport.DRAFT in next(iter(server.values()))[0]

    # Saving again replaces it: one draft, with the kept file and the new one.
    again = await save_draft(
        alice,
        to="bob@chonryong.com",
        bcc="boss@chonryong.com",
        subject="Plan",
        body="Draft two",
        draft_id=draft["id"],
        keep_attachments=[a["index"] for a in draft["attachments"]],
        files=[("b.txt", b"B", "text/plain")],
    )
    draft = again.json()
    assert sorted(a["filename"] for a in draft["attachments"]) == ["a.txt", "b.txt"]
    [row] = await in_folder(alice, "drafts")
    assert row["id"] == draft["id"] and len(server) == 1
    opened = (await alice.get(f"{M}/messages/{draft['id']}")).json()
    assert opened["body_text"].strip() == "Draft two" and opened["bcc_addrs"][0]["email"] == "boss@chonryong.com"

    # Leaving one file out drops it.
    a_index = next(a["index"] for a in draft["attachments"] if a["filename"] == "a.txt")
    draft = (
        await save_draft(
            alice,
            to="bob@chonryong.com",
            subject="Plan",
            body="Draft three",
            draft_id=draft["id"],
            keep_attachments=[a_index],
        )
    ).json()
    assert [a["filename"] for a in draft["attachments"]] == ["a.txt"]

    # Sending it: out it goes with its file, and Drafts is empty again.
    sent = await send(alice, to="bob@chonryong.com", subject="Plan", body="Final", draft_id=draft["id"])
    assert sent.status_code == 204, sent.text
    assert [a["filename"] for a in parse.parse(FAKE.sent[-1][2]).attachments] == ["a.txt"]
    assert await in_folder(alice, "drafts") == [] and server == {}
    assert (await folders(alice))["drafts"]["total"] == 0


async def test_a_reply_saved_as_a_draft_still_answers(alice: httpx.AsyncClient) -> None:
    [welcome] = await inbox(alice)
    draft = (
        await save_draft(
            alice, to="team@chonryong.com", subject="Re: Welcome", body="Thanks", in_reply_to=welcome["id"]
        )
    ).json()
    # Continued later from Drafts, where the ERP no longer knows which email it answers.
    assert (
        await send(alice, to="team@chonryong.com", subject="Re: Welcome", body="Thanks!", draft_id=draft["id"])
    ).status_code == 204
    sent = parse.parse(FAKE.sent[-1][2])
    assert (
        sent.in_reply_to and sent.in_reply_to == (await alice.get(f"{M}/messages/{welcome['id']}")).json()["message_id"]
    )
    assert (await alice.get(f"{M}/messages/{welcome['id']}")).json()["answered"] is True
    # Discarding a draft deletes it for good, not to Trash.
    other = (await save_draft(alice, subject="Never mind")).json()
    assert (await alice.delete(f"{M}/messages/{other['id']}")).json() == {"result": "deleted"}
    assert await in_folder(alice, "trash") == []
    # Only drafts can be continued.
    r = await save_draft(alice, subject="x", draft_id=welcome["id"])
    assert r.status_code == 422


# ---- sending ---------------------------------------------------------------------------------------


async def test_sending_replying_and_forwarding(alice: httpx.AsyncClient, client_as: ClientFactory) -> None:
    bob = await client_as("employee")
    await connect(bob, "bob@chonryong.com", "Bob")
    sent = await send(
        alice,
        files=[("plan.txt", b"step 1", "text/plain")],
        to="Bob <bob@chonryong.com>",
        bcc="boss@chonryong.com",
        subject="The plan",
        body="Here it is.",
    )
    assert sent.status_code == 204, sent.text
    assert [m["subject"] for m in await in_folder(alice, "sent")] == ["The plan"]
    _, recipients, raw = FAKE.sent[-1]
    assert sorted(recipients) == ["bob@chonryong.com", "boss@chonryong.com"]
    assert b"boss@chonryong.com" not in raw  # Bcc never shown to recipients

    await bob.post(f"{M}/sync")
    got = next(m for m in await inbox(bob) if m["subject"] == "The plan")
    detail = (await bob.get(f"{M}/messages/{got['id']}")).json()
    assert detail["from_addr"] == "alice@chonryong.com" and detail["from_name"] == "Alice"
    assert got["has_attachments"] is True
    [att] = detail["attachments"]
    download = await bob.get(f"{M}/messages/{got['id']}/attachments/{att['index']}")
    assert download.content == b"step 1"
    assert download.headers["content-type"] == "application/octet-stream"
    assert download.headers["content-disposition"].startswith("attachment;")

    # Bob replies: it threads with the original, which is marked answered.
    reply = await send(bob, to="alice@chonryong.com", subject="Re: The plan", body="Looks good", in_reply_to=got["id"])
    assert reply.status_code == 204
    assert (await bob.get(f"{M}/messages/{got['id']}")).json()["answered"] is True
    await alice.post(f"{M}/sync")
    answer = next(m for m in await inbox(alice) if m["subject"] == "Re: The plan")
    thread = (await alice.get(f"{M}/messages/{answer['id']}")).json()["thread"]
    assert [m["subject"] for m in thread] == ["The plan"]

    # Forwarding takes the attachments along.
    fwd = await send(bob, to="carol@example.com", subject="Fwd: The plan", body="FYI", forward_of=got["id"])
    assert fwd.status_code == 204
    forwarded = parse.parse(FAKE.sent[-1][2])
    assert [a["filename"] for a in forwarded.attachments] == ["plan.txt"]


async def test_sending_is_checked(alice: httpx.AsyncClient) -> None:
    assert (await send(alice, to="", subject="x", body="y")).status_code == 422
    bad = await send(alice, to="not an address", subject="x", body="y")
    assert bad.status_code == 422 and bad.json()["errors"][0]["field"] == "to"
    assert (await send(alice, to=", ".join(f"p{i}@x.com" for i in range(51)), body="y")).status_code == 422


async def test_suggestions_and_disconnecting(alice: httpx.AsyncClient) -> None:
    found = (await alice.get(f"{M}/contacts", params={"q": "team"})).json()
    assert found == [{"name": "Chonryong Team", "email": "team@chonryong.com"}]
    assert (await alice.delete(f"{M}/account")).status_code == 204
    assert (await alice.get(f"{M}/account")).json()["account"] is None
    async with SessionLocal() as s:
        assert (await s.execute(text("SELECT count(*) FROM mail_messages"))).scalar_one() == 0
    # Nothing changes on the server.
    assert len(FAKE.users["alice@chonryong.com"].folders["INBOX"].messages) == 1


async def test_a_wrong_saved_password_shows_as_an_error(alice: httpx.AsyncClient) -> None:
    FAKE.users["alice@chonryong.com"].password = "changed-elsewhere"
    res = (await alice.post(f"{M}/sync")).json()
    assert res["status"] == "error" and "refused" in res["last_error"]


async def test_the_worker_syncs_everyone(alice: httpx.AsyncClient) -> None:
    FAKE.deliver("alice@chonryong.com", sample_message("alice@chonryong.com", "From the worker", "hi"))
    assert await service.sync_all() == 1
    assert "From the worker" in {m["subject"] for m in await inbox(alice)}


async def test_a_deactivated_persons_mailbox_is_left_alone(alice: httpx.AsyncClient) -> None:
    """Nobody copies or watches the mailbox of someone who left, and their copied mail goes (it stays on the
    server). Back again, the mailbox is copied anew."""
    from app.modules.auth.models import User
    from app.modules.mail.models import MailAccount

    async with SessionLocal() as s:
        await s.execute(update(User).where(User.id == MailAccount.user_id).values(is_active=False))
        await s.commit()
    assert await service.sync_all() == 0
    async with SessionLocal() as s:
        assert await service.active_account_ids(s) == set()
        left = (await s.execute(text("SELECT count(*) FROM mail_messages"))).scalar_one()
        assert left == 0 and (await s.execute(text("SELECT count(*) FROM mail_folders"))).scalar_one() == 0
        await s.execute(update(User).where(User.id == MailAccount.user_id).values(is_active=True))
        await s.commit()
    assert await service.sync_all() == 1
    assert await inbox(alice)


def test_new_mail_is_downloaded_in_bounded_batches() -> None:
    mb = 1024 * 1024
    batches = service._batches(list(range(1, 31)), {3: 30 * mb, 4: 6 * mb, 5: 6 * mb})
    assert batches[:4] == [[1, 2], [3], [4], [5, *range(6, 30)]]  # a big one alone; never two that overflow
    assert [u for b in batches for u in b] == list(range(1, 31)) and all(len(b) <= service.FETCH_BATCH for b in batches)


async def test_new_mail_arrives_by_itself_within_seconds(alice: httpx.AsyncClient) -> None:
    """The worker watches each Inbox (IMAP IDLE): new mail is copied when the server says so, with no sync asked."""
    import asyncio

    from app.modules.mail import watch

    stop = asyncio.Event()
    loop = asyncio.create_task(watch.watch_loop(stop))
    try:
        await asyncio.sleep(0.5)  # the watcher connects
        FAKE.deliver("alice@chonryong.com", sample_message("alice@chonryong.com", "Hot off the press", "hi"))
        for _ in range(50):
            if "Hot off the press" in {m["subject"] for m in await inbox(alice)}:
                break
            await asyncio.sleep(0.1)
        else:
            pytest.fail("the new email wasn't copied within 5 seconds")
    finally:
        stop.set()
        await loop


def test_a_server_with_no_mail_key_uses_its_own(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app.core import secrets
    from app.core.config import get_settings
    from app.modules.mail import crypto

    s = get_settings()
    monkeypatch.setattr(s, "env", "prod")
    monkeypatch.setattr(s, "mail_secret_key", "")
    monkeypatch.setattr(s, "secrets_key", "")
    monkeypatch.setattr(s, "secrets_dir", str(tmp_path))
    secrets._server_key.cache_clear()
    try:
        token = crypto.encrypt("mailbox-password")
        assert (tmp_path / secrets.KEY_FILE).exists()  # made by the server, nothing set by hand
        assert crypto.decrypt(token) == "mailbox-password"
        # Not the key that GitHub tokens use, though made from it.
        with pytest.raises(secrets.SecretUnreadable):
            secrets.decrypt(token.decode())
        # A key of your own takes over; what was saved before then needs saving again (the next sign-in does it).
        monkeypatch.setattr(s, "mail_secret_key", "chosen-by-hand")
        with pytest.raises(crypto.KeyChanged):
            crypto.decrypt(token)
    finally:
        secrets._server_key.cache_clear()
