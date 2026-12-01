"""Proxies for GitHub requests (Sourcing -> Keys & Proxies): administrators add them; each token is given its own
and keeps it; a proxy with problems rests and its tokens move to others, as does a token on a proxy carrying too
much; a token at its rate limit never moves; the password is never shown; nothing ever goes direct while proxies are
saved."""

import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import update

from app.core import secrets
from app.core.db import SessionLocal
from app.modules.dev_search import github, proxies, service
from app.modules.dev_search.models import DevSearchRun, GithubProxy, GithubToken
from tests.conftest import ClientFactory

DS = "/api/v1/dev-search"
ONE = "http://user:s3cret-pass@proxy-one.example.net:8080"
TWO = "socks5://bob:other-pass@proxy-two.example.net:1080"
THREE = "http://carl:third-pass@proxy-three.example.net:3128"
SECRET = "ghp_" + "a" * 36


class Opened:
    """Stands in for httpx.AsyncClient in the GitHub client: records how it was made; requests fail like an
    unreachable proxy."""

    made: list[dict[str, Any]] = []

    def __init__(self, **kwargs: Any) -> None:
        Opened.made.append(kwargs)

    async def __aenter__(self) -> "Opened":
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def get(self, path: str, headers: dict[str, str]) -> httpx.Response:
        raise httpx.ProxyError(f"proxy {ONE} refused the connection")


@pytest.fixture(autouse=True)
def forget_afterwards() -> Iterator[None]:
    yield
    github.use_proxy(None)  # what's counted per proxy is kept in memory: don't leak it into other tests
    github.take_stats()
    github.forget()


async def add_proxy(admin: httpx.AsyncClient, url: str, label: str, *, works: bool | None = True) -> uuid.UUID:
    p = await admin.post(f"{DS}/proxies", json={"label": label, "url": url})
    assert p.status_code == 201, p.text
    async with SessionLocal() as s:
        await s.execute(update(GithubProxy).where(GithubProxy.label == label).values(last_ok=works))
        await s.commit()
    return uuid.UUID(p.json()["id"])


async def add_token(admin: httpx.AsyncClient, label: str, *, proxy_id: uuid.UUID | None = None) -> uuid.UUID:
    """A token saved without asking GitHub (on `proxy_id` for an hour already, if given)."""
    async with SessionLocal() as s:
        row = GithubToken(
            user_id=admin.user_id,  # type: ignore[attr-defined]
            label=label,
            token_encrypted=secrets.encrypt(SECRET),
            hint=label[-4:],
            proxy_id=proxy_id,
            proxy_since=datetime.now(UTC) - timedelta(hours=1) if proxy_id else None,
        )
        s.add(row)
        await s.commit()
        return row.id


async def exit_of(token_id: uuid.UUID, now: datetime | None = None) -> tuple[proxies.Exit, GithubToken]:
    """exit_for() as a search step runs it; sets the GitHub client's proxy for what follows in the test."""
    async with SessionLocal() as s:
        token = await s.get(GithubToken, token_id)
        assert token is not None
        result = await proxies.exit_for(s, token, now)
        await s.commit()
        return result, token


async def after(reply: github.Reply, now: datetime | None = None) -> str:
    async with SessionLocal() as s:
        said = await proxies.after(s, reply, now)
        await s.commit()
        return said


async def proxy_row(proxy_id: uuid.UUID) -> GithubProxy:
    async with SessionLocal() as s:
        row = await s.get(GithubProxy, proxy_id)
        assert row is not None
        return row


