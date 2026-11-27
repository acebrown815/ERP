"""Proxies for GitHub requests (Sourcing -> Keys & Proxies): administrators add, check and switch them, at most
one in use; every GitHub request goes through it; the password is never shown; an unusable proxy never means going
direct."""

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from sqlalchemy import update

from app.core.db import SessionLocal
from app.modules.dev_search import github, proxies
from app.modules.dev_search.models import GithubProxy
from tests.conftest import ClientFactory

DS = "/api/v1/dev-search"
ONE = "http://user:s3cret-pass@proxy-one.example.net:8080"
TWO = "socks5://bob:other-pass@proxy-two.example.net:1080"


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
def direct_afterwards() -> Iterator[None]:
    yield
    github.use_proxy(None)  # the proxy in use is kept in memory: don't leak it into other tests
    github.take_stats()


async def applied() -> GithubProxy | None:
    async with SessionLocal() as s:
        return await proxies.apply(s)


async def test_administrators_add_and_switch_proxies_and_everyone_sees_which_is_used(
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
    assert two["label"] == "proxy-two.example.net:1080" and two["active"] is False

    # Nothing in use yet: direct.
    assert await applied() is None and github.proxy() is None

    used = (await admin.post(f"{DS}/proxies/use", json={"proxy_id": one.json()["id"]})).json()
    assert [(p["label"], p["active"]) for p in used["items"]] == [("Office", True), (two["label"], False)]
    assert (await applied()) is not None and github.proxy() == ONE
    # Switching: only one in use at a time.
    used = (await admin.post(f"{DS}/proxies/use", json={"proxy_id": two["id"]})).json()
    assert [p["active"] for p in used["items"]] == [False, True]
    await applied()
    assert github.proxy() == TWO

    # Everyone with GitHub access sees them (never the password) and may switch the one in use,
    # but only administrators add and remove them.
    employee = await client_as("employee")
    seen = await employee.get(f"{DS}/proxies")
    assert seen.json()["can_manage"] is False and "pass" not in seen.text
    assert (await employee.post(f"{DS}/proxies", json={"url": ONE})).status_code == 403
    assert (await employee.delete(f"{DS}/proxies/{two['id']}")).status_code == 403
    switched = await employee.post(f"{DS}/proxies/use", json={"proxy_id": one.json()["id"]})
    assert switched.status_code == 200 and [p["active"] for p in switched.json()["items"]] == [True, False]
    await applied()
    assert github.proxy() == ONE
    outsider = await client_as(None)
    assert (await outsider.post(f"{DS}/proxies/use", json={"proxy_id": None})).status_code == 403
    assert (await outsider.post(f"{DS}/proxies/{two['id']}/check")).status_code == 403

    # No proxy: direct; removing the one in use: direct too.
    await admin.post(f"{DS}/proxies/use", json={"proxy_id": None})
    await applied()
    assert github.proxy() is None
    await admin.post(f"{DS}/proxies/use", json={"proxy_id": one.json()["id"]})
    assert (await admin.delete(f"{DS}/proxies/{one.json()['id']}")).status_code == 204
    assert await applied() is None and github.proxy() is None


async def test_github_requests_go_through_the_proxy_in_use(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = (await admin.post(f"{DS}/proxies", json={"url": ONE})).json()
    await admin.post(f"{DS}/proxies/use", json={"proxy_id": one["id"]})
    await applied()
    Opened.made = []
    monkeypatch.setattr(github, "transport", None)
    monkeypatch.setattr(github.httpx, "AsyncClient", Opened)
    reply = await github.get("ghp_" + "a" * 36, "/users/octocat")
    assert [m.get("proxy") for m in Opened.made] == [ONE]
    # Unreachable: a failure saying why, never the proxy's address or password.
    assert reply.kind == "failed" and "through the proxy" in reply.message
    assert "s3cret" not in reply.message and "proxy-one" not in reply.message


async def test_a_proxy_that_cant_be_read_stops_requests_rather_than_going_direct(admin: httpx.AsyncClient) -> None:
    one = (await admin.post(f"{DS}/proxies", json={"label": "Office", "url": ONE})).json()
    await admin.post(f"{DS}/proxies/use", json={"proxy_id": one["id"]})
    async with SessionLocal() as s:
        await s.execute(update(GithubProxy).values(url_encrypted="not-a-fernet-token"))
        await s.commit()
    await applied()
    reply = await github.get("ghp_" + "a" * 36, "/users/octocat")
    assert reply.kind == "failed" and "Office" in reply.message and "add it again" in reply.message


async def test_checking_a_proxy_reaches_github_through_it_and_shows_the_address_github_sees(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"resources": {}})
        return httpx.Response(200, content=json.dumps({"ip": "203.0.113.7"}))

    monkeypatch.setattr(proxies, "transport", httpx.MockTransport(answer))
    one = (await admin.post(f"{DS}/proxies", json={"url": ONE})).json()
    checked = (await admin.post(f"{DS}/proxies/{one['id']}/check")).json()
    assert (checked["last_ok"], checked["last_ip"], checked["last_error"]) == (True, "203.0.113.7", None)

    # GitHub reached but the IP echo service didn't answer properly: it still works, without an address.
    def no_ip(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            return httpx.Response(200, json={"resources": {}})
        return httpx.Response(200, content=b"<html>busy</html>")

    monkeypatch.setattr(proxies, "transport", httpx.MockTransport(no_ip))
    checked = (await admin.post(f"{DS}/proxies/{one['id']}/check")).json()
    assert (checked["last_ok"], checked["last_ip"]) == (True, None)

    monkeypatch.setattr(proxies, "transport", httpx.MockTransport(lambda r: httpx.Response(407)))
    checked = (await admin.post(f"{DS}/proxies/{one['id']}/check")).json()
    assert checked["last_ok"] is False and "407" in checked["last_error"]


async def use_new(admin: httpx.AsyncClient, url: str, label: str, *, works: bool = True) -> str:
    p = (await admin.post(f"{DS}/proxies", json={"label": label, "url": url})).json()
    async with SessionLocal() as s:
        await s.execute(update(GithubProxy).where(GithubProxy.label == label).values(last_ok=works))
        await s.commit()
    return str(p["id"])


async def usage(admin: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
    return {p["label"]: p["usage"] for p in (await admin.get(f"{DS}/proxies")).json()["items"]}


async def test_how_github_answers_through_each_proxy_is_counted_and_judged(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers: list[httpx.Response] = []
    monkeypatch.setattr(github, "transport", httpx.MockTransport(lambda r: answers.pop(0)))
    one = await use_new(admin, ONE, "One")
    await use_new(admin, TWO, "Two")
    await admin.post(f"{DS}/proxies/use", json={"proxy_id": one})
    await applied()
    token = "ghp_" + "a" * 36

    limit = httpx.Response(429, headers={"retry-after": "30"})
    answers += [httpx.Response(200, json={}) for _ in range(20)] + [limit] * 3
    for _ in range(23):
        await github.get(token, "/users/octocat")
    await applied()  # saves the counts
    seen = await usage(admin)
    assert seen["One"] == {"requests": 23, "limited": 3, "blocked": 0, "failed": 0, "state": "often_limited"}
    assert seen["Two"] == {"requests": 0, "limited": 0, "blocked": 0, "failed": 0, "state": "unused"}

    # GitHub refusing the address, and GitHub's limits: shown, but never a reason to switch by itself.
    answers += [httpx.Response(451, json={"message": "Access restricted"})] * 6 + [limit] * 6
    for _ in range(12):
        await github.get(token, "/users/octocat")
    assert (await applied()) is not None and github.proxy() == ONE
    seen = await usage(admin)
    assert (seen["One"]["blocked"], seen["One"]["limited"], seen["One"]["state"]) == (6, 9, "blocked")


async def test_a_proxy_that_stops_carrying_requests_is_replaced_by_a_working_backup(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = await use_new(admin, ONE, "One")
    await use_new(admin, TWO, "Two")
    await admin.post(f"{DS}/proxies/use", json={"proxy_id": one})
    await applied()
    monkeypatch.setattr(github, "transport", None)
    monkeypatch.setattr(github.httpx, "AsyncClient", Opened)  # every request: the proxy can't be reached
    token = "ghp_" + "a" * 36
    for _ in range(proxies.FAILOVER_AFTER - 1):
        await github.get(token, "/users/octocat")
    await applied()
    assert github.proxy() == ONE  # a few failures: not yet

    await github.get(token, "/users/octocat")
    await applied()
    assert github.proxy() == TWO
    items = {p["label"]: p for p in (await admin.get(f"{DS}/proxies")).json()["items"]}
    assert items["Two"]["active"] and not items["One"]["active"]
    assert items["One"]["last_ok"] is False and "automatically" in items["One"]["last_error"]
    assert "s3cret" not in items["One"]["last_error"]
    assert (items["One"]["usage"]["failed"], items["One"]["usage"]["state"]) == (5, "failing")


async def test_without_a_working_backup_the_failing_proxy_stays_rather_than_going_direct(
    admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = await use_new(admin, ONE, "One")
    await use_new(admin, TWO, "Two", works=False)  # its last check failed: not a backup
    await admin.post(f"{DS}/proxies/use", json={"proxy_id": one})
    await applied()
    monkeypatch.setattr(github, "transport", None)
    monkeypatch.setattr(github.httpx, "AsyncClient", Opened)
    for _ in range(proxies.FAILOVER_AFTER + 2):
        await github.get("ghp_" + "a" * 36, "/users/octocat")
    await applied()
    assert github.proxy() == ONE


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
