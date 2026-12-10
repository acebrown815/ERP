"""The GitHub REST API, with one person's token; through that token's proxy (Sourcing -> Keys & Proxies), if any.
Tests replace `transport` with an httpx.MockTransport."""

import asyncio
import re
from collections import deque
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx
import structlog

log = structlog.get_logger()

API = "https://api.github.com"
TIMEOUT_SECONDS = 30.0
PER_PAGE = 100  # the search API's maximum
SEARCH_RESULT_CAP = 1000  # the search API shows only the first 1,000 results of a query
# Repos checked for a commit email, most recently pushed first, when the profile has none: each is one more request.
REPOS_CHECKED = 3
RETRY_DELAY_SECONDS = 3.0  # before asking again after GitHub's own error (HTTP 5xx)
_EMAIL = re.compile(r"[^\s@<>,;]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_COMMIT_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", re.IGNORECASE)

transport: httpx.AsyncBaseTransport | None = None


@dataclass(frozen=True)
class Budget:
    """GitHub's x-ratelimit-* headers: `remaining` requests in `resource` (core, search, ...) until `reset_at`."""

    resource: str
    remaining: int
    reset_at: datetime


@dataclass
class Reply:
    """ok: `data` is the answer. Otherwise one of: limited (until `reset_at`), bad_token, not_found, failed."""

    kind: str
    data: Any = None
    reset_at: datetime | None = None
    message: str = ""
    status_code: int | None = None
    # When the token expires, from GitHub's github-authentication-token-expiration header (None: no expiry, or unsent).
    token_expires_at: datetime | None = None
    # The token's budget after the (last) request, and how many requests this reply took; for pacing.
    budget: Budget | None = None
    requests: int = 1
    # limited by a secondary (anti-abuse) limit rather than an empty hourly/minute budget
    secondary: bool = False
    # What went wrong, for the search's activity log: the request (never the token), GitHub's answer and its
    # request id (x-github-request-id, which GitHub support asks for).
    detail: dict[str, Any] | None = None
    # ok, but part of the answer was given up on (e.g. the commit email after GitHub kept failing): why
    skipped: str = ""
    # The proxy couldn't carry the request at all (unreachable, login refused): no answer from GitHub.
    proxy_failed: bool = False
    # GitHub refused the address the request came from (HTTP 451): the proxy's problem, not the token's.
    address_refused: bool = False


@dataclass(frozen=True)
class CommitContact:
    email: str
    commit_url: str


def _headers(token: str) -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "erp-dev-search",
    }


def _expires_at(response: httpx.Response) -> datetime | None:
    """GitHub sends "2026-12-24 10:00:00 UTC" (or with a +hhmm offset) for tokens that expire."""
    raw = response.headers.get("github-authentication-token-expiration", "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S %z"):
        try:
            parsed = datetime.strptime(raw, fmt)
        except ValueError:
            continue
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def _reset_at(response: httpx.Response, now: datetime) -> datetime:
    """When the limit lifts: Retry-After (secondary limits), else X-RateLimit-Reset, else a minute."""
    retry_after = response.headers.get("retry-after", "")
    if retry_after.isdigit():
        return now + timedelta(seconds=int(retry_after))
    reset = response.headers.get("x-ratelimit-reset", "")
    if reset.isdigit():
        return max(datetime.fromtimestamp(int(reset), UTC), now) + timedelta(seconds=1)
    return now + timedelta(minutes=1)


PROXY_SCHEMES = ("http", "https", "socks5", "socks5h")


@dataclass(frozen=True)
class Via:
    """What the next requests go through: the proxy of the token they use (proxies.exit_for() sets it before the
    token's requests). url None: direct. Never logged: the url holds a password."""

    url: str | None = None
    proxy_id: Any = None  # the GithubProxy row's id, for counting
    # Set when the proxy can't be used (its address can't be read): requests fail with this rather than go direct,
    # which would show the server's address.
    problem: str | None = None


# Per task (each API request, the worker's loop), so two tokens' requests never cross proxies.
_via: ContextVar[Via] = ContextVar("github_via", default=Via())  # noqa: B039 (frozen: never changed in place)

