"""Proxies for GitHub requests (Sourcing -> Keys & Proxies).

Administrators add proxies and choose which one is in use: at most one at a time, or none (direct). Every GitHub
request of every search then goes through it, so GitHub sees the proxy's address instead of the server's. The tokens
stay end-to-end encrypted: HTTPS to GitHub is a tunnel through the proxy. The app never switches proxies by itself.

A proxy's address holds its password, so it's kept encrypted and only scheme://host:port is shown. apply() hands the
active one to the GitHub client; the worker calls it before each round of searching, the API before a token check.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote, urlsplit

import httpx
import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import secrets
from app.core.errors import Forbidden, NotFound, ValidationFailed, field_error
from app.modules.auth.api import CurrentUser
from app.modules.dev_search import github
from app.modules.dev_search.models import GithubProxy, GithubProxyStat

log = structlog.get_logger()

SCHEMES = ("http", "https", "socks5", "socks5h")
CHECK_TIMEOUT_SECONDS = 20.0
# A check asks GitHub for its rate limits (free: it uses up nothing) and an IP echo service for the address seen.
GITHUB_CHECK = "https://api.github.com/rate_limit"
IP_CHECK = "https://api.ipify.org?format=json"

transport: httpx.AsyncBaseTransport | None = None  # tests replace it with an httpx.MockTransport

# The proxy in use stops being used after this many requests in a row it couldn't carry at all (unreachable,
# expired): the next proxy whose last check worked takes over. Never for GitHub's limits or refusals: switching
# addresses to get around those is what GitHub's abuse detection looks for. Those are shown, and a person decides.
FAILOVER_AFTER = 5
STATS_WINDOW = timedelta(hours=24)
KEEP_STATS = timedelta(days=30)
# Health from the last 24 hours, worst first.
OFTEN_LIMITED_SHARE = 0.05
HealthState = Literal["unused", "healthy", "often_limited", "blocked", "failing"]


def can_manage(user: CurrentUser) -> bool:
    """Administrators add and remove proxies (they hold paid credentials). Anyone with GitHub access
    may check them and switch the one in use (see `use`), so a search isn't stuck waiting for an admin."""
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


async def delete_proxy(session: AsyncSession, *, user: CurrentUser, proxy_id: uuid.UUID) -> None:
    _require_manager(user)
    await session.delete(await _get(session, proxy_id))
    await session.flush()


async def use(session: AsyncSession, *, user: CurrentUser, proxy_id: uuid.UUID | None) -> GithubProxy | None:
    """Makes this proxy the one in use (None: go direct). The one in use before stops being used.
    Anyone with GitHub access may switch (the route requires it); who did is logged."""
    row = await _get(session, proxy_id) if proxy_id else None
    await session.execute(update(GithubProxy).where(GithubProxy.active.is_(True)).values(active=False))
    await session.flush()
    if row is not None:
        row.active = True
        await session.flush()
    log.info("dev_search.proxy_switched", proxy_id=str(proxy_id) if proxy_id else None, by=str(user.id))
    return row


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


async def apply(session: AsyncSession) -> GithubProxy | None:
    """Saves how GitHub answered through the proxies, switches away from the proxy in use if it stopped carrying
    requests (to a backup that works, if there is one), and hands the active proxy to the GitHub client (or none:
    direct). Returns it. Commits what it changed."""
    wrote = await _save_stats(session)
    row = (await session.execute(select(GithubProxy).where(GithubProxy.active.is_(True)))).scalar_one_or_none()
    if row is not None:
        row, switched = await _failover(session, row)
        wrote = wrote or switched
    if wrote:
        await session.commit()
    if row is None:
        github.use_proxy(None)
        return None
    try:
        github.use_proxy(secrets.decrypt(row.url_encrypted), proxy_id=row.id)
    except secrets.SecretUnreadable:
        # Not direct instead: that would show the server's address. Searches wait until it's fixed.
        github.use_proxy(None, problem=f"The proxy in use ({row.label}) can't be read on this server: add it again")
    return row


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


async def _failover(session: AsyncSession, row: GithubProxy) -> tuple[GithubProxy | None, bool]:
    """The proxy in use couldn't carry the last few requests at all: use the next one whose last check worked.
    Without one, keep it (searches wait; going direct would show the server's address)."""
    failures, reason = github.failures_in_a_row()
    if failures < FAILOVER_AFTER:
        return row, False
    others = [p for p in await all_proxies(session) if p.id != row.id and p.last_ok]
    if not others:
        return row, False
    # The next one after it in the list, wrapping around.
    later = [p for p in others if (p.created_at, str(p.id)) > (row.created_at, str(row.id))]
    backup = (later or others)[0]
    now = datetime.now(UTC)
    row.active, row.last_ok, row.last_checked_at = False, False, now
    row.last_error = f"Stopped using it automatically after {failures} requests in a row failed: {reason}"[:300]
    await session.flush()
    backup.active = True
    await session.flush()
    log.warning("dev_search.proxy_failover", from_proxy=str(row.id), to_proxy=str(backup.id), failures=failures)
    return backup, True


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
