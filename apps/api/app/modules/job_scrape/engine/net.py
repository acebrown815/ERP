"""HTTP for the job sites, through the saved proxies (GitHub -> Proxies), switching between them by itself.

Each request goes through the next proxy in turn that isn't resting for that site, so the load is spread over every
address. When a site refuses one (HTTP 403 / 429, or a challenge page) or the proxy itself can't carry the request
(unreachable, timed out, its login refused), that proxy rests for that site only, longer each time it happens again,
and the request is sent again through the next one. A proxy that works again is used again once its rest is over.

What a site thinks of each proxy is also kept from run to run (``Exit.load`` / ``Pool.site_changes``, saved by the
runner): a proxy a site refuses when it hasn't worked there within KNOWN_GOOD is frozen for that site for FREEZE
(Cloudflare in front of Workday refuses most datacenter addresses, every time), and unfrozen by itself after that.
Proxies that worked for a site within KNOWN_GOOD are used first; one request in 1 / EXPLORE tries another first, to
find more that work.

Sites are told apart by their domain (acme.bamboohr.com and other.bamboohr.com are both bamboohr.com): a block is
per platform, not per company. Thread-safe: the crawl calls it from many threads at once.
"""

import itertools
import random
import ssl
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx

TIMEOUT_SECONDS = 30.0
REST_SECONDS = 120.0  # the first rest after a block; doubled each time it happens again, up to MAX_REST_SECONDS
MAX_REST_SECONDS = 1800.0
BLOCK_STATUSES = frozenset({403, 429})
MAX_ATTEMPTS = 4  # one request, through at most this many proxies
FREEZE = timedelta(days=3)  # refused by a site it never worked for: not used for that site for this long
KNOWN_GOOD = timedelta(days=7)  # worked for a site this recently: used first for it
EXPLORE = 0.2  # share of requests that try a proxy not known to work, while some are


def refused(response: httpx.Response) -> bool:
    """The site refused this proxy: a 429, a Cloudflare challenge, or a 403 that isn't the site's own JSON answer. A
    JSON 403 is the site answering, the same through any proxy: Workday's "permission denied" for a career site that
    isn't public any more. Counted as a refusal, each one rested (or froze) up to MAX_ATTEMPTS proxies for every
    Workday company, about 500 a run."""
    if response.status_code not in BLOCK_STATUSES:
        return False
    if response.status_code == 429 or response.headers.get("cf-mitigated"):
        return True
    return "json" not in response.headers.get("content-type", "")


# Tests replace it with an httpx.MockTransport (then no real proxy is contacted).
transport: httpx.BaseTransport | None = None

_ssl: ssl.SSLContext | None = None
_ssl_lock = threading.Lock()


def _ssl_context() -> ssl.SSLContext:
    """One TLS setup (trusted certificates loaded once) for every proxy's client. Left to httpx, each client loads its
    own copy twice (its direct and its proxy route): about 6,000 copies with 3,000 proxies, gigabytes of memory."""
    global _ssl
    with _ssl_lock:
        if _ssl is None:
            _ssl = httpx.create_ssl_context()
        return _ssl


@dataclass
class Exit:
    """One way out: a saved proxy, or the server's own address (url None)."""

    label: str
    url: str | None
    id: str | None = None
    requests: int = 0
    blocked: int = 0  # the site refused it (403 / 429)
    failed: int = 0  # the proxy itself didn't carry the request
    rest_until: dict[str, float] = field(default_factory=dict)  # site -> monotonic time it may be used again
    strikes: dict[str, int] = field(default_factory=dict)  # site -> blocks in a row
    client: httpx.Client | None = None
    # Kept from run to run (saved proxies only): site -> when it last worked / until when it's frozen there.
    worked_at: dict[str, datetime] = field(default_factory=dict)
    frozen_until: dict[str, datetime] = field(default_factory=dict)
    changed: set[str] = field(default_factory=set)  # sites whose worked_at / frozen_until this run changed

    def resting(self, site: str, now: float) -> bool:
        return self.rest_until.get(site, 0.0) > now

    def load(self, site: str, worked_at: datetime | None, frozen_until: datetime | None, now: datetime) -> None:
        """What earlier runs found for this site: frozen (resting all run, or until the freeze ends) and when it
        last worked."""
        if worked_at:
            self.worked_at[site] = worked_at
        if frozen_until and frozen_until > now:
            self.frozen_until[site] = frozen_until
            self.rest_until[site] = time.monotonic() + (frozen_until - now).total_seconds()

    def known_good(self, site: str, now: datetime) -> bool:
        worked = self.worked_at.get(site)
        return worked is not None and worked > now - KNOWN_GOOD and site not in self.frozen_until

    def stats(self) -> dict[str, Any]:
        now = time.monotonic()
        resting = sorted(site for site, until in self.rest_until.items() if until > now)
        return {
            "id": self.id,
            "label": self.label,
            "requests": self.requests,
            "blocked": self.blocked,
            "failed": self.failed,
            "resting_for": resting,
        }