# How GitHub answered through each proxy, by (proxy id, hour): proxies.save_stats() moves them to the database.
STAT_KINDS = ("requests", "limited", "blocked", "failed")
_stats: dict[tuple[Any, datetime], dict[str, int]] = {}
# Per proxy, in this process: requests in a row it couldn't carry at all (any answer from GitHub resets it), and when
# its recent requests were sent (to tell one carrying too much). proxies.exit_for() moves tokens on these.
_failures: dict[Any, int] = {}
_recent: dict[Any, deque[datetime]] = {}
RECENT_WINDOW = timedelta(minutes=10)


def use_proxy(url: str | None, *, problem: str | None = None, proxy_id: Any = None) -> None:
    _via.set(Via(url or None, proxy_id if url else None, problem))


def proxy() -> str | None:
    return _via.get().url


def current_proxy_id() -> Any:
    """The saved proxy the requests go through now (None: direct)."""
    return _via.get().proxy_id


def take_stats() -> dict[tuple[Any, datetime], dict[str, int]]:
    """The counts since the last call, emptied."""
    global _stats
    out, _stats = _stats, {}
    return out


def failures_in_a_row(proxy_id: Any) -> int:
    return _failures.get(proxy_id, 0)


def recent_requests(proxy_id: Any, now: datetime) -> int:
    """Requests sent through the proxy in the last RECENT_WINDOW (by this process)."""
    sent = _recent.get(proxy_id)
    if not sent:
        return 0
    while sent and sent[0] <= now - RECENT_WINDOW:
        sent.popleft()
    return len(sent)


def forget(proxy_id: Any = None) -> None:
    """Drops what's counted in memory about one proxy (None: all of them)."""
    if proxy_id is None:
        _failures.clear()
        _recent.clear()
        return
    _failures.pop(proxy_id, None)
    _recent.pop(proxy_id, None)


def _count(now: datetime, kind: str | None) -> None:
    proxy_id = _via.get().proxy_id
    if proxy_id is None:
        return
    hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    row = _stats.setdefault((proxy_id, hour), dict.fromkeys(STAT_KINDS, 0))
    row["requests"] += 1
    if kind:
        row[kind] += 1
    _recent.setdefault(proxy_id, deque()).append(now)
    if kind == "failed":
        _failures[proxy_id] = _failures.get(proxy_id, 0) + 1
    else:
        _failures.pop(proxy_id, None)


def _proxy_failed(now: datetime, message: str) -> Reply:
    _count(now, "failed")
    return Reply("failed", message=message, proxy_failed=True)


def _client(via: str | None) -> httpx.AsyncClient:
    if via is not None and transport is None:  # tests' MockTransport answers directly
        return httpx.AsyncClient(base_url=API, timeout=TIMEOUT_SECONDS, proxy=via)
    return httpx.AsyncClient(base_url=API, timeout=TIMEOUT_SECONDS, transport=transport)


async def get(token: str, path: str, *, now: datetime | None = None) -> Reply:
    now = now or datetime.now(UTC)
    via = proxy()
    problem = _via.get().problem
    if problem:
        return _unsent(Reply("failed", message=problem, proxy_failed=True), path, "proxy unusable")
    try:
        async with _client(via) as client:
            response = await client.get(path, headers=_headers(token))
    except httpx.ProxyError as e:
        # The message names the cause, never the proxy's address or password.
        failed = _proxy_failed(now, f"could not reach GitHub through the proxy ({type(e).__name__})")
        return _unsent(failed, path, _error_text(e))
    except httpx.HTTPError as e:
        if via:
            failed = _proxy_failed(now, f"could not reach GitHub through the proxy ({type(e).__name__})")
            return _unsent(failed, path, _error_text(e))
        return _unsent(Reply("failed", message=f"could not reach GitHub ({type(e).__name__})"), path, _error_text(e))
    reply = _reply(response, now)
    if reply.kind != "ok":
        reply.detail = {
            "request": f"GET {path}",
            "status": response.status_code,
            "github_request_id": response.headers.get("x-github-request-id"),
            "answer": response.text[:300],
            "proxy": via is not None,
        }
        if reply.kind != "not_found":
            log.warning("dev_search.github_error", kind=reply.kind, **reply.detail)
    refused = (reply.kind == "failed" and reply.status_code == 451) or (
        reply.kind == "bad_token" and response.status_code == 403
    )
    reply.address_refused = reply.kind == "failed" and reply.status_code == 451
    _count(now, "limited" if reply.kind == "limited" else "blocked" if refused else None)
    reply.token_expires_at = _expires_at(response)
    reply.budget = _budget(response)
    return reply


