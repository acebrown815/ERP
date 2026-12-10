"""Developer search (GitHub): tokens, runs worked through by the background worker's step, stop/resume, rate limits,
and who sees what. GitHub is faked with an httpx.MockTransport."""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select, update

from app.core import secrets
from app.core.db import SessionLocal
from app.modules.auth.models import User
from app.modules.dev_search import github, service
from app.modules.dev_search.models import DevSearchRun, GithubToken
from tests.conftest import ClientFactory

DS = "/api/v1/dev-search"
GOOD, SPARE, BAD = "ghp_" + "a" * 36, "ghp_" + "b" * 36, "ghp_" + "c" * 36


class FakeGitHub:
    """Search results per (location, keyword); profiles per login. `limited` tokens get a 403 rate-limit reply."""

    def __init__(self) -> None:
        self.results: dict[tuple[str, str], list[str]] = {}
        self.profiles: dict[str, dict[str, Any]] = {}
        self.limited: set[str] = set()
        self.calls: list[tuple[str, str]] = []  # (token, path)
        self.queries: list[str] = []
        self.expiry: dict[str, str] = {}  # token -> github-authentication-token-expiration header
        self.budget: dict[str, tuple[int, datetime]] = {}  # token -> (remaining, reset), sent on every reply
        self.secondary: set[str] = set()  # tokens getting a secondary-limit 403 with retry-after
        self.commit_emails: dict[str, str] = {}  # login -> the email on their latest commit in their own repo
        self.blocked: set[str] = set()  # logins whose repository GitHub blocks for legal reasons (HTTP 451)
        self.tos_blocked: set[str] = set()  # logins whose repository GitHub blocks for its terms (HTTP 403)
        self.commits_failing: dict[str, int] = {}  # login -> how many more times their commit list answers HTTP 500
        # login -> their repos newest push first ("proj", "proj2", ...), each with the email on their latest commit
        # there: "" for no commit of theirs, None for an empty repository (HTTP 409). commit_emails is one repo.
        self.repo_emails: dict[str, list[str | None]] = {}
        self.repo_failing: set[tuple[str, str]] = set()  # (login, repo) always answering HTTP 500

    def repos_of(self, login: str) -> list[str | None]:
        if login in self.repo_emails:
            return self.repo_emails[login]
        return [self.commit_emails[login]] if login in self.commit_emails else []

    def handler(self, request: httpx.Request) -> httpx.Response:
        response = self.answer(request)
        token = request.headers["Authorization"].removeprefix("Bearer ")
        if token in self.budget and response.status_code == 200:
            remaining, reset = self.budget[token]
            response.headers["x-ratelimit-remaining"] = str(remaining)
            response.headers["x-ratelimit-reset"] = str(int(reset.timestamp()))
            response.headers["x-ratelimit-resource"] = "search" if request.url.path.startswith("/search") else "core"
        return response

    def answer(self, request: httpx.Request) -> httpx.Response:
        token = request.headers["Authorization"].removeprefix("Bearer ")
        path = request.url.path
        self.calls.append((token, path))
        if token == BAD:
            return httpx.Response(401, json={"message": "Bad credentials"})
        if token in self.secondary:
            return httpx.Response(403, json={"message": "secondary rate limit"}, headers={"retry-after": "30"})
        if token in self.limited:
            reset = int((datetime.now(UTC) + timedelta(minutes=10)).timestamp())
            return httpx.Response(
                403,
                json={"message": "API rate limit exceeded"},
                headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(reset)},
            )
        if path == "/user":
            headers = {"github-authentication-token-expiration": self.expiry[token]} if token in self.expiry else {}
            return httpx.Response(200, json={"login": f"account-{token[-4:]}"}, headers=headers)  # one per token
        if path == "/search/users":
            q = parse_qs(urlsplit(str(request.url)).query)["q"][0]
            self.queries.append(q)
            location = q.split('location:"')[1].split('"')[0]
            keyword = q.split('" ', 1)[1].strip('"')
            page, per_page = int(request.url.params["page"]), int(request.url.params["per_page"])
            logins = self.results.get((location, keyword), [])[(page - 1) * per_page : page * per_page]
            return httpx.Response(200, json={"items": [{"login": x} for x in logins]})
        if path.startswith("/users/") and path.endswith("/repos"):
            login = path.removeprefix("/users/").removesuffix("/repos")
            per_page = int(request.url.params.get("per_page", 30))
            repos = [
                {"name": "proj" if i == 0 else f"proj{i + 1}", "owner": {"login": login}, "private": False}
                for i in range(len(self.repos_of(login)))
            ]
            return httpx.Response(200, json=repos[:per_page])
        if path.startswith("/repos/") and path.endswith("/commits"):
            login, name = path.split("/")[2], path.split("/")[3]
            index = 0 if name == "proj" else int(name.removeprefix("proj")) - 1
            email = self.repos_of(login)[index]
            if (login, name) in self.repo_failing:
                return httpx.Response(500, text="Server Error")
            if email is None:
                return httpx.Response(409, json={"message": "Git Repository is empty."})
            if login in self.blocked:
                return httpx.Response(451, json={"message": "Repository access blocked"})
            if login in self.tos_blocked:
                block = {"reason": "tos", "created_at": "2025-03-28T09:24:59Z", "html_url": "https://github.com/tos"}
                return httpx.Response(403, json={"message": "Repository access blocked", "block": block})
            if self.commits_failing.get(login, 0) > 0:
                self.commits_failing[login] -= 1
                return httpx.Response(500, text="Server Error", headers={"x-github-request-id": "ABCD:1234"})
            if not email:
                return httpx.Response(200, json=[])
            commit = {"sha": "a" * 40, "author": {"login": login}, "commit": {"author": {"email": email}}}
            return httpx.Response(200, json=[commit])
        if path.startswith("/users/"):
            login = path.removeprefix("/users/")
            if login not in self.profiles:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json=self.profiles[login])
        return httpx.Response(404)


@pytest.fixture
def gh(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGitHub]:
    fake = FakeGitHub()
    github.transport = httpx.MockTransport(fake.handler)
    # Tokens are picked at random; tests take them in the order they were added, unless they say otherwise.
    monkeypatch.setattr(service.random, "shuffle", lambda pool: None)
    monkeypatch.setattr(github, "RETRY_DELAY_SECONDS", 0)
    # Pacing and back-off are kept in memory by GitHub account: each test starts afresh.
    service._paced_until.clear()
    service._strikes.clear()
    yield fake
    github.transport = None