async def test_administrators_add_proxies_and_everyone_sees_them(
    admin: httpx.AsyncClient, client_as: ClientFactory
) -> None:
    for bad in (
        "proxy.example.net:8080",
        "ftp://x.example.net:21",
        "http://x.example.net",
        "http://x.example.net:80/p",
        "http://user:pa#ss@x.example.net:8080",  # a password with # must be URL-encoded
    ):
        assert (await admin.post(f"{DS}/proxies", json={"url": bad})).status_code == 422, bad
    one = await admin.post(f"{DS}/proxies", json={"label": "Office", "url": ONE})
    assert one.status_code == 201, one.text
    assert one.json()["address"] == "http://proxy-one.example.net:8080" and "s3cret" not in one.text
    two = (await admin.post(f"{DS}/proxies", json={"url": TWO})).json()
    assert two["label"] == "proxy-two.example.net:1080" and two["tokens"] == 0 and two["resting_until"] is None
    # No single proxy "in use" any more: each token has its own.
    assert (await admin.post(f"{DS}/proxies/use", json={"proxy_id": two["id"]})).status_code in (404, 405)

    # Everyone with GitHub access sees them (never the password), but only administrators add and remove them.
    employee = await client_as("employee")
    seen = await employee.get(f"{DS}/proxies")
    assert seen.json()["can_manage"] is False and "pass" not in seen.text
    assert (await employee.post(f"{DS}/proxies", json={"url": ONE})).status_code == 403
    assert (await employee.delete(f"{DS}/proxies/{two['id']}")).status_code == 403
    outsider = await client_as(None)
    assert (await outsider.post(f"{DS}/proxies/{two['id']}/check")).status_code == 403


async def test_each_token_is_given_its_own_proxy_and_keeps_it(admin: httpx.AsyncClient) -> None:
    # No proxies: direct.
    alone = await add_token(admin, "alone")
    result, token = await exit_of(alone)
    assert result.ok and result.proxy is None and token.proxy_id is None and github.proxy() is None

    one = await add_proxy(admin, ONE, "One")
    two = await add_proxy(admin, TWO, "Two")
    await add_proxy(admin, THREE, "Broken", works=False)  # its last check failed: given to no token
    a, b = await add_token(admin, "a"), await add_token(admin, "b")
    _, ta = await exit_of(a)
    _, tb = await exit_of(b)
    _, talone = await exit_of(alone)
    # Spread: the proxy carrying the fewest tokens each time; never the broken one.
    assert {ta.proxy_id, tb.proxy_id} == {one, two} and talone.proxy_id in (one, two)
    assert ta.proxy_note is None  # given one, not moved
    # The same proxy every time, and the GitHub client goes through it.
    for _ in range(3):
        result, again = await exit_of(a)
        assert again.proxy_id == ta.proxy_id and not result.moved
    assert github.proxy() == (ONE if ta.proxy_id == one else TWO)

    listed = {p["label"]: p for p in (await admin.get(f"{DS}/proxies")).json()["items"]}
    assert listed["One"]["tokens"] + listed["Two"]["tokens"] == 3 and listed["Broken"]["tokens"] == 0
    tokens = {t["label"]: t for t in (await admin.get(f"{DS}/tokens/everyone")).json()}
    assert tokens["a"]["proxy_label"] == ("One" if ta.proxy_id == one else "Two")
    found = (await admin.get(f"{DS}/tokens/everyone/page", params={"q": tokens["b"]["proxy_label"]})).json()
    assert "b" in [t["label"] for t in found["items"]]

    # Its proxy removed: it's given another at its next request.
    assert (await admin.delete(f"{DS}/proxies/{ta.proxy_id}")).status_code == 204
    result, moved = await exit_of(a)
    assert moved.proxy_id not in (None, ta.proxy_id) and "removed" in result.moved