def _error_text(e: Exception) -> str:
    """The exception's type and text, minus anything that could hold the proxy's address or password."""
    text = str(e)
    if url := proxy():
        text = text.replace(url, "<proxy>")
    text = re.sub(r"[a-z0-9+.-]+://\S+", "<address>", text, flags=re.IGNORECASE)
    return f"{type(e).__name__}: {text}"[:300] if text else type(e).__name__


def _unsent(reply: Reply, path: str, error: str) -> Reply:
    """A request that got no answer from GitHub: what was asked and why it didn't arrive."""
    reply.detail = {"request": f"GET {path}", "status": None, "error": error, "proxy": proxy() is not None}
    log.warning("dev_search.github_unreachable", **reply.detail)
    return reply


def _budget(response: httpx.Response) -> Budget | None:
    remaining = response.headers.get("x-ratelimit-remaining", "")
    reset = response.headers.get("x-ratelimit-reset", "")
    if not (remaining.isdigit() and reset.isdigit()):
        return None
    resource = response.headers.get("x-ratelimit-resource", "") or "core"
    return Budget(resource, int(remaining), datetime.fromtimestamp(int(reset), UTC))


def _github_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    message = body.get("message") if isinstance(body, dict) else None
    return message.strip()[:200] if isinstance(message, str) else ""


def _repository_blocked(response: httpx.Response) -> bool:
    """One repository blocked for everyone: {"message": "Repository access blocked", "block": {...}}, as HTTP 451 (a
    DMCA takedown) or HTTP 403 (a terms-of-service block, e.g. malware). Skipped like a missing one: retrying, another
    token or a proxy can't help, and it says nothing about the token."""
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and (
        "block" in body or str(body.get("message", "")).lower() == "repository access blocked"
    )


def _reply(response: httpx.Response, now: datetime) -> Reply:
    status = response.status_code
    if status == 200:
        try:
            return Reply("ok", data=response.json())
        except ValueError:
            return Reply("failed", message="GitHub returned something that isn't JSON")
    if status == 401:
        return Reply("bad_token", message="GitHub refused the token (revoked or expired)")
    if status == 429 or (
        status == 403
        and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers
            or "rate limit" in response.text.lower()
        )
    ):
        return Reply(
            "limited",
            reset_at=_reset_at(response, now),
            message="rate limit reached",
            secondary=response.headers.get("x-ratelimit-remaining") != "0",
        )
    if status in (404, 410, 422) or (status in (403, 451) and _repository_blocked(response)):
        return Reply("not_found", message=f"HTTP {status}")
    if status == 451:
        # Not one blocked repository: GitHub refuses this server (its address or location, e.g. trade controls).
        # The same token works elsewhere; a proxy in another place does too.
        said = _github_message(response)
        return Reply(
            "failed",
            message="GitHub refuses requests from this server's address (HTTP 451, unavailable for legal reasons)"
            + (f": {said}" if said else "")
            + ". Use a proxy (Sourcing -> Keys & Proxies).",
            status_code=status,
        )
    if status == 403:
        return Reply("bad_token", message="GitHub refused this request with the token (HTTP 403)")
    return Reply("failed", message=f"GitHub returned HTTP {status}", status_code=status)


def search_path(location: str, keyword: str, page: int) -> str:
    """`type:user location:"<location>" <keyword>`, a keyword with spaces quoted (as the Apps Script did)."""
    term = f'"{keyword}"' if " " in keyword else keyword
    query = f'type:user location:"{location}" {term}'
    return f"/search/users?q={quote(query)}&page={page}&per_page={PER_PAGE}"


