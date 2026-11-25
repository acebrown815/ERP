"""Proxies for GitHub requests (GitHub -> Proxies).

Administrators add proxies and choose which one is in use: at most one at a time, or none (direct). Every GitHub
request of every search then goes through it, so GitHub sees the proxy's address instead of the server's. The tokens
stay end-to-end encrypted: HTTPS to GitHub is a tunnel through the proxy. The app never switches proxies by itself.

A proxy's address holds its password, so it's kept encrypted and only scheme://host:port is shown. apply() hands the
active one to the GitHub client; the worker calls it before each round of searching, the API before a token check.
"""

import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import secrets
from app.core.errors import Forbidden, NotFound, ValidationFailed, field_error
from app.modules.auth.api import CurrentUser
from app.modules.dev_search import github
from app.modules.dev_search.models import GithubProxy

SCHEMES = ("http", "https", "socks5", "socks5h")
CHECK_TIMEOUT_SECONDS = 20.0
# A check asks GitHub for its rate limits (free: it uses up nothing) and an IP echo service for the address seen.
GITHUB_CHECK = "https://api.github.com/rate_limit"
IP_CHECK = "https://api.ipify.org?format=json"

transport: httpx.AsyncBaseTransport | None = None  # tests replace it with an httpx.MockTransport


def can_manage(user: CurrentUser) -> bool:
    """Administrators: a proxy changes every search, so not one person's choice."""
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
    address = _address(url)
    row = GithubProxy(
        label=label.strip() or address.split("://", 1)[1],
        url_encrypted=secrets.encrypt(url.strip()),
        address=address,
        added_by=user.id,
    )
    session.add(row)
    await session.flush()
    return row


async def delete_proxy(session: AsyncSession, *, user: CurrentUser, proxy_id: uuid.UUID) -> None:
    _require_manager(user)
    await session.delete(await _get(session, proxy_id))
    await session.flush()


async def use(session: AsyncSession, *, user: CurrentUser, proxy_id: uuid.UUID | None) -> GithubProxy | None:
    """Makes this proxy the one in use (None: go direct). The one in use before stops being used."""
    _require_manager(user)
    row = await _get(session, proxy_id) if proxy_id else None
    await session.execute(update(GithubProxy).where(GithubProxy.active.is_(True)).values(active=False))
    await session.flush()
    if row is not None:
        row.active = True
        await session.flush()
    return row


async def check(session: AsyncSession, *, user: CurrentUser, proxy_id: uuid.UUID) -> GithubProxy:
    """Through the proxy: can GitHub be reached, and what address does it see."""
    _require_manager(user)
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
    """Hands the active proxy to the GitHub client (or none: direct). Returns it."""
    row = (await session.execute(select(GithubProxy).where(GithubProxy.active.is_(True)))).scalar_one_or_none()
    if row is None:
        github.use_proxy(None)
        return None
    try:
        github.use_proxy(secrets.decrypt(row.url_encrypted))
    except secrets.SecretUnreadable:
        # Not direct instead: that would show the server's address. Searches wait until it's fixed.
        github.use_proxy(None, problem=f"The proxy in use ({row.label}) can't be read on this server: add it again")
    return row
