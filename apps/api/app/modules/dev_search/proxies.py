"""Proxies for GitHub requests (Sourcing -> Keys & Proxies).

Administrators add proxies; each GitHub token is given one of them (the one carrying the fewest tokens) and keeps it,
so GitHub always sees an account at one address, and the accounts are spread over all the proxies instead of all
coming from one. No proxies saved: direct. The tokens stay end-to-end encrypted: HTTPS to GitHub is a tunnel through
the proxy.

A token moves to another proxy by itself when its proxy has problems: it couldn't carry a few requests in a row
(unreachable, plan expired), GitHub refused its address (HTTP 451), or its last check failed; such a proxy rests (is
given to no token) for a while, longer each time. A token also moves, at most every MIN_STAY, when its proxy carried
too much in the last few minutes and another carries far less. A token at GitHub's rate limit never moves: the limits
are per account, so another address can't help, and an account hopping addresses is what GitHub's abuse detection
looks for. It waits for the limit to lift.

A proxy's address holds its password, so it's kept encrypted and only scheme://host:port is shown. exit_for() hands
a token's proxy to the GitHub client before its requests; after() looks at how they went.
"""

import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote, urlsplit

import httpx
import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import secrets
from app.core.errors import Forbidden, NotFound, ValidationFailed, field_error
from app.modules.auth.api import CurrentUser
from app.modules.dev_search import github
from app.modules.dev_search.models import GithubProxy, GithubProxyStat, GithubToken

log = structlog.get_logger()

SCHEMES = ("http", "https", "socks5", "socks5h")
CHECK_TIMEOUT_SECONDS = 20.0
# A check asks GitHub for its rate limits (free: it uses up nothing) and an IP echo service for the address seen.
GITHUB_CHECK = "https://api.github.com/rate_limit"
IP_CHECK = "https://api.ipify.org?format=json"

transport: httpx.AsyncBaseTransport | None = None  # tests replace it with an httpx.MockTransport

# A proxy rests after this many requests in a row it couldn't carry at all; its tokens move to others.
FAILOVER_AFTER = 3
REST_FIRST = timedelta(minutes=5)  # then twice as long each time in a row, up to REST_MAX
REST_MAX = timedelta(hours=6)
# Too much for one proxy: this many requests in github.RECENT_WINDOW (10 minutes; about one a second) while it
# carries several tokens. One of them then moves to a proxy carrying at least two fewer tokens, if there is one, and
# stays there at least MIN_STAY. A token alone on its proxy never moves for this: its own requests would just follow
# it, and an account changing address over and over is what GitHub's abuse detection looks for.
BUSY_REQUESTS = 600
MIN_STAY = timedelta(minutes=30)
STATS_WINDOW = timedelta(hours=24)
KEEP_STATS = timedelta(days=30)
# Health from the last 24 hours, worst first.
OFTEN_LIMITED_SHARE = 0.05
HealthState = Literal["unused", "healthy", "often_limited", "blocked", "failing"]


def can_manage(user: CurrentUser) -> bool:
    """Administrators add and remove proxies (they hold paid credentials). Anyone with GitHub access may check them
    (a check that works ends a proxy's rest), so a search isn't stuck waiting for an admin."""
    from app.modules.dev_search.service import sees_all

    return sees_all(user)


def _require_manager(user: CurrentUser) -> None:
    if not can_manage(user):
        raise Forbidden("Only an administrator can change the proxies")