async def test_requests_go_through_the_tokens_own_proxy(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = await add_proxy(admin, ONE, "One")
    token = await add_token(admin, "a", proxy_id=one)
    await exit_of(token)
    Opened.made = []
    monkeypatch.setattr(github, "transport", None)
    monkeypatch.setattr(github.httpx, "AsyncClient", Opened)
    reply = await github.get(SECRET, "/users/octocat")
    assert [m.get("proxy") for m in Opened.made] == [ONE]
    # Unreachable: a failure saying why, never the proxy's address or password.
    assert reply.kind == "failed" and reply.proxy_failed and "through the proxy" in reply.message
    assert "s3cret" not in reply.message and "proxy-one" not in reply.message
    assert "s3cret" not in json.dumps(reply.detail)


async def test_a_proxy_that_cant_carry_requests_rests_and_its_tokens_move(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = await add_proxy(admin, ONE, "One")
    two = await add_proxy(admin, TWO, "Two")
    token = await add_token(admin, "a", proxy_id=one)
    await exit_of(token)
    monkeypatch.setattr(github, "transport", None)
    monkeypatch.setattr(github.httpx, "AsyncClient", Opened)  # every request: the proxy can't be reached
    for _ in range(proxies.FAILOVER_AFTER - 1):
        assert await after(await github.get(SECRET, "/users/octocat")) == ""
    assert (await proxy_row(one)).resting_until is None  # a few failures: not yet
    before = datetime.now(UTC)
    said = await after(await github.get(SECRET, "/users/octocat"))
    assert "One rests until" in said and "s3cret" not in said
    rested = await proxy_row(one)
    assert rested.rests_in_a_row == 1 and rested.resting_until is not None
    assert before + proxies.REST_FIRST <= rested.resting_until <= datetime.now(UTC) + proxies.REST_FIRST
    assert "s3cret" not in (rested.last_error or "")

    result, moved = await exit_of(token)
    assert moved.proxy_id == two and "moved from One to Two: One is resting" in result.moved
    assert moved.proxy_note == result.moved and github.proxy() == TWO
    usage = {p["label"]: p for p in (await admin.get(f"{DS}/proxies")).json()["items"]}
    assert usage["One"]["resting_until"] is not None and usage["One"]["tokens"] == 0 and usage["Two"]["tokens"] == 1

    # A check that works ends its rest: tokens are given it again.
    monkeypatch.undo()  # the real httpx client again (a check uses it too)

    def works(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"resources": {}})
        return httpx.Response(200, json={"ip": "203.0.113.7"})

    monkeypatch.setattr(proxies, "transport", httpx.MockTransport(works))
    checked = (await admin.post(f"{DS}/proxies/{one}/check")).json()
    assert checked["resting_until"] is None and checked["last_ok"] is True
    assert (await proxy_row(one)).rests_in_a_row == 0


async def test_each_rest_in_a_row_is_longer(admin: httpx.AsyncClient) -> None:
    one = await add_proxy(admin, ONE, "One")
    token = await add_token(admin, "a", proxy_id=one)
    refused = github.Reply("failed", status_code=451, address_refused=True)
    now = datetime.now(UTC)
    for n, rest in enumerate((proxies.REST_FIRST, proxies.REST_FIRST * 2, proxies.REST_FIRST * 4)):
        later = now + timedelta(days=n)  # each after the last rest ended
        await exit_of(token, later)
        assert "GitHub refused its address" in await after(refused, later)
        assert (await proxy_row(one)).resting_until == later + rest
    # While it rests, with no other proxy: nothing goes direct; the search waits until it ends.
    result, _ = await exit_of(token, later)
    assert not result.ok and result.wait_until == later + proxies.REST_FIRST * 4


async def test_a_token_at_its_rate_limit_keeps_its_proxy(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = await add_proxy(admin, ONE, "One")
    await add_proxy(admin, TWO, "Two")
    token = await add_token(admin, "a", proxy_id=one)
    await exit_of(token)
    limit = httpx.Response(429, headers={"retry-after": "30"})
    monkeypatch.setattr(github, "transport", httpx.MockTransport(lambda r: limit))
    for _ in range(10):
        reply = await github.get(SECRET, "/users/octocat")
        assert reply.kind == "limited" and await after(reply) == ""
    result, kept = await exit_of(token)
    assert kept.proxy_id == one and not result.moved and (await proxy_row(one)).resting_until is None


async def test_tokens_sharing_a_busy_proxy_spread_out_but_a_token_alone_never_hops(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(proxies, "BUSY_REQUESTS", 5)
    monkeypatch.setattr(github, "transport", httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    one = await add_proxy(admin, ONE, "One")
    two = await add_proxy(admin, TWO, "Two")
    a = await add_token(admin, "a", proxy_id=one)  # both on One for an hour
    b = await add_token(admin, "b", proxy_id=one)
    await exit_of(a)
    for _ in range(4):
        await github.get(SECRET, "/users/octocat")
    assert (await exit_of(a))[1].proxy_id == one  # not too much yet
    await github.get(SECRET, "/users/octocat")
    result, moved = await exit_of(a)
    assert moved.proxy_id == two and "One carried 5 requests in 10 minutes for 2 tokens" in result.moved
    # One token each now: however busy, neither moves (its own requests would just follow it).
    github.use_proxy(ONE, proxy_id=one)
    for _ in range(20):
        await github.get(SECRET, "/users/octocat")
    later = datetime.now(UTC) + proxies.MIN_STAY + timedelta(minutes=1)
    for token, on in ((a, two), (b, one)):
        result, kept = await exit_of(token, later)
        assert kept.proxy_id == on and not result.moved


async def test_proxies_whose_check_failed_are_still_used_when_nothing_else_will_do(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A check can fail for a moment (or be old): rather than stop every search until someone checks again, the
    token uses it; an answer through it clears the failed check, failing requests rest it."""
    one = await add_proxy(admin, ONE, "One", works=False)
    two = await add_proxy(admin, TWO, "Two", works=False)
    token = await add_token(admin, "a")
    result, given = await exit_of(token)
    assert result.ok and given.proxy_id in (one, two)
    # From one whose check failed to the other such: no better, so it stays.
    assert (await exit_of(token))[1].proxy_id == given.proxy_id
    monkeypatch.setattr(github, "transport", httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    assert await after(await github.get(SECRET, "/users/octocat")) == ""
    healed = await proxy_row(given.proxy_id)  # type: ignore[arg-type]
    assert healed.last_ok is True and healed.last_error is None


async def test_a_proxy_that_cant_be_read_is_skipped_and_never_means_going_direct(admin: httpx.AsyncClient) -> None:
    one = await add_proxy(admin, ONE, "Office")
    token = await add_token(admin, "a", proxy_id=one)
    async with SessionLocal() as s:
        await s.execute(update(GithubProxy).values(url_encrypted="not-a-fernet-token"))
        await s.commit()
    result, _ = await exit_of(token)
    assert not result.ok
    reply = await github.get(SECRET, "/users/octocat")
    assert reply.kind == "failed" and github.proxy() is None and reply.proxy_failed
    unreadable = await proxy_row(one)
    assert unreadable.last_ok is False and unreadable.resting_until is not None  # not tried again and again

    two = await add_proxy(admin, TWO, "Two", works=None)  # not checked yet: may be given
    result, moved = await exit_of(token)
    assert result.ok and moved.proxy_id == two and github.proxy() == TWO


async def test_a_search_waits_while_no_proxy_can_be_used_and_logs_tokens_moving(admin: httpx.AsyncClient) -> None:
    one = await add_proxy(admin, ONE, "One")
    token = await add_token(admin, "a", proxy_id=one)
    until = datetime.now(UTC) + timedelta(minutes=20)
    async with SessionLocal() as s:
        await s.execute(update(GithubProxy).values(resting_until=until, last_error="Resting: unreachable"))
        await s.commit()
    started = await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})
    assert started.status_code == 201, started.text
    await service.work_once(SessionLocal)
    async with SessionLocal() as s:
        run = await s.get(DevSearchRun, uuid.UUID(started.json()["id"]))
        assert run is not None
        assert run.status == "paused" and run.resume_at == until and "No proxy can be used" in (run.note or "")

    # Another proxy: the token moves to it, and the search's activity log says so.
    await add_proxy(admin, TWO, "Two")
    async with SessionLocal() as s:
        await s.execute(update(DevSearchRun).values(resume_at=datetime.now(UTC)))
        await s.commit()
    github.transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"items": []}))
    try:
        await service.work_once(SessionLocal)
    finally:
        github.transport = None
    log = (await admin.get(f"{DS}/runs/{started.json()['id']}/log")).json()
    assert any("moved from One to Two: One is resting" in e["text"] for e in log), log
    async with SessionLocal() as s:
        assert (await s.get(GithubToken, token)).proxy_id is not None  # type: ignore[union-attr]


async def test_how_github_answers_through_each_proxy_is_counted_and_judged(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers: list[httpx.Response] = []
    monkeypatch.setattr(github, "transport", httpx.MockTransport(lambda r: answers.pop(0)))
    one = await add_proxy(admin, ONE, "One")
    await add_proxy(admin, TWO, "Two")
    token = await add_token(admin, "a", proxy_id=one)
    await exit_of(token)

    async def saved() -> dict[str, dict[str, Any]]:
        async with SessionLocal() as s:
            await proxies.save_stats(s)
        return {p["label"]: p["usage"] for p in (await admin.get(f"{DS}/proxies")).json()["items"]}

    limit = httpx.Response(429, headers={"retry-after": "30"})
    answers += [httpx.Response(200, json={}) for _ in range(20)] + [limit] * 3
    for _ in range(23):
        await github.get(SECRET, "/users/octocat")
    seen = await saved()
    assert seen["One"] == {"requests": 23, "limited": 3, "blocked": 0, "failed": 0, "state": "often_limited"}
    assert seen["Two"] == {"requests": 0, "limited": 0, "blocked": 0, "failed": 0, "state": "unused"}

    answers += [httpx.Response(451, json={"message": "Access restricted"})]
    await github.get(SECRET, "/users/octocat")
    seen = await saved()
    assert (seen["One"]["blocked"], seen["One"]["state"]) == (1, "blocked")


async def test_proxies_are_imported_from_a_csv_by_administrators(
    admin: httpx.AsyncClient, client_as: ClientFactory
) -> None:
    """Settings -> Data import: URLs or the host:port:user:password lines proxy sellers give; one already saved, or
    listed twice, and anything that isn't a proxy is reported; the passwords stay encrypted."""
    import io

    await admin.post(f"{DS}/proxies", json={"label": "Office", "url": ONE})
    csv_text = (
        "url,label\n"
        f"{ONE},again\n"  # already saved
        "socks5://ann:pw@socks.example.net:1080,Socks\n"
        "10.0.0.7:3128:seller-user:p@ss:word,\n"  # a seller's line; a password with @ and :
        "10.0.0.7:3128:seller-user:p@ss:word,twice\n"
        "not a proxy,\n"
    )

    def files() -> dict[str, Any]:
        return {"file": ("proxies.csv", io.BytesIO(csv_text.encode()), "text/csv")}

    dry = (await admin.post("/api/v1/imports/proxies", data={"dry_run": "true"}, files=files())).json()
    assert dry["total"] == 5 and dry["created"] == 2
    assert [(e["row"], e["column"]) for e in dry["errors"]] == [(2, "url"), (5, "url"), (6, "url")]
    assert "already saved" in dry["errors"][0]["message"]

    csv_text = "url,label\nsocks5://ann:pw@socks.example.net:1080,Socks\n10.0.0.7:3128:seller-user:p@ss:word,\n"
    done = (await admin.post("/api/v1/imports/proxies", data={"dry_run": "false"}, files=files())).json()
    assert done["committed"] is True and done["created"] == 2, done
    listed = (await admin.get(f"{DS}/proxies")).json()["items"]
    assert {p["address"] for p in listed} == {
        "http://proxy-one.example.net:8080",
        "socks5://socks.example.net:1080",
        "http://10.0.0.7:3128",
    }
    assert {p["label"] for p in listed} >= {"Socks", "10.0.0.7:3128"}
    assert "p@ss" not in json.dumps(listed) and "seller-user" not in json.dumps(listed)
    async with SessionLocal() as s:
        urls = await proxies.saved_urls(s)
    assert "http://seller-user:p%40ss%3Aword@10.0.0.7:3128" in urls

    # Data import alone isn't enough: proxies hold paid credentials, so administrators only.
    role = await admin.post(
        "/api/v1/roles", json={"key": "importer", "name": "Importer", "grants": {"imports.manage": "all"}}
    )
    assert role.status_code == 201, role.text
    importer = await client_as("importer")
    refused = await importer.post("/api/v1/imports/proxies", data={"dry_run": "true"}, files=files())
    assert refused.status_code == 403