def user_path(login: str) -> str:
    return f"/users/{quote(login, safe='')}"


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _commit_contact(item: Any, login: str, repo_path: str) -> CommitContact | None:
    commit = _object(item)
    linked_login = _object(commit.get("author")).get("login")
    if not isinstance(linked_login, str) or linked_login.casefold() != login.casefold():
        return None

    email = _object(_object(commit.get("commit")).get("author")).get("email")
    if not isinstance(email, str):
        return None
    email = email.strip()
    if (
        len(email) > 320
        or not email.isprintable()
        or not _EMAIL.fullmatch(email)
        or email.lower().endswith(("@users.noreply.github.com", "@noreply.github.com"))
        or email.lower() == "noreply@github.com"
    ):
        return None

    sha = commit.get("sha")
    if not isinstance(sha, str) or not _COMMIT_SHA.fullmatch(sha):
        return None
    return CommitContact(email, f"https://github.com/{repo_path}/commit/{sha}")


async def get_commit_contact(token: str, login: str, *, now: datetime | None = None) -> Reply:
    """Check the user's public repos by last push, up to REPOS_CHECKED of them, for a commit attributed to the user
    with a usable email; the first found wins and the rest aren't asked. One request for the repo list and one per
    repo checked: the reply says how many, with the budget after the last."""
    sent: list[Reply] = []
    reply = await _commit_contact_lookup(token, login, sent, now)
    if _github_failed(reply):
        # GitHub's own error (HTTP 5xx): the commit list of a very big repository can time out on GitHub's side every
        # time. Asked once more; if it fails again the email from commits is given up on for this developer rather
        # than holding the whole search on them.
        first = reply
        await asyncio.sleep(RETRY_DELAY_SECONDS)
        reply = await _commit_contact_lookup(token, login, sent, now)
        if _github_failed(reply):
            said = f"{first.message}, then {reply.message}"
            if reply.message == first.message:
                said = f"{reply.message} twice"
            reply = Reply("ok", skipped=said, detail=reply.detail)
    reply.requests = len(sent)
    reply.budget = next((r.budget for r in reversed(sent) if r.budget), None)
    reply.token_expires_at = next((r.token_expires_at for r in reversed(sent) if r.token_expires_at), None)
    return reply


def _github_failed(reply: Reply) -> bool:
    return reply.kind == "failed" and reply.status_code is not None and reply.status_code >= 500


async def _commit_contact_lookup(token: str, login: str, sent: list[Reply], now: datetime | None) -> Reply:
    repos = await get(
        token,
        f"{user_path(login)}/repos?type=owner&sort=pushed&direction=desc&per_page={REPOS_CHECKED}",
        now=now,
    )
    sent.append(repos)
    if repos.kind != "ok":
        return repos
    if not isinstance(repos.data, list):
        return Reply("failed", message="GitHub returned an unexpected repository list")

    github_error: Reply | None = None  # GitHub's own error on a repo: tried the next; given back if none had one
    for item in repos.data[:REPOS_CHECKED]:
        repo_path = _own_public_repo(item, login)
        if repo_path is None:
            continue
        commits = await get(token, f"/repos/{repo_path}/commits?author={quote(login, safe='')}&per_page=1", now=now)
        sent.append(commits)
        # The commits endpoint can return a conflict for an empty Git repository; a repository blocked for everyone
        # (legal reasons, GitHub's terms) or gone reads as not found. Either way, the next one.
        if commits.status_code == 409 or commits.kind == "not_found":
            continue
        if _github_failed(commits):
            github_error = github_error or commits
            continue
        if commits.kind != "ok":
            return commits
        if not isinstance(commits.data, list):
            return Reply("failed", message="GitHub returned an unexpected commit list")
        contact = _commit_contact(commits.data[0], login, repo_path) if commits.data else None
        if contact is not None:
            return Reply("ok", data=contact)
    return github_error or Reply("ok")


def _own_public_repo(item: Any, login: str) -> str | None:
    """The path ("owner/name") of a public repo the user owns, safe to put in a URL; None for anything else."""
    repo = _object(item)
    owner = _object(repo.get("owner")).get("login")
    name = repo.get("name")
    if (
        repo.get("private") is not False
        or repo.get("visibility", "public") != "public"
        or not isinstance(owner, str)
        or owner.casefold() != login.casefold()
        or not isinstance(name, str)
        or name in (".", "..")
        or not re.fullmatch(r"[A-Za-z0-9_.-]+", name)
    ):
        return None
    return f"{quote(owner, safe='')}/{quote(name, safe='')}"