def _address(url: str) -> str:
    """scheme://host:port of a proxy URL, without its username and password; refuses anything else."""
    parts = urlsplit(url.strip())
    try:
        port = parts.port
    except ValueError:
        port = None
    if (
        parts.scheme.lower() not in SCHEMES
        or not parts.hostname
        or not port
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ValidationFailed(
            "Not a proxy address",
            errors=[
                field_error(
                    "url",
                    "Like http://user:password@host:port (or https://, socks5://); "
                    "a password with / ? # in it must be URL-encoded",
                )
            ],
        )
    return f"{parts.scheme.lower()}://{parts.hostname}:{port}"


async def all_proxies(session: AsyncSession) -> list[GithubProxy]:
    rows = await session.execute(select(GithubProxy).order_by(GithubProxy.created_at, GithubProxy.id))
    return list(rows.scalars())


async def _get(session: AsyncSession, proxy_id: uuid.UUID) -> GithubProxy:
    row = await session.get(GithubProxy, proxy_id)
    if row is None:
        raise NotFound("Proxy not found")
    return row


async def add_proxy(session: AsyncSession, *, user: CurrentUser, label: str, url: str) -> GithubProxy:
    _require_manager(user)
    return await create(session, actor_id=user.id, label=label, url=url)


async def create(session: AsyncSession, *, actor_id: uuid.UUID, label: str, url: str) -> GithubProxy:
    """Saves a proxy (the caller checked who may). The data import uses this too."""
    address = _address(url)
    row = GithubProxy(
        label=(label.strip() or address.split("://", 1)[1])[:80],
        url_encrypted=secrets.encrypt(url.strip()),
        address=address,
        added_by=actor_id,
    )
    session.add(row)
    await session.flush()
    return row


def normalize(value: str) -> str:
    """A proxy as people paste it: a URL (http://user:password@host:port), or the host:port:username:password and
    host:port lines proxy sellers hand out (taken as http://). Checked like any added proxy."""
    value = value.strip()
    if "://" not in value:
        parts = value.split(":")
        if len(parts) == 2:
            value = f"http://{parts[0]}:{parts[1]}"
        elif len(parts) >= 4:
            host, port, user, password = parts[0], parts[1], parts[2], ":".join(parts[3:])
            value = f"http://{quote(user, safe='')}:{quote(password, safe='')}@{host}:{port}"
    _address(value)
    return value


async def saved_urls(session: AsyncSession) -> set[str]:
    """Every saved proxy's full address (with its sign-in), to spot one added twice."""
    out = set()
    for row in await all_proxies(session):
        try:
            out.add(secrets.decrypt(row.url_encrypted).strip())
        except secrets.SecretUnreadable:
            continue
    return out


async def token_counts(session: AsyncSession) -> dict[uuid.UUID, int]:
    """How many tokens each proxy carries."""
    rows = await session.execute(
        select(GithubToken.proxy_id, func.count())
        .where(GithubToken.proxy_id.is_not(None))
        .group_by(GithubToken.proxy_id)
    )
    return {pid: int(n) for pid, n in rows if pid is not None}


async def for_scraping(session: AsyncSession) -> list[tuple[str, str, str]]:
    """(id, name, full address with its sign-in) of every saved proxy, for the job scraper (Bidding -> Job scraper),
    which switches between them all. Ones that can't be read with this server's key are left out."""
    out = []
    for row in await all_proxies(session):
        try:
            out.append((str(row.id), row.label, secrets.decrypt(row.url_encrypted).strip()))
        except secrets.SecretUnreadable:
            continue
    return out


async def delete_proxy(session: AsyncSession, *, user: CurrentUser, proxy_id: uuid.UUID) -> None:
    _require_manager(user)
    await session.delete(await _get(session, proxy_id))
    await session.flush()


async def check(session: AsyncSession, *, user: CurrentUser, proxy_id: uuid.UUID) -> GithubProxy:
    """Through the proxy: can GitHub be reached, and what address does it see. Anyone with GitHub access."""
    row = await _get(session, proxy_id)
    try:
        url = secrets.decrypt(row.url_encrypted)
    except secrets.SecretUnreadable:
        row.last_ok, row.last_error = False, "Its address can't be read on this server: add it again"
        row.last_checked_at = datetime.now(UTC)
        return row
    row.last_checked_at = datetime.now(UTC)
    try:
        async with _client(url) as client:
            gh = await client.get(GITHUB_CHECK, headers={"Accept": "application/vnd.github+json"})
            if gh.status_code != 200:
                raise ValueError(f"GitHub answered {gh.status_code} through it")
            seen = await _seen_ip(client)
    except (httpx.HTTPError, ValueError) as e:
        # The cause, never the proxy's address or password.
        reason = str(e) if isinstance(e, ValueError) else type(e).__name__
        row.last_ok, row.last_error = False, f"Couldn't reach GitHub through it ({reason})"[:300]
        return row
    row.last_ok, row.last_error, row.last_ip = True, None, seen[:64] or None
    if row.resting_until or row.rests_in_a_row:  # it works again: given to tokens again
        row.resting_until, row.rests_in_a_row = None, 0
        github.forget(row.id)
    return row


async def _seen_ip(client: httpx.AsyncClient) -> str:
    """The address the IP echo service saw; "" if it can't tell (GitHub was reached: the proxy still works)."""
    try:
        ip = await client.get(IP_CHECK)
        return str(ip.json().get("ip") or "") if ip.status_code == 200 else ""
    except (httpx.HTTPError, ValueError, AttributeError):
        return ""


def _client(url: str) -> httpx.AsyncClient:
    if transport is not None:
        return httpx.AsyncClient(transport=transport, timeout=CHECK_TIMEOUT_SECONDS)
    return httpx.AsyncClient(proxy=url, timeout=CHECK_TIMEOUT_SECONDS)


@dataclass
class Exit:
    """What exit_for() decided for a token."""

    ok: bool = True  # False: no proxy can be used now (all resting or failing); wait until `wait_until`
    wait_until: datetime | None = None
    moved: str = ""  # the token moved to another proxy: what happened, for the search's activity log
    proxy: GithubProxy | None = None  # None: direct (no proxies saved)


def _resting(p: GithubProxy, now: datetime) -> bool:
    return p.resting_until is not None and p.resting_until > now


def _usable(p: GithubProxy, now: datetime) -> bool:
    return not _resting(p, now) and p.last_ok is not False


def _trouble(p: GithubProxy, now: datetime) -> str:
    """Why a token can't stay on it ("" if it can)."""
    if _resting(p, now):
        return f"{p.label} is resting after problems" + (f" ({p.last_error})" if p.last_error else "")
    if p.last_ok is False:
        return f"{p.label}'s last check failed" + (f" ({p.last_error})" if p.last_error else "")
    return ""


async def exit_for(session: AsyncSession, token: GithubToken, now: datetime | None = None) -> Exit:
    """Gives the token its proxy (a new one if it has none, or its own has problems or carries too much), and hands
    it to the GitHub client for the token's requests. Never direct while proxies are saved: that would show the
    server's address. Flushes what it changed; the caller commits."""
    now = now or datetime.now(UTC)
    rows = await all_proxies(session)
    if not rows:
        github.use_proxy(None)
        if token.proxy_id:
            token.proxy_id, token.proxy_since = None, None
        return Exit()
    tokens = await token_counts(session)
    by_id = {p.id: p for p in rows}
    current = by_id.get(token.proxy_id) if token.proxy_id else None
    for _ in range(len(rows)):
        if current is None:
            # none yet; or a removed one (the database clears proxy_id, not proxy_since)
            reason = "first" if token.proxy_since is None else "its proxy was removed"
            picked = _pick(rows, tokens, now, leave=None)
        elif reason := _trouble(current, now):
            picked = _pick(rows, tokens, now, leave=current)
            if picked is not None and picked.last_ok is False and not _resting(current, now):
                picked = None  # from one whose check failed to another such: no better

        elif reason := _busy(current, token, tokens, now):
            picked = _pick(rows, tokens, now, leave=current, fewer_than=tokens.get(current.id, 0) - 1)
        else:
            picked = current
        if picked is None:
            # Nothing better: stay if it isn't resting (a failed check may be out of date; failing requests will rest
            # it), else wait for the first rest to end. Never direct.
            if current is not None and not _resting(current, now):
                picked = current
            else:
                resting = [p.resting_until for p in rows if p.resting_until and p.resting_until > now]
                # Any request now fails rather than goes direct (the callers wait instead of sending one).
                github.use_proxy(None, problem="No proxy can be used right now: all are resting after problems")
                return Exit(ok=False, wait_until=min(resting) if resting else None)
        moved = ""
        if picked is not current:
            if current is not None or reason != "first":
                moved = f"moved from {current.label if current else 'a removed proxy'} to {picked.label}: {reason}"
                token.proxy_note = moved[:300]
                log.info("dev_search.token_moved", token_id=str(token.id), to_proxy=str(picked.id), why=reason)
            if current is not None:
                tokens[current.id] = tokens.get(current.id, 1) - 1
            tokens[picked.id] = tokens.get(picked.id, 0) + 1
            token.proxy_id, token.proxy_since, current = picked.id, now, picked
            await session.flush()
        try:
            github.use_proxy(secrets.decrypt(current.url_encrypted), proxy_id=current.id)
            return Exit(moved=moved, proxy=current)
        except secrets.SecretUnreadable:
            # Not direct instead: another proxy, or wait. Rests like a failing one (a check tells it can't be read).
            current.resting_until = now + REST_MAX
            current.last_ok, current.last_error = False, "Its address can't be read on this server: add it again"
            await session.flush()
    github.use_proxy(None, problem="No proxy can be used: their addresses can't be read on this server")
    return Exit(ok=False)


def _busy(current: GithubProxy, token: GithubToken, tokens: dict[uuid.UUID, int], now: datetime) -> str:
    """Why the token should leave a proxy carrying too much for several tokens ("" to stay)."""
    if token.proxy_since and token.proxy_since > now - MIN_STAY:
        return ""
    sharing = tokens.get(current.id, 0)
    if sharing < 2:
        return ""
    load = github.recent_requests(current.id, now)
    if load < BUSY_REQUESTS:
        return ""
    minutes = int(github.RECENT_WINDOW.total_seconds() // 60)
    return f"{current.label} carried {load:,} requests in {minutes} minutes for {sharing} tokens"


def _pick(
    rows: list[GithubProxy],
    tokens: dict[uuid.UUID, int],
    now: datetime,
    *,
    leave: GithubProxy | None,
    fewer_than: int | None = None,
) -> GithubProxy | None:
    """The proxy carrying the fewest tokens, then the fewest recent requests; a random one of equals. Never a resting
    one; one whose last check failed only if no other will do (the check may be out of date: requests through it
    tell, and failing ones rest it). `fewer_than`: only one carrying fewer tokens than that (leaving a busy one)."""
    awake = [p for p in rows if p is not leave and not _resting(p, now)]
    if fewer_than is not None:
        awake = [p for p in awake if p.last_ok is not False and tokens.get(p.id, 0) < fewer_than]
    choices = [p for p in awake if p.last_ok is not False] or awake
    if not choices:
        return None
    random.shuffle(choices)
    return min(choices, key=lambda p: (tokens.get(p.id, 0), github.recent_requests(p.id, now)))


async def after(session: AsyncSession, reply: github.Reply, now: datetime | None = None) -> str:
    """Looks at how a request through the token's proxy went: a proxy that couldn't carry several in a row, or whose
    address GitHub refused, rests (its tokens move at their next request). Returns what happened ("" if nothing),
    for the search's activity log. Flushes; the caller commits."""
    now = now or datetime.now(UTC)
    proxy_id = github.current_proxy_id()
    if proxy_id is None:
        return ""
    row = await session.get(GithubProxy, proxy_id)
    if row is None:
        return ""
    why = ""
    if reply.address_refused:
        why = "GitHub refused its address (HTTP 451)"
    elif reply.proxy_failed and github.failures_in_a_row(proxy_id) >= FAILOVER_AFTER:
        why = f"{github.failures_in_a_row(proxy_id)} requests in a row failed: {reply.message}"
    elif not reply.proxy_failed and (row.rests_in_a_row or row.last_ok is False) and not _resting(row, now):
        # Carrying requests again since its last rest, or since a check that failed.
        row.rests_in_a_row, row.last_ok, row.last_error = 0, True, None
        await session.flush()
        return ""
    if not why:
        return ""
    rest = min(REST_FIRST * 2**row.rests_in_a_row, REST_MAX)
    row.resting_until, row.rests_in_a_row = now + rest, row.rests_in_a_row + 1
    row.last_error = f"Resting until {row.resting_until:%H:%M} UTC: {why}"[:300]
    github.forget(proxy_id)
    await session.flush()
    log.warning("dev_search.proxy_resting", proxy_id=str(proxy_id), until=row.resting_until.isoformat(), why=why)
    return f"Proxy {row.label} rests until {row.resting_until:%H:%M} UTC ({why}); its tokens move to other proxies"


async def save_stats(session: AsyncSession) -> None:
    """Saves how GitHub answered through the proxies (counted in memory) and commits."""
    if await _save_stats(session):
        await session.commit()


async def _save_stats(session: AsyncSession) -> bool:
    counts = github.take_stats()
    if not counts:
        return False
    known = set((await session.execute(select(GithubProxy.id))).scalars())
    for (proxy_id, hour), n in counts.items():
        if proxy_id not in known:
            continue  # removed meanwhile
        stmt = insert(GithubProxyStat).values(proxy_id=proxy_id, hour=hour, **n)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["proxy_id", "hour"],
                set_={k: getattr(GithubProxyStat, k) + stmt.excluded[k] for k in github.STAT_KINDS},
            )
        )
    old = datetime.now(UTC) - KEEP_STATS
    await session.execute(delete(GithubProxyStat).where(GithubProxyStat.hour < old))
    return True


@dataclass
class Health:
    requests: int = 0
    limited: int = 0
    blocked: int = 0
    failed: int = 0

    @property
    def state(self) -> HealthState:
        """unused, healthy, often_limited, blocked or failing: from the last 24 hours."""
        if not self.requests:
            return "unused"
        if self.failed * 2 >= self.requests:
            return "failing"
        if self.blocked:
            return "blocked"
        if self.limited >= max(3, self.requests * OFTEN_LIMITED_SHARE):
            return "often_limited"
        return "healthy"


async def health(session: AsyncSession) -> dict[uuid.UUID, Health]:
    """Each proxy's counts over the last 24 hours, as saved (the worker saves them every few seconds)."""
    since = datetime.now(UTC) - STATS_WINDOW
    rows = await session.execute(
        select(
            GithubProxyStat.proxy_id,
            *(func.sum(getattr(GithubProxyStat, k)) for k in github.STAT_KINDS),
        )
        .where(GithubProxyStat.hour >= since.replace(minute=0, second=0, microsecond=0))
        .group_by(GithubProxyStat.proxy_id)
    )
    out: dict[uuid.UUID, Health] = {}
    for proxy_id, *sums in rows:
        out[proxy_id] = Health(*(int(x or 0) for x in sums))
    return out
