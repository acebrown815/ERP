"""The GitHub REST API, with one person's token; through the active proxy (Sourcing -> Keys & Proxies), if any. Tests
replace `transport` with an httpx.MockTransport."""

import asyncio
import re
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
# The proxy every GitHub request goes through: the active one under Sourcing -> Keys & Proxies (proxies.apply()
# sets it before requests are made). None: direct. Never logged: it holds a password.
_proxy_url: str | None = None
# Set when a proxy is in use but can't be used (its address can't be read): requests fail with this rather than go
# direct, which would show the server's address.
_proxy_problem: str | None = None
_proxy_id: Any = None  # the GithubProxy row's id, for counting

# How GitHub answered through each proxy, by (proxy id, hour): proxies.apply() moves them to the database.
STAT_KINDS = ("requests", "limited", "blocked", "failed")
_stats: dict[tuple[Any, datetime], dict[str, int]] = {}
# Requests in a row the proxy in use couldn't carry at all (unreachable, login refused): proxies.apply() switches to
# a backup after a few. Any answer from GitHub, even an error, resets it.
_failures_in_a_row = 0
_last_failure = ""


def use_proxy(url: str | None, *, problem: str | None = None, proxy_id: Any = None) -> None:
    global _proxy_url, _proxy_problem, _proxy_id, _failures_in_a_row
    if proxy_id != _proxy_id:
        _failures_in_a_row = 0
    _proxy_url, _proxy_problem, _proxy_id = url or None, problem, (proxy_id if url else None)


def proxy() -> str | None:
    return _proxy_url


def take_stats() -> dict[tuple[Any, datetime], dict[str, int]]:
    """The counts since the last call, emptied."""
    global _stats
    out, _stats = _stats, {}
    return out


def failures_in_a_row() -> tuple[int, str]:
    return _failures_in_a_row, _last_failure


def _count(now: datetime, kind: str | None) -> None:
    if _proxy_id is None:
        return
    hour = now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    row = _stats.setdefault((_proxy_id, hour), dict.fromkeys(STAT_KINDS, 0))
    row["requests"] += 1
    if kind:
        row[kind] += 1


def _proxy_failed(now: datetime, message: str) -> Reply:
    global _failures_in_a_row, _last_failure
    _count(now, "failed")
    _failures_in_a_row += 1
    _last_failure = message
    return Reply("failed", message=message)


def _client(via: str | None) -> httpx.AsyncClient:
    if via is not None and transport is None:  # tests' MockTransport answers directly
        return httpx.AsyncClient(base_url=API, timeout=TIMEOUT_SECONDS, proxy=via)
    return httpx.AsyncClient(base_url=API, timeout=TIMEOUT_SECONDS, transport=transport)


async def get(token: str, path: str, *, now: datetime | None = None) -> Reply:
    now = now or datetime.now(UTC)
    via = proxy()
    if _proxy_problem:
        return _unsent(Reply("failed", message=_proxy_problem), path, "proxy unusable")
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
    global _failures_in_a_row
    _failures_in_a_row = 0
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
    _count(now, "limited" if reply.kind == "limited" else "blocked" if refused else None)
    reply.token_expires_at = _expires_at(response)
    reply.budget = _budget(response)
    return reply


def _error_text(e: Exception) -> str:
    """The exception's type and text, minus anything that could hold the proxy's address or password."""
    text = str(e)
    if _proxy_url:
        text = text.replace(_proxy_url, "<proxy>")
    text = re.sub(r"[a-z0-9+.-]+://\S+", "<address>", text, flags=re.IGNORECASE)
    return f"{type(e).__name__}: {text}"[:300] if text else type(e).__name__


def _unsent(reply: Reply, path: str, error: str) -> Reply:
    """A request that got no answer from GitHub: what was asked and why it didn't arrive."""
    reply.detail = {"request": f"GET {path}", "status": None, "error": error, "proxy": _proxy_url is not None}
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
    """One repository blocked for everyone (e.g. a DMCA takedown): {"message": "Repository access blocked",
    "block": {...}}. Skipped like a missing one: retrying, or a proxy, can't help."""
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
    if status in (404, 410, 422) or (status == 451 and _repository_blocked(response)):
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
    """Check the first public repo by last push and its first commit attributed to the user. One or two requests:
    the reply says how many, with the budget after the last."""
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
        f"{user_path(login)}/repos?type=owner&sort=pushed&direction=desc&per_page=1",
        now=now,
    )
    sent.append(repos)
    if repos.kind != "ok":
        return repos
    if not isinstance(repos.data, list):
        return Reply("failed", message="GitHub returned an unexpected repository list")
    if not repos.data:
        return Reply("ok")

    repo = _object(repos.data[0])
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
        return Reply("ok")

    repo_path = f"{quote(owner, safe='')}/{quote(name, safe='')}"
    commits = await get(token, f"/repos/{repo_path}/commits?author={quote(login, safe='')}&per_page=1", now=now)
    sent.append(commits)
    if commits.status_code == 409:  # The commits endpoint can return a conflict for an empty Git repository.
        return Reply("ok")
    if commits.kind != "ok":
        return commits
    if not isinstance(commits.data, list):
        return Reply("failed", message="GitHub returned an unexpected commit list")
    contact = _commit_contact(commits.data[0], login, repo_path) if commits.data else None
    return Reply("ok", data=contact)