def site_of(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    parts = host.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


# Called with (exit label, site, why) each time an exit is rested: the run's activity log.
OnRest = Callable[[str, str, str], None]


class Pool:
    def __init__(self, exits: list[Exit], on_rest: OnRest | None = None) -> None:
        if not exits:
            exits = [Exit("Direct (the server's own address)", None)]
        self.exits = exits
        self.on_rest = on_rest
        self._lock = threading.Lock()
        self._turns: dict[str, itertools.count[int]] = {}  # per site, so each site's requests take turns
        self._good: dict[str, list[Exit]] = {}  # site -> proxies known to work for it, used first
        self._good_turns: dict[str, itertools.count[int]] = {}
        self.frozen: dict[str, int] = {}  # site -> proxies frozen for it this run

    def start(self) -> None:
        """Once the exits have their saved state (Exit.load): the proxies known to work, by site."""
        now = datetime.now(UTC)
        with self._lock:
            for e in self.exits:
                for site in e.worked_at:
                    if e.known_good(site, now):
                        self._good.setdefault(site, []).append(e)

    def known(self, site: str) -> tuple[int, int]:
        """(proxies frozen for this site, proxies known to work for it), right now."""
        now = datetime.now(UTC)
        with self._lock:
            frozen = sum(1 for e in self.exits if e.frozen_until.get(site, now) > now)
            return frozen, len(self._good.get(site, []))

    def sites(self) -> set[str]:
        """Every site some proxy has a saved state for, or was frozen for this run."""
        with self._lock:
            return {s for e in self.exits for s in (*e.worked_at, *e.frozen_until)}

    @property
    def direct_only(self) -> bool:
        return all(e.url is None for e in self.exits)

    def _client(self, exit: Exit) -> httpx.Client:
        with self._lock:
            if exit.client is None:
                # Idle connections kept per proxy. With thousands of proxies in turn, one is seldom reused before it
                # expires, and each kept one is an open file: 50 each ran out of them (EMFILE).
                limits = httpx.Limits(max_connections=200, max_keepalive_connections=1)
                if exit.url and transport is None:
                    exit.client = httpx.Client(
                        timeout=TIMEOUT_SECONDS,
                        proxy=exit.url,
                        limits=limits,
                        follow_redirects=True,
                        verify=_ssl_context(),
                    )
                else:
                    exit.client = httpx.Client(
                        timeout=TIMEOUT_SECONDS, transport=transport, limits=limits, follow_redirects=True
                    )
            return exit.client

    def pick(self, site: str, avoid: set[int]) -> Exit:
        """The next exit in turn that isn't resting for this site (nor tried already for this request), from the ones
        known to work for it first. Only a request's first try may explore (EXPLORE) another: a retry after a refusal
        goes to one that works, so exploring never costs a request its answer. All resting: the one whose rest ends
        first."""
        now = time.monotonic()
        n = len(self.exits)
        with self._lock:
            good = self._good.get(site, [])
            n_good = len(good)  # only ever appended to: the first n_good stay as they are
            good_turn = self._good_turns.setdefault(site, itertools.count())
            # From a random place, so the many sites with only a few requests don't all start on the first proxies.
            turn = self._turns.setdefault(site, itertools.count(random.randrange(n)))
        if n_good and (avoid or random.random() >= EXPLORE):
            start = next(good_turn)
            for i in range(n_good):
                exit = good[(start + i) % n_good]
                if id(exit) not in avoid and not exit.resting(site, now):
                    return exit
        start = next(turn)
        for i in range(n):
            exit = self.exits[(start + i) % n]
            if id(exit) not in avoid and not exit.resting(site, now):
                return exit
        candidates = [e for e in self.exits if id(e) not in avoid] or self.exits
        return min(candidates, key=lambda e: e.rest_until.get(site, 0.0))

    def freeze(self, exit: Exit, site: str) -> None:
        """Refused by a site it hasn't worked for lately: not used for that site for FREEZE, in this run and the next
        ones."""
        until = datetime.now(UTC) + FREEZE
        with self._lock:
            exit.frozen_until[site] = until
            exit.rest_until[site] = time.monotonic() + FREEZE.total_seconds()
            exit.changed.add(site)
            self.frozen[site] = self.frozen.get(site, 0) + 1

    def rest(self, exit: Exit, site: str, why: str) -> None:
        with self._lock:
            strikes = exit.strikes.get(site, 0)
            exit.strikes[site] = strikes + 1
            exit.rest_until[site] = time.monotonic() + min(REST_SECONDS * 2**strikes, MAX_REST_SECONDS)
        if self.on_rest and len(self.exits) > 1:
            self.on_rest(exit.label, site, why)

    def _ok(self, exit: Exit, site: str) -> None:
        now = datetime.now(UTC)
        with self._lock:
            exit.strikes.pop(site, None)
            if exit.url is None:
                return  # the server's own address: nothing to remember
            was_good = exit.known_good(site, now)
            last = exit.worked_at.get(site)
            exit.worked_at[site] = now
            if exit.frozen_until.pop(site, None) is not None or last is None or now - last > timedelta(hours=1):
                exit.changed.add(site)  # saved; a proxy working all run isn't re-saved on every request
            if not was_good:
                self._good.setdefault(site, []).append(exit)

    def site_changes(self) -> list[tuple[str, str, datetime | None, datetime | None]]:
        """(proxy id, site, worked_at, frozen_until) for every saved proxy whose state for a site changed this run."""
        with self._lock:
            return [
                (e.id, site, e.worked_at.get(site), e.frozen_until.get(site))
                for e in self.exits
                if e.id
                for site in sorted(e.changed)
            ]

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Like httpx.request. A refused or failed attempt is sent again through another exit; the last answer
        (or error) is what the caller gets, so its own handling of 403 / 429 / errors still applies."""
        site = site_of(url)
        tried: set[int] = set()
        attempts = min(MAX_ATTEMPTS, len(self.exits))
        last_error: Exception | None = None
        response: httpx.Response | None = None
        for _ in range(attempts):
            exit = self.pick(site, tried)
            tried.add(id(exit))
            with self._lock:
                exit.requests += 1
            try:
                response = self._client(exit).request(method, url, **kwargs)
            except (httpx.ProxyError, httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError) as e:
                last_error = e
                if exit.url is None:
                    raise  # the site itself is down or slow: another proxy wouldn't help much, and direct is all
                with self._lock:
                    exit.failed += 1
                self.rest(exit, site, f"the proxy didn't carry the request ({type(e).__name__})")
                continue
            if refused(response):
                with self._lock:
                    exit.blocked += 1
                if exit.url is not None and not exit.known_good(site, datetime.now(UTC)):
                    self.freeze(exit, site)  # counted and logged once per site, not per proxy
                else:  # it worked here before: too many requests for now, not refused for good
                    self.rest(exit, site, f"refused it (HTTP {response.status_code})")
                continue
            self._ok(exit, site)
            return response
        if response is not None:
            return response
        assert last_error is not None
        raise last_error

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def stats(self) -> list[dict[str, Any]]:
        return [e.stats() for e in self.exits]

    def close(self) -> None:
        for e in self.exits:
            if e.client is not None:
                e.client.close()
                e.client = None


# The pool the fetchers use (crawl.run sets it for the run).
_pool = Pool([])


def use(pool: Pool) -> None:
    global _pool
    _pool = pool


def pool() -> Pool:
    return _pool