def profile(login: str, email: str | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "login": login,
        "id": abs(hash(login)) % 10**8,
        "name": login.title(),
        "email": email,
        "location": "Texas",
        "html_url": f"https://github.com/{login}",
        "public_repos": 5,
        "followers": 2,
        **extra,
    }


async def steps(n: int = 50) -> None:
    """Runs the worker's step until nothing is due (or n rounds)."""
    for _ in range(n):
        if not await service.work_once(SessionLocal):
            return


async def sourcer(admin: httpx.AsyncClient, client_as: ClientFactory) -> httpx.AsyncClient:
    role = await admin.post(
        "/api/v1/roles", json={"key": "sourcer", "name": "Sourcer", "grants": {"dev_search.use": "own"}}
    )
    assert role.status_code == 201, role.text
    return await client_as("sourcer")


async def test_tokens_are_checked_stored_encrypted_and_never_returned(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    bad = await admin.post(f"{DS}/tokens", json={"label": "old", "token": BAD})
    assert bad.status_code == 422
    added = await admin.post(f"{DS}/tokens", json={"label": "personal", "token": GOOD})
    assert added.status_code == 201, added.text
    body = added.json()
    assert body["hint"] == GOOD[-4:] and body["github_login"] == f"account-{GOOD[-4:]}" and "token" not in body
    async with SessionLocal() as s:
        row = (await s.execute(select(GithubToken))).scalar_one()
        assert GOOD not in row.token_encrypted and secrets.decrypt(row.token_encrypted) == GOOD
    assert [t["label"] for t in (await admin.get(f"{DS}/tokens")).json()] == ["personal"]
    assert (await admin.delete(f"{DS}/tokens/{body['id']}")).status_code == 204
    assert (await admin.get(f"{DS}/tokens")).json() == []


async def test_everyones_tokens_come_a_page_at_a_time_and_can_be_searched(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    await admin.post(f"{DS}/tokens", json={"label": "work laptop", "token": GOOD})
    me = await sourcer(admin, client_as)
    await me.post(f"{DS}/tokens", json={"label": "personal", "token": SPARE})

    first = (await me.get(f"{DS}/tokens/everyone/page", params={"page_size": 1})).json()
    assert first["total"] == 2 and [t["label"] for t in first["items"]] == ["personal"]  # yours first
    second = (await me.get(f"{DS}/tokens/everyone/page", params={"page_size": 1, "page": 2})).json()
    assert [t["label"] for t in second["items"]] == ["work laptop"] and "token" not in second["items"][0]
    found = (await me.get(f"{DS}/tokens/everyone/page", params={"q": "WORK lap"})).json()
    assert found["total"] == 1 and found["items"][0]["label"] == "work laptop"
    assert len((await me.get(f"{DS}/tokens/everyone")).json()) == 2  # all of them, for the notices


async def test_a_search_runs_through_every_location_and_keyword(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    await admin.post(f"{DS}/tokens", json={"label": "personal", "token": GOOD})
    gh.results = {
        ("Texas", "python"): ["ann", "bob"],
        ("Texas", "data engineer"): ["bob", "cid"],  # bob again: not saved twice
        ("Ohio", "python"): ["dee", "ghost"],  # ghost: no profile any more
    }
    gh.profiles = {
        "ann": profile("ann", "ann@example.com", hireable=True),
        "bob": profile("bob"),
        "cid": profile("cid", "cid@example.com"),
        "dee": profile("dee", location="Ohio"),
    }
    run = await admin.post(f"{DS}/runs", json={"locations": ["Texas", "Ohio"], "keywords": ["python", "data engineer"]})
    assert run.status_code == 201, run.text
    assert run.json()["status"] == "running" and run.json()["searches_total"] == 4

    await steps()
    done = (await admin.get(f"{DS}/runs/{run.json()['id']}")).json()
    assert done["status"] == "done" and done["finished_at"]
    # Only developers showing an email are saved; bob (no email) is looked up once, then skipped (not counted again).
    assert (done["searches_done"], done["checked"], done["saved"]) == (4, 5, 2)
    assert [p for _, p in gh.calls].count("/users/bob") == 1
    assert {t for t, _ in gh.calls} == {GOOD}
    assert gh.queries[0] == 'type:user location:"Texas" python'
    assert 'type:user location:"Texas" "data engineer"' in gh.queries  # a keyword with a space: a phrase

    found = (await admin.get(f"{DS}/candidates")).json()
    assert sorted((c["login"], c["email"]) for c in found["items"]) == [
        ("ann", "ann@example.com"),
        ("cid", "cid@example.com"),
    ]
    ann = next(c for c in found["items"] if c["login"] == "ann")
    assert (ann["found_location"], ann["found_keyword"], ann["hireable"]) == ("Texas", "python", True)

    csv = await admin.get(f"{DS}/candidates/export")
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    lines = csv.text.strip().splitlines()
    assert lines[0].startswith("login,name,email") and len(lines) == 3


async def test_a_commit_email_is_looked_for_in_a_few_repositories(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    """No usable email in the latest repo (a noreply one, nothing of theirs, empty, GitHub failing): the next ones,
    up to three, are checked; the first email found wins and later repos aren't asked."""
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    gh.results = {("Texas", "python"): ["kai", "lee", "max", "ned"]}
    gh.profiles = {x: profile(x) for x in ("kai", "lee", "max", "ned")}  # no public emails
    gh.repo_emails = {
        "kai": ["kai@users.noreply.github.com", None, "kai@example.com", "late@example.com"],
        "lee": ["", "lee@example.com", "lee-old@example.com"],
        "max": ["", "", "", "max@example.com"],  # the fourth repo is never checked
        "ned": ["", "ned@example.com"],
    }
    gh.repo_failing = {("ned", "proj")}  # GitHub's own error on the first: the second is still checked
    await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})
    await steps()

    found = {c["login"]: c for c in (await admin.get(f"{DS}/candidates")).json()["items"]}
    assert found["kai"]["email"] == "kai@example.com"
    assert found["kai"]["email_commit_url"] == f"https://github.com/kai/proj3/commit/{'a' * 40}"
    assert found["lee"]["email"] == "lee@example.com" and found["ned"]["email"] == "ned@example.com"
    assert "max" not in found
    asked = [p for _, p in gh.calls if p.endswith("/commits")]
    assert "/repos/kai/proj4/commits" not in asked and "/repos/lee/proj3/commits" not in asked
    assert "/repos/max/proj4/commits" not in asked and "/repos/max/proj3/commits" in asked


async def test_an_email_from_a_commit_is_marked_and_can_be_filtered(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    gh.results = {("Texas", "python"): ["ann", "kai"]}
    gh.profiles = {"ann": profile("ann", "ann@example.com"), "kai": profile("kai")}  # kai: no public email
    gh.commit_emails = {"kai": "kai@example.com"}
    await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})
    await steps()

    every = {c["login"]: c for c in (await admin.get(f"{DS}/candidates")).json()["items"]}
    assert (every["ann"]["email_source"], every["ann"]["email_commit_url"]) == ("profile", None)
    assert every["kai"]["email"] == "kai@example.com" and every["kai"]["email_source"] == "commit"
    assert every["kai"]["email_commit_url"] == f"https://github.com/kai/proj/commit/{'a' * 40}"
    for source, logins in (("profile", ["ann"]), ("commit", ["kai"])):
        page = (await admin.get(f"{DS}/candidates", params={"email_source": source})).json()
        assert [c["login"] for c in page["items"]] == logins
    csv = (await admin.get(f"{DS}/candidates/export", params={"email_source": "commit"})).text.strip().splitlines()
    assert len(csv) == 2 and csv[1].startswith("kai,")
    assert (await admin.get(f"{DS}/candidates", params={"email_source": "other"})).status_code == 422

    # Counts for the filter buttons, following the other filters; and the words typed in the search box.
    assert (await admin.get(f"{DS}/candidates/email-sources")).json() == {
        "profile": 1,
        "commit": 1,
        "contactout": 0,
        "csv": 0,
    }
    assert (await admin.get(f"{DS}/candidates/email-sources", params={"q": "kai"})).json() == {
        "profile": 0,
        "commit": 1,
        "contactout": 0,
        "csv": 0,
    }
    for word, logins in (("commit", ["kai"]), ("Public", ["ann"])):
        found = (await admin.get(f"{DS}/candidates", params={"q": word})).json()["items"]
        assert [c["login"] for c in found] == logins


async def test_the_same_search_again_needs_confirming(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    first = (await admin.post(f"{DS}/runs", json={"locations": ["Texas", "Ohio"], "keywords": ["python"]})).json()
    await steps()

    # Someone else, same conditions in another order and case: refused until confirmed, with what was run.
    me = await sourcer(admin, client_as)
    same = {"locations": ["ohio", "TEXAS"], "keywords": ["Python"]}
    refused = await me.post(f"{DS}/runs", json=same)
    assert refused.status_code == 409 and refused.json()["type"] == "duplicate_search"
    check = (await me.post(f"{DS}/runs/check", json=same)).json()
    assert [r["id"] for r in check["same"]] == [first["id"]] and check["same"][0]["user_name"] == first["user_name"]
    assert (check["already_searched"], check["total"]) == (2, 2)
    started = await me.post(f"{DS}/runs", json={**same, "confirm_duplicate": True})
    assert started.status_code == 201, started.text

    # Different conditions: no question asked; the overlap is counted.
    wider = {"locations": ["Texas", "Utah"], "keywords": ["python"]}
    assert (await me.post(f"{DS}/runs/check", json=wider)).json() == {"same": [], "already_searched": 1, "total": 2}
    assert (await me.post(f"{DS}/runs", json=wider)).status_code == 201


async def test_a_search_too_big_for_the_tokens_is_refused_and_a_long_one_confirmed(
    admin: httpx.AsyncClient, gh: FakeGitHub
) -> None:
    """Each location x skill pair can mean 1,000 users to look up: what would hold the tokens for more than a day
    isn't started, and one of several hours is started only once confirmed. More GitHub accounts, less time."""
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    states = [f"State {i}" for i in range(10)]
    skills = [f"skill{i}" for i in range(10)]

    small = (await admin.post(f"{DS}/runs/estimate", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    assert small["verdict"] == "ok" and small["searches"] == 1 and small["accounts"] == 1

    huge = {"locations": states, "keywords": skills}  # 100 pairs: about 70 hours with one account
    e = (await admin.post(f"{DS}/runs/estimate", json=huge)).json()
    assert e["verdict"] == "too_big" and e["searches"] == 100 and e["users"] == 100_000 and e["hours"] > 24
    refused = await admin.post(f"{DS}/runs", json={**huge, "confirm_long": True, "confirm_duplicate": True})
    assert refused.status_code == 422 and refused.json()["type"] == "search_too_big"
    assert "fewer locations or skills" in refused.json()["detail"]

    long = {"locations": states[:3], "keywords": skills[:4]}  # 12 pairs: about 8 hours
    assert (await admin.post(f"{DS}/runs/estimate", json=long)).json()["verdict"] == "long"
    asked = await admin.post(f"{DS}/runs", json=long)
    assert asked.status_code == 409 and asked.json()["type"] == "long_search"
    assert (await admin.post(f"{DS}/runs", json={**long, "confirm_long": True})).status_code == 201
    assert (await admin.get(f"{DS}/runs")).json()["total"] == 1  # nothing else was started


async def test_searches_per_day_are_limited_for_everyone_together(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    # Set on the Searches page by anyone with GitHub access (audited); only the listed values.
    me = await sourcer(admin, client_as)
    shown = (await me.get(f"{DS}/settings")).json()
    assert shown == {"searches_per_day": "3", "choices": ["1", "2", "3", "5", "10", "20", "off"], "can_edit": True}
    assert (await me.put(f"{DS}/settings", json={"searches_per_day": "7"})).status_code == 422
    changed = await me.put(f"{DS}/settings", json={"searches_per_day": "2"})
    assert changed.status_code == 200 and changed.json()["searches_per_day"] == "2"
    assert (await (await client_as(None)).put(f"{DS}/settings", json={"searches_per_day": "off"})).status_code == 403
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    assert (await me.get(f"{DS}/searches-today")).json() | {"resets_at": None} == {
        "limit": 2,
        "used": 0,
        "left": 2,
        "resets_at": None,
    }

    first = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    assert (await me.post(f"{DS}/runs", json={"locations": ["Ohio"], "keywords": ["python"]})).status_code == 201
    today = (await me.get(f"{DS}/searches-today")).json()
    assert (today["used"], today["left"]) == (2, 0)

    # The third of the day is refused, whoever starts it; resuming one already started is not a new search.
    refused = await admin.post(f"{DS}/runs", json={"locations": ["Utah"], "keywords": ["python"]})
    assert refused.status_code == 429 and refused.json()["type"] == "daily_search_limit"
    await admin.post(f"{DS}/runs/{first['id']}/stop")
    assert (await admin.post(f"{DS}/runs/{first['id']}/resume")).status_code == 200

    # "off": no limit.
    await admin.put(f"{DS}/settings", json={"searches_per_day": "off"})
    assert (await me.get(f"{DS}/searches-today")).json()["limit"] is None
    assert (await admin.post(f"{DS}/runs", json={"locations": ["Utah"], "keywords": ["python"]})).status_code == 201


async def test_the_developer_list_searches_filters_and_sorts(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    gh.results = {("Texas", "python"): ["ann", "bob"], ("Ohio", "rust"): ["cid"]}
    gh.profiles = {
        "ann": profile("ann", "ann@example.com", location="Austin, TX", followers=50, public_repos=3, hireable=True),
        "bob": profile("bob", "bob@example.com", location="Dallas", followers=5, public_repos=40, blog="bob.dev"),
        "cid": profile("cid", "cid@example.com", location="Columbus, Ohio", company="100%_Rust", followers=20),
    }
    await admin.post(f"{DS}/runs", json={"locations": ["Texas", "Ohio"], "keywords": ["python", "rust"]})
    await steps()

    async def logins(**params: Any) -> list[str]:
        res = await admin.get(f"{DS}/candidates", params=params)
        assert res.status_code == 200, res.text
        return [c["login"] for c in res.json()["items"]]

    assert sorted(await logins()) == ["ann", "bob", "cid"]
    # Every word must match somewhere: the found skill, the place they live, their name...
    assert sorted(await logins(q="python")) == ["ann", "bob"]
    assert await logins(q="python austin") == ["ann"]
    assert await logins(q='"columbus, ohio"') == ["cid"]
    assert await logins(q="100%_") == ["cid"]  # % and _ are plain characters
    assert await logins(q="50%") == []
    # Filters.
    assert await logins(lives_in="dallas") == ["bob"]
    assert sorted(await logins(min_followers=20)) == ["ann", "cid"]
    assert await logins(min_repos=10) == ["bob"]
    assert await logins(hireable="true") == ["ann"]
    assert await logins(has_website="true") == ["bob"]
    assert await logins(keyword="rust") == ["cid"] and await logins(location="Texas", keyword="rust") == []
    # Several skills or locations: any of them.
    assert sorted(await logins(keyword=["rust", "python"])) == ["ann", "bob", "cid"]
    assert await logins(location=["Ohio", "Utah"]) == ["cid"]
    today = datetime.now(UTC).date()
    assert len(await logins(added_from=today.isoformat(), added_to=today.isoformat())) == 3
    assert await logins(added_from=(today + timedelta(days=1)).isoformat()) == []
    # Sorts.
    assert await logins(sort="followers") == ["ann", "cid", "bob"]
    assert await logins(sort="repos") == ["bob", "cid", "ann"]  # 40, 5 (the default), 3
    assert await logins(sort="name") == ["ann", "bob", "cid"]
    assert (await admin.get(f"{DS}/candidates", params={"sort": "random"})).status_code == 422
    assert (await admin.get(f"{DS}/candidates", params={"min_followers": -1})).status_code == 422
    # The filters' choices, with counts; the counts by email source follow the other filters.
    facets = (await admin.get(f"{DS}/candidates/facets")).json()
    assert facets["keywords"] == [{"value": "python", "count": 2}, {"value": "rust", "count": 1}]
    assert facets["locations"] == [{"value": "Texas", "count": 2}, {"value": "Ohio", "count": 1}]
    assert (await admin.get(f"{DS}/candidates/email-sources", params={"min_followers": 20})).json()["profile"] == 2
    csv = (await admin.get(f"{DS}/candidates/export", params={"keyword": "rust"})).text.strip().splitlines()
    assert len(csv) == 2 and csv[1].startswith("cid,")


async def test_everyone_marks_developers_in_bulk_and_filters_and_exports_by_status(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    gh.results = {("Texas", "python"): ["ann", "bob", "cid"]}
    gh.profiles = {name: profile(name, f"{name}@example.com") for name in ("ann", "bob", "cid")}
    await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})
    await steps()
    ids = {c["login"]: c["id"] for c in (await admin.get(f"{DS}/candidates")).json()["items"]}
    employee = await client_as("employee")

    async def logins(who: httpx.AsyncClient, **params: Any) -> list[str]:
        res = await who.get(f"{DS}/candidates", params=params)
        assert res.status_code == 200, res.text
        return sorted(c["login"] for c in res.json()["items"])

    # Several at once; marking again changes the status rather than adding a second mark.
    marked = await employee.post(f"{DS}/candidates/status", json={"status": "seen", "ids": [ids["ann"], ids["bob"]]})
    assert marked.status_code == 200 and marked.json() == {"updated": 2}
    await employee.post(f"{DS}/candidates/status", json={"status": "contacted", "ids": [ids["bob"]]})
    # The administrator marks every developer matching a filter (here: the search box).
    every = await admin.post(
        f"{DS}/candidates/status", params={"q": "cid"}, json={"status": "not_fit", "all_matching": True}
    )
    assert every.json() == {"updated": 1}

    rows = {c["login"]: c for c in (await admin.get(f"{DS}/candidates")).json()["items"]}
    assert rows["bob"]["my_status"] is None and [(m["status"], m["mine"]) for m in rows["bob"]["marks"]] == [
        ("contacted", False)
    ]
    assert rows["cid"]["my_status"] == "not_fit" and rows["ann"]["marks"][0]["status"] == "seen"

    # Filters: by anyone (the default) or only by me.
    assert await logins(admin, status="contacted") == ["bob"]
    assert await logins(admin, status="none") == []
    assert await logins(admin, status="none", status_by="me") == ["ann", "bob"]
    assert await logins(employee, status="seen", status_by="me") == ["ann"]
    assert (await admin.get(f"{DS}/candidates", params={"status": "maybe"})).status_code == 422
    # Several statuses: any of them; "me:" ones by me, the others by anyone.
    assert await logins(admin, status=["contacted", "not_fit"]) == ["bob", "cid"]
    assert await logins(employee, status=["me:seen", "me:none"]) == ["ann", "cid"]
    assert await logins(admin, status=["me:none", "replied"]) == ["ann", "bob"]
    assert (await admin.get(f"{DS}/candidates", params={"status": "me:maybe"})).status_code == 422
    counts = (await employee.get(f"{DS}/candidates/status-counts", params={"status_by": "me"})).json()
    assert counts == {"none": 1, "seen": 1, "contacted": 1, "replied": 0, "not_fit": 0}
    counts = (await employee.get(f"{DS}/candidates/status-counts", params={"status": "seen"})).json()
    assert counts == {"none": 0, "seen": 1, "contacted": 1, "replied": 0, "not_fit": 1}  # ignores its own status

    # Export: my status, and everyone's.
    csv = (await employee.get(f"{DS}/candidates/export", params={"status": "contacted"})).text.strip().splitlines()
    assert len(csv) == 2 and csv[1].startswith("bob,")
    assert csv[1].split(",")[-2] == "Contacted" and csv[1].split(",")[-1].endswith(": Contacted")

    # Clearing removes only one's own mark.
    await admin.post(f"{DS}/candidates/status", json={"status": None, "ids": list(ids.values())})
    assert await logins(admin, status="none") == ["cid"]
    assert (await admin.post(f"{DS}/candidates/status", json={"status": "seen", "ids": []})).status_code == 422
    assert (
        await admin.post(f"{DS}/candidates/status", json={"status": "great", "ids": [ids["ann"]]})
    ).status_code == 422


async def test_removing_developers_from_the_list(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    gh.results = {("Texas", "python"): ["ann", "bob", "cid", "dan"]}
    gh.profiles = {name: profile(name, f"{name}@example.com") for name in ("ann", "bob", "cid", "dan")}
    await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})
    await steps()
    ids = {c["login"]: c["id"] for c in (await admin.get(f"{DS}/candidates")).json()["items"]}
    employee = await client_as("employee")
    await employee.post(f"{DS}/candidates/status", json={"status": "seen", "ids": [ids["ann"]]})

    async def logins() -> list[str]:
        return sorted(c["login"] for c in (await admin.get(f"{DS}/candidates")).json()["items"])

    # Someone else's finds stay: only the finder, or an administrator, removes them.
    kept = await employee.post(f"{DS}/candidates/remove", json={"ids": [ids["ann"]]})
    assert kept.status_code == 200 and kept.json() == {"removed": 0, "not_yours": 1}
    # The administrator removes the ticked ones (with everyone's marks on them), then every one matching a filter.
    gone = await admin.post(f"{DS}/candidates/remove", json={"ids": [ids["ann"], ids["bob"]]})
    assert gone.json() == {"removed": 2, "not_yours": 0}
    assert await logins() == ["cid", "dan"]
    every = await admin.post(f"{DS}/candidates/remove", params={"q": "cid"}, json={"all_matching": True})
    assert every.json() == {"removed": 1, "not_yours": 0}
    assert await logins() == ["dan"]
    # Removed again (already gone): nothing to do.
    assert (await admin.post(f"{DS}/candidates/remove", json={"ids": [ids["ann"]]})).json()["removed"] == 0
    assert (await admin.post(f"{DS}/candidates/remove", json={"ids": []})).status_code == 422

    # A later search doesn't bring them back.
    await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"], "confirm_duplicate": True})
    await steps()
    assert await logins() == ["dan"]

    logs = (await admin.get("/api/v1/audit-logs", params={"action": "github.developers.remove"})).json()["items"]
    assert sorted(len(entry["after"]["emails"]) for entry in logs) == [1, 2]


async def test_stop_resume_and_a_new_search_replacing_the_last(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    gh.results = {("Texas", "python"): ["ann", "bob"]}
    gh.profiles = {"ann": profile("ann", "ann@example.com"), "bob": profile("bob", "bob@example.com")}
    first = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    stopped = (await admin.post(f"{DS}/runs/{first['id']}/stop")).json()
    assert stopped["status"] == "stopped"
    await steps()
    assert (await admin.get(f"{DS}/runs/{first['id']}")).json()["checked"] == 0  # stopped: nothing happens

    resumed = (await admin.post(f"{DS}/runs/{first['id']}/resume")).json()
    assert resumed["status"] == "running"
    # A new search with other conditions stops this one where it is.
    second = (await admin.post(f"{DS}/runs", json={"locations": ["Ohio"], "keywords": ["rust"]})).json()
    assert (await admin.get(f"{DS}/runs/{first['id']}")).json()["status"] == "stopped"
    await steps()
    assert (await admin.get(f"{DS}/runs/{second['id']}")).json()["status"] == "done"
    runs = (await admin.get(f"{DS}/runs")).json()
    assert runs["total"] == 2 and runs["items"][0]["id"] == second["id"]

    blank = await admin.post(f"{DS}/runs", json={"locations": [" "], "keywords": ["python"]})
    assert blank.status_code == 422


async def test_github_operations_are_in_the_audit_log_with_who_did_them(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    me = await sourcer(admin, client_as)
    whoami = (await me.get("/api/v1/auth/me")).json()
    await me.post(f"{DS}/tokens", json={"token": GOOD, "label": "Mine"})
    gh.results = {("Texas", "python"): ["ann", "bob"]}
    gh.profiles = {"ann": profile("ann", "ann@example.com"), "bob": profile("bob", "bob@example.com")}
    run = (await me.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    await me.post(f"{DS}/runs/{run['id']}/stop")
    await me.post(f"{DS}/runs/{run['id']}/resume")
    await steps()
    ids = [c["id"] for c in (await me.get(f"{DS}/candidates")).json()["items"]]
    await me.post(f"{DS}/candidates/status", json={"status": "seen", "ids": ids})
    assert (await me.get(f"{DS}/candidates/export", params={"keyword": "python"})).status_code == 200

    logs = (await admin.get("/api/v1/audit-logs", params={"action": "github.", "page_size": 50})).json()["items"]
    entries = [(e["action"], e["actor_user_id"], e["actor_name"]) for e in reversed(logs)]
    actions = [a for a, _, _ in entries]
    # Only these: stopping, resuming, statuses and tokens aren't logged.
    assert actions == ["github.search.started", "github.developers.download"]
    assert {(uid, name) for _, uid, name in entries} == {(whoami["id"], whoami["full_name"])}
    by_action = {e["action"]: e["after"] for e in logs}
    assert by_action["github.search.started"]["locations"] == ["Texas"]
    assert by_action["github.search.started"]["searches"] == 1
    assert by_action["github.developers.download"] == {"developers": 2, "keyword": ["python"]}


async def test_at_the_rate_limit_it_moves_to_the_next_token_then_pauses(
    admin: httpx.AsyncClient, gh: FakeGitHub
) -> None:
    await admin.post(f"{DS}/tokens", json={"label": "first", "token": GOOD})
    await admin.post(f"{DS}/tokens", json={"label": "second", "token": SPARE})
    gh.results = {("Texas", "python"): ["ann"]}
    gh.profiles = {"ann": profile("ann", "ann@example.com")}
    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()

    gh.limited = {GOOD}
    await steps()
    assert (await admin.get(f"{DS}/runs/{run['id']}")).json()["status"] == "done"  # finished on the second token
    tokens = {t["label"]: t for t in (await admin.get(f"{DS}/tokens")).json()}
    assert tokens["first"]["limited_until"] and tokens["second"]["last_used_at"]

    # Every token at its limit: paused until the earliest reset, with the reason.
    gh.limited = {GOOD, SPARE}
    gh.results[("Ohio", "python")] = ["bob"]
    again = (await admin.post(f"{DS}/runs", json={"locations": ["Ohio"], "keywords": ["python"]})).json()
    await steps()
    paused = (await admin.get(f"{DS}/runs/{again['id']}")).json()
    assert paused["status"] == "paused" and paused["resume_at"] and "rate limit" in paused["note"]


async def test_a_token_low_on_budget_slows_down_and_the_next_token_carries_on(
    admin: httpx.AsyncClient, gh: FakeGitHub
) -> None:
    await admin.post(f"{DS}/tokens", json={"label": "first", "token": GOOD})
    gh.results = {("Texas", "python"): ["ann", "bob", "cid"]}
    gh.profiles = {x: profile(x, f"{x}@example.com") for x in ("ann", "bob", "cid")}
    now = datetime.now(UTC)
    gh.budget[GOOD] = (10, now + timedelta(seconds=1000))  # 10 left for 1,000s: one request every 100s
    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()

    await service.work_once(SessionLocal, now)  # the search page
    await service.work_once(SessionLocal, now)  # ann
    for _ in range(3):
        await service.work_once(SessionLocal, now + timedelta(seconds=50))  # paced: nothing sent
    state = (await admin.get(f"{DS}/runs/{run['id']}")).json()
    assert state["status"] == "running" and state["checked"] == 1
    assert [p for _, p in gh.calls].count("/users/bob") == 0

    await service.work_once(SessionLocal, now + timedelta(seconds=101))  # its pace allows the next one
    assert (await admin.get(f"{DS}/runs/{run['id']}")).json()["checked"] == 2

    # A second token is used while the first waits for its pace.
    await admin.post(f"{DS}/tokens", json={"label": "second", "token": SPARE})
    await service.work_once(SessionLocal, now + timedelta(seconds=150))
    assert gh.calls[-1] == (SPARE, "/users/cid")
    assert (await admin.get(f"{DS}/runs/{run['id']}")).json()["status"] == "done"


async def test_tokens_of_one_github_account_share_its_pace(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    await admin.post(f"{DS}/tokens", json={"token": SPARE})
    async with SessionLocal() as s:  # both made on the same GitHub account
        await s.execute(update(GithubToken).values(github_login="same-person"))
        await s.commit()
    gh.results = {("Texas", "python"): ["ann", "bob"]}
    gh.profiles = {x: profile(x, f"{x}@example.com") for x in ("ann", "bob")}
    now = datetime.now(UTC)
    reset = now + timedelta(seconds=1000)
    gh.budget = {GOOD: (10, reset), SPARE: (10, reset)}  # one budget: 10 left for 1,000s
    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()

    await service.work_once(SessionLocal, now)  # the search page
    await service.work_once(SessionLocal, now)  # ann
    await service.work_once(SessionLocal, now + timedelta(seconds=50))  # the other token waits too: same account
    assert (await admin.get(f"{DS}/runs/{run['id']}")).json()["checked"] == 1


async def test_a_repeated_secondary_limit_waits_longer_each_time(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    await admin.post(f"{DS}/tokens", json={"label": "first", "token": GOOD})
    gh.results = {("Texas", "python"): ["ann"]}
    gh.profiles = {"ann": profile("ann", "ann@example.com")}
    await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})
    gh.secondary = {GOOD}
    now = datetime.now(UTC)
    waits = []
    for _ in range(3):
        await service.work_once(SessionLocal, now)
        async with SessionLocal() as s:
            until = (await s.execute(select(GithubToken.limited_until))).scalar_one()
        assert until is not None
        waits.append(round((until - now).total_seconds()))
        now = until + timedelta(seconds=1)
    assert waits == [60, 120, 240]  # at least GitHub's retry-after (30s), at least a minute, doubling


async def test_searches_share_everyones_tokens_picked_at_random(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    import random

    monkeypatch.setattr(service.random, "shuffle", random.Random(7).shuffle)  # random, but the same every run
    await admin.post(f"{DS}/tokens", json={"label": "admin's", "token": GOOD})
    await admin.post(f"{DS}/tokens", json={"label": "admin's spare", "token": SPARE})
    logins = [f"dev{i}" for i in range(30)]
    gh.results = {("Texas", "python"): logins}
    gh.profiles = {x: profile(x, f"{x}@example.com") for x in logins}

    # Someone with no token of their own: their search runs on the others' tokens, spread over all of them.
    me = await sourcer(admin, client_as)
    assert (await me.get(f"{DS}/tokens")).json() == []
    run = (await me.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    await steps(100)
    state = (await me.get(f"{DS}/runs/{run['id']}")).json()
    assert (state["status"], state["saved"]) == ("done", 30)
    used = [t for t, p in gh.calls if p.startswith("/users/") or p == "/search/users"]
    assert set(used) == {GOOD, SPARE} and min(used.count(GOOD), used.count(SPARE)) >= 5


async def test_a_deactivated_persons_token_is_no_longer_used(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    me = await sourcer(admin, client_as)
    assert (await me.post(f"{DS}/tokens", json={"token": GOOD})).status_code == 201
    my_id = (await me.get("/api/v1/auth/me")).json()["id"]
    async with SessionLocal() as s:  # they leave
        await s.execute(update(User).where(User.id == uuid.UUID(my_id)).values(is_active=False))
        await s.commit()

    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    await steps()
    paused = (await admin.get(f"{DS}/runs/{run['id']}")).json()
    assert paused["status"] == "paused" and "No working GitHub token" in paused["note"]
    assert not [c for c in gh.calls if c[1] == "/search/users"]
    [t] = (await admin.get(f"{DS}/tokens/everyone")).json()
    assert t["owner_active"] is False


async def test_without_a_working_token_it_waits(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    await steps()
    paused = (await admin.get(f"{DS}/runs/{run['id']}")).json()
    assert paused["status"] == "paused" and "Sourcing → Keys & Proxies" in paused["note"]


async def test_developers_searches_and_tokens_are_shared_and_only_owners_act_on_them(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    employee = await client_as("employee")
    assert (await employee.get(f"{DS}/runs")).status_code == 200  # every employee can search

    me = await sourcer(admin, client_as)
    tok = await me.post(f"{DS}/tokens", json={"token": GOOD})
    assert tok.status_code == 201, tok.text
    gh.results = {("Texas", "python"): ["ann"]}
    gh.profiles = {"ann": profile("ann", "ann@example.com")}
    run = (await me.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    await steps()
    state = (await me.get(f"{DS}/runs/{run['id']}")).json()
    # The last search ends on a short page: its developers are still checked before the run is done.
    assert (state["status"], state["checked"], state["saved"]) == ("done", 1, 1)
    mine = (await me.get(f"{DS}/candidates")).json()["items"]
    assert [c["login"] for c in mine] == ["ann"] and mine[0]["found_by"] == run["user_id"]

    # Someone else sees my search and my token (never its value), but can't stop, resume, check or remove them.
    other = await client_as("sourcer")
    seen = (await other.get(f"{DS}/runs")).json()["items"]
    assert [(r["id"], r["user_name"], r["mine"], r["can_manage"]) for r in seen] == [
        (run["id"], run["user_name"], False, False)
    ]
    assert (await other.get(f"{DS}/runs", params={"mine": "true"})).json()["total"] == 0
    assert (await other.get(f"{DS}/runs/{run['id']}")).status_code == 200
    assert (await other.post(f"{DS}/runs/{run['id']}/stop")).status_code == 403
    assert (await other.post(f"{DS}/runs/{run['id']}/resume")).status_code == 403
    assert (await other.get(f"{DS}/tokens")).json() == []  # one's own, for searching and managing
    shared_tokens = await employee.get(f"{DS}/tokens/everyone")
    assert GOOD not in shared_tokens.text and "token_encrypted" not in shared_tokens.text
    [t] = shared_tokens.json()
    assert (t["owner_name"], t["hint"], t["mine"], t["user_id"]) == (run["user_name"], GOOD[-4:], False, run["user_id"])
    # Anyone checks any token (searches share them); only its owner removes it.
    checked = await other.post(f"{DS}/tokens/{t['id']}/check")
    assert checked.status_code == 200, checked.text
    assert checked.json()["status"] == "ok" and GOOD not in checked.text
    assert (await other.delete(f"{DS}/tokens/{t['id']}")).status_code == 404
    assert (await me.get(f"{DS}/tokens/everyone")).json()[0]["mine"] is True
    for viewer in (other, employee):
        shared = (await viewer.get(f"{DS}/candidates")).json()["items"]
        assert [(c["login"], c["found_by_name"]) for c in shared] == [("ann", run["user_name"])]
    finders = (await employee.get(f"{DS}/candidates/finders")).json()
    assert finders == [{"user_id": run["user_id"], "name": run["user_name"], "found": 1}]
    by_me = await employee.get(f"{DS}/candidates", params={"found_by": run["user_id"]})
    assert by_me.json()["total"] == 1
    csv = (await employee.get(f"{DS}/candidates/export")).text.strip().splitlines()
    assert csv[0].endswith(",found_by,my_status,team_status") and csv[1].endswith(f",{run['user_name']},,")

    everyone = (await admin.get(f"{DS}/runs")).json()["items"]
    assert [(r["id"], r["can_manage"]) for r in everyone] == [(run["id"], True)]  # administrators can stop any
    assert (await admin.get(f"{DS}/candidates")).json()["total"] == 1


async def test_a_user_without_an_email_is_never_looked_up_again(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    gh.results = {("Texas", "python"): ["bob"], ("Texas", "go"): ["bob"]}
    gh.profiles = {"bob": profile("bob")}
    await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})
    await steps()
    assert (await admin.get(f"{DS}/candidates")).json()["total"] == 0

    gh.profiles["bob"]["email"] = "bob@example.com"  # he adds one
    later = datetime.now(UTC) + timedelta(days=365)
    again = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["go"]})).json()
    for _ in range(10):
        await service.work_once(SessionLocal, later)
    # Looked up once already: never again, however long ago.
    assert (await admin.get(f"{DS}/candidates")).json()["total"] == 0
    assert [p for _, p in gh.calls].count("/users/bob") == 1
    assert (await admin.get(f"{DS}/runs/{again['id']}")).json()["checked"] == 0


async def test_a_developer_someone_else_found_is_not_looked_up_again(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    gh.results = {("Texas", "python"): ["ann", "bob"]}
    gh.profiles = {"ann": profile("ann", "ann@example.com"), "bob": profile("bob", "bob@example.com")}
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})
    await steps()

    gh.results[("Texas", "python")] = ["ann", "bob", "cid"]
    gh.profiles["cid"] = profile("cid", "cid@example.com")
    me = await sourcer(admin, client_as)
    await me.post(f"{DS}/tokens", json={"token": SPARE})
    before = len(gh.calls)
    run = (
        await me.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"], "confirm_duplicate": True})
    ).json()
    await steps()
    assert [p for _, p in gh.calls[before:] if p.startswith("/users/")] == ["/users/cid"]
    state = (await me.get(f"{DS}/runs/{run['id']}")).json()
    assert (state["status"], state["checked"], state["saved"]) == ("done", 1, 1)
    found = (await me.get(f"{DS}/candidates")).json()["items"]
    assert sorted(c["login"] for c in found) == ["ann", "bob", "cid"]  # shared: one row each


async def test_token_expiry_is_shown_and_an_expired_token_is_skipped(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    soon = datetime.now(UTC) + timedelta(days=3)
    gh.expiry = {GOOD: soon.strftime("%Y-%m-%d %H:%M:%S UTC"), SPARE: "2020-01-01 00:00:00 UTC"}
    expired = await admin.post(f"{DS}/tokens", json={"label": "old", "token": SPARE})
    assert expired.status_code == 422 and "expired" in expired.text.lower()

    added = (await admin.post(f"{DS}/tokens", json={"label": "first", "token": GOOD})).json()
    assert added["expires_at"][:10] == soon.strftime("%Y-%m-%d")

    # Once the date passes, a search skips it and it shows as not working, with why.
    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    later = soon + timedelta(days=1)
    await service.work_once(SessionLocal, later)
    token = (await admin.get(f"{DS}/tokens")).json()[0]
    assert token["status"] == "invalid" and token["last_error"].startswith("Expired on")
    paused = (await admin.get(f"{DS}/runs/{run['id']}")).json()
    assert paused["status"] == "paused" and "Sourcing → Keys & Proxies" in paused["note"]


async def test_a_token_can_be_checked_again(admin: httpx.AsyncClient, gh: FakeGitHub) -> None:
    token = (await admin.post(f"{DS}/tokens", json={"token": GOOD})).json()
    async with SessionLocal() as s:
        row = await s.get(GithubToken, token["id"])
        assert row is not None
        row.status, row.last_error = "invalid", "GitHub refused the token (revoked or expired)"
        await s.commit()
    checked = await admin.post(f"{DS}/tokens/{token['id']}/check")
    assert checked.status_code == 200, checked.text
    assert (checked.json()["status"], checked.json()["last_error"]) == ("ok", None)

    gh.limited = {GOOD}  # at its limit: still working, used again after the reset
    limited = (await admin.post(f"{DS}/tokens/{token['id']}/check")).json()
    assert limited["status"] == "ok" and limited["limited_until"]


async def test_a_repository_blocked_for_legal_reasons_is_skipped_rather_than_retried(
    admin: httpx.AsyncClient, gh: FakeGitHub
) -> None:
    """HTTP 451 (e.g. a DMCA takedown) is the same from every address: the developer is passed over, the search
    goes on."""
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    gh.results = {("Texas", "python"): ["kai", "ann"]}
    gh.profiles = {"kai": profile("kai"), "ann": profile("ann", "ann@example.com")}
    gh.commit_emails, gh.blocked = {"kai": "kai@example.com"}, {"kai"}
    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    await steps()

    assert [c["login"] for c in (await admin.get(f"{DS}/candidates")).json()["items"]] == ["ann"]
    done = (await admin.get(f"{DS}/runs/{run['id']}")).json()
    assert done["status"] == "done", done


async def test_a_repository_blocked_for_its_terms_is_skipped_and_no_token_is_blamed(
    admin: httpx.AsyncClient, client_as: ClientFactory, gh: FakeGitHub
) -> None:
    """GitHub answers HTTP 403 "Repository access blocked" for a repository it took down for its terms (e.g. malware).
    That is about the repository, not the token: the developer is passed over and every token stays working. (It used
    to mark each token invalid in turn, as the developer was retried with the next one.)"""
    await admin.post(f"{DS}/tokens", json={"label": "one", "token": GOOD})
    me = await sourcer(admin, client_as)
    await me.post(f"{DS}/tokens", json={"label": "two", "token": SPARE})
    gh.results = {("Texas", "python"): ["kai", "ann"]}
    gh.profiles = {"kai": profile("kai"), "ann": profile("ann", "ann@example.com")}
    gh.commit_emails, gh.tos_blocked = {"kai": "kai@example.com"}, {"kai"}
    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    await steps()

    assert [c["login"] for c in (await admin.get(f"{DS}/candidates")).json()["items"]] == ["ann"]
    assert (await admin.get(f"{DS}/runs/{run['id']}")).json()["status"] == "done"
    tokens = (await admin.get(f"{DS}/tokens/everyone")).json()
    assert {t["label"]: (t["status"], t["last_error"]) for t in tokens} == {"one": ("ok", None), "two": ("ok", None)}
    blocked = httpx.Response(403, json={"message": "Repository access blocked", "block": {"reason": "tos"}})
    assert github._reply(blocked, datetime.now(UTC)).kind == "not_found"
    assert github._reply(httpx.Response(403, json={"message": "Forbidden"}), datetime.now(UTC)).kind == "bad_token"


async def test_a_commit_list_github_keeps_failing_on_is_given_up_on_and_shown_in_the_activity_log(
    admin: httpx.AsyncClient, gh: FakeGitHub
) -> None:
    """GitHub answering HTTP 500 for one developer's commits every time (a huge repository timing out) must not hold
    the search on them for ever: asked twice, then their commit email is passed over, and the search's activity log
    says so with what GitHub answered. A single 500 is asked again and the email still found."""
    await admin.post(f"{DS}/tokens", json={"token": GOOD})
    gh.results = {("Texas", "python"): ["kai", "ann"]}
    gh.profiles = {"kai": profile("kai"), "ann": profile("ann")}
    gh.commit_emails = {"kai": "kai@example.com", "ann": "ann@example.com"}
    gh.commits_failing = {"kai": 1000, "ann": 1}
    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    await steps()

    assert [c["login"] for c in (await admin.get(f"{DS}/candidates")).json()["items"]] == ["ann"]
    done = (await admin.get(f"{DS}/runs/{run['id']}")).json()
    assert done["status"] == "done" and done["checked"] == 2, done
    log = (await admin.get(f"{DS}/runs/{run['id']}/log")).json()
    assert log[0]["text"] == "Finished: 2 checked, 1 saved" and log[-1]["text"].startswith("Started: 1 searches")
    skipped = next(e for e in log if e["text"].startswith("No commit email for kai"))
    assert skipped["level"] == "warn" and "HTTP 500" in skipped["text"]
    assert skipped["detail"]["status"] == 500 and skipped["detail"]["github_request_id"] == "ABCD:1234"
    assert skipped["detail"]["request"] == "GET /repos/kai/proj/commits?author=kai&per_page=1" and GOOD not in str(log)
    assert not any("ann" in e["text"] for e in log)  # one failure, asked again: nothing to report


async def test_a_pause_is_logged_once_with_a_count_while_it_keeps_happening(admin: httpx.AsyncClient) -> None:
    run = (await admin.post(f"{DS}/runs", json={"locations": ["Texas"], "keywords": ["python"]})).json()
    async with SessionLocal() as s:
        row = await s.get(DevSearchRun, uuid.UUID(run["id"]))
        assert row is not None
        for _ in range(3):
            row.status = "running"
            await service.step(s, row)
        await s.commit()
    log = (await admin.get(f"{DS}/runs/{run['id']}/log")).json()
    assert [(e["level"], e["count"]) for e in log] == [("warn", 3), ("info", 1)]
    assert log[0]["text"].startswith("No working GitHub token")


def test_http_451_for_the_whole_server_is_a_failure_that_names_the_proxy_not_a_skip() -> None:
    """A blocked repository is skipped; GitHub refusing this server (its location) is not: that needs a proxy."""
    now = datetime.now(UTC)
    blocked = httpx.Response(451, json={"message": "Repository access blocked", "block": {"reason": "dmca"}})
    assert github._reply(blocked, now).kind == "not_found"
    refused = httpx.Response(451, json={"message": "Access restricted due to trade controls"})
    reply = github._reply(refused, now)
    assert reply.kind == "failed" and "this server's address" in reply.message and "Proxies" in reply.message
    assert "trade controls" in reply.message
    assert github._reply(httpx.Response(451, content=b"<html>"), now).kind == "failed"
