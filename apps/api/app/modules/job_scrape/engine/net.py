"""HTTP for the job sites, through the saved proxies (GitHub -> Proxies), switching between them by itself.

Each request goes through the next proxy in turn that isn't resting for that site, so the load is spread over every
address. When a site refuses one (HTTP 403 / 429, or a challenge page) or the proxy itself can't carry the request
(unreachable, timed out, its login refused), that proxy rests for that site only, longer each time it happens again,
and the request is sent again through the next one. A proxy that works again is used again once its rest is over.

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
from typing import Any
from urllib.parse import urlsplit

import httpx

TIMEOUT_SECONDS = 30.0
REST_SECONDS = 120.0  # the first rest after a block; doubled each time it happens again, up to MAX_REST_SECONDS
MAX_REST_SECONDS = 1800.0
BLOCK_STATUSES = frozenset({403, 429})
MAX_ATTEMPTS = 4  # one request, through at most this many proxies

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

    def resting(self, site: str, now: float) -> bool:
        return self.rest_until.get(site, 0.0) > now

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
        """The next exit in turn that isn't resting for this site (nor tried already for this request). All resting:
        the one whose rest ends first."""
        now = time.monotonic()
        n = len(self.exits)
        with self._lock:
            # From a random place, so the many sites with only a few requests don't all start on the first proxies.
            turn = self._turns.setdefault(site, itertools.count(random.randrange(n)))
        start = next(turn)
        for i in range(n):
            exit = self.exits[(start + i) % n]
            if id(exit) not in avoid and not exit.resting(site, now):
                return exit
        candidates = [e for e in self.exits if id(e) not in avoid] or self.exits
        return min(candidates, key=lambda e: e.rest_until.get(site, 0.0))

    def rest(self, exit: Exit, site: str, why: str) -> None:
        with self._lock:
            strikes = exit.strikes.get(site, 0)
            exit.strikes[site] = strikes + 1
            exit.rest_until[site] = time.monotonic() + min(REST_SECONDS * 2**strikes, MAX_REST_SECONDS)
        if self.on_rest and len(self.exits) > 1:
            self.on_rest(exit.label, site, why)

    def _ok(self, exit: Exit, site: str) -> None:
        if exit.strikes.get(site):
            with self._lock:
                exit.strikes.pop(site, None)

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
            if response.status_code in BLOCK_STATUSES:
                with self._lock:
                    exit.blocked += 1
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
