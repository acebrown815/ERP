"""Keeps the latest Snapshot in memory for a few minutes. Nothing is written to the database.

- Requests are answered from memory. Only the very first load, or a forced refresh, waits for Google; older data
  is returned straight away while a new read runs in the background. deps.run_refresher keeps it current.
- Concurrent requests share one fetch (single flight).
- If one web app fails, its previous data is kept and the error is reported; the other side still refreshes.
- A forced refresh is ignored when the snapshot is younger than MIN_REFRESH_SECONDS.
"""

import asyncio
import functools
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import structlog

from app.modules.bidding import service
from app.modules.bidding import snapshot as snap
from app.modules.bidding.config import SourceConfig
from app.modules.bidding.sheets import BidsClient, BidTab, JobsClient, JobTab, SheetsError, WebApp

log = structlog.get_logger()

MIN_REFRESH_SECONDS = 15

BidsReader = Callable[[], list[BidTab]]
JobsReader = Callable[[], list[JobTab]]
# Another module reading some tabs of the bids sheet itself: given every tab just read, it returns the keys of the
# tabs it took (platform_bids: tabs assigned to Upwork, micro1, ...). Those aren't job-board bids.
TabConsumer = Callable[[list[BidTab]], Awaitable[set[str]]]
_consumers: list[TabConsumer] = []
# The job list from the database (job_scrape: the ERP's own job scraper). None: nothing saved there yet, so the
# job-list sheet is read instead.
JobsSource = Callable[[], Awaitable[list[JobTab] | None]]
_jobs_sources: list[JobsSource] = []


def register_jobs_source(source: JobsSource) -> None:
    if source not in _jobs_sources:
        _jobs_sources.append(source)


def register_tab_consumer(consumer: TabConsumer) -> None:
    if consumer not in _consumers:
        _consumers.append(consumer)


def registered_tab_consumers() -> list[TabConsumer]:
    """The live list: a cache built from it sees consumers registered later too."""
    return _consumers


class SnapshotCache:
    def __init__(
        self,
        *,
        bids_reader: BidsReader | None,
        jobs_reader: JobsReader | None,
        ttl_seconds: float,
        monotonic: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        tab_consumers: list[TabConsumer] | None = None,  # from_config: the registered ones
        jobs_sources: list[JobsSource] | None = None,  # from_config: the registered ones
    ) -> None:
        self.bids_reader, self.jobs_reader = bids_reader, jobs_reader
        self._jobs_sources = jobs_sources if jobs_sources is not None else []
        self._consumers = tab_consumers if tab_consumers is not None else []
        self.ttl = ttl_seconds
        self._monotonic, self._now = monotonic, now
        self._lock: asyncio.Lock | None = None
        self._refreshing: asyncio.Task[None] | None = None
        self._snapshot: snap.Snapshot | None = None
        self._loaded_at = 0.0
        # Bumped by invalidate(): a read that started before an invalidation doesn't count as fresh when it ends
        # (e.g. a tab assigned to a platform while the sheet was being read).
        self._generation = 0
        self._bid_tabs: list[BidTab] = []
        self._job_tabs: list[JobTab] = []
        self._taken: frozenset[str] = frozenset()
        self._bids_state = snap.SourceState(configured=bids_reader is not None)
        self._jobs_state = snap.SourceState(configured=jobs_reader is not None or bool(self._jobs_sources))

    def _fresh(self, max_age: float) -> bool:
        return self._snapshot is not None and self._monotonic() - self._loaded_at < max_age

    async def get(self, *, force: bool = False) -> snap.Snapshot:
        if not force and self._snapshot is not None:
            if not self._fresh(self.ttl):
                self._refresh_in_background()
            return self._snapshot
        await self._load_unless_fresh(MIN_REFRESH_SECONDS if force else self.ttl)
        assert self._snapshot is not None
        return self._snapshot

    def invalidate(self) -> None:
        """The next read goes to the sheets, e.g. after tabs were assigned to a platform."""
        self._loaded_at = float("-inf")
        self._generation += 1

    def reread_soon(self) -> None:
        """Read the sheets again in the background, without making anyone wait: a large sheet takes minutes."""
        self.invalidate()
        self._refresh_in_background()

    async def refresh(self) -> None:
        """Read the sheets if the data has reached its age limit. Does nothing while it is still fresh."""
        await self._load_unless_fresh(self.ttl)

    async def _load_unless_fresh(self, max_age: float) -> None:
        if self._fresh(max_age):
            return
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            if not self._fresh(max_age):  # another request may have just loaded it
                await self._load()

    def _refresh_in_background(self) -> None:
        if self._refreshing is None or self._refreshing.done():
            self._refreshing = asyncio.create_task(self._refresh_logged())

    async def _refresh_logged(self) -> None:
        try:
            # Invalidated while reading: read again, so the change isn't left waiting for the next age limit.
            for _ in range(3):
                await self.refresh()
                if self._fresh(self.ttl):
                    break
        except Exception:
            log.exception("bidding.refresh_failed")

    async def _read[T](
        self, reader: Callable[[], list[T]] | None, state: snap.SourceState, label: str
    ) -> list[T] | None:
        if reader is None:
            return None
        try:
            result = await asyncio.to_thread(reader)
        except SheetsError as e:
            state.error = str(e)
            log.warning("bidding.read_failed", source=label, error=str(e))
            return None
        except Exception as e:  # never let a sheet problem take the page down
            state.error = f"unexpected error: {e}"
            log.exception("bidding.read_failed", source=label)
            return None
        state.error = None
        state.fetched_at = self._now()
        return result

    async def _read_jobs(self) -> list[JobTab] | None:
        """From the database when the job scraper has saved jobs there; otherwise (or if that fails) the sheet."""
        for source in self._jobs_sources:
            try:
                tabs = await source()
            except Exception:
                log.exception("bidding.jobs_source_failed")
                continue
            if tabs is not None:
                self._jobs_state.configured = True
                self._jobs_state.error, self._jobs_state.fetched_at = None, self._now()
                self._jobs_state.origin = "database"
                return tabs
        self._jobs_state.origin = "sheet"
        self._jobs_state.configured = self.jobs_reader is not None
        return await self._read(self.jobs_reader, self._jobs_state, "jobs")

    async def _hand_over(self, bid_tabs: list[BidTab]) -> None:
        """Let other modules take the tabs that are theirs. If one fails, the tabs it had keep being left out."""
        taken: set[str] = set()
        for consumer in self._consumers:
            try:
                taken |= await consumer(bid_tabs)
            except Exception:
                log.exception("bidding.tab_consumer_failed")
                return
        self._taken = frozenset(taken)

    async def _load(self) -> None:
        generation = self._generation
        bid_tabs, job_tabs = await asyncio.gather(
            self._read(self.bids_reader, self._bids_state, "bids"),
            self._read_jobs(),
        )
        if bid_tabs is not None:
            self._bid_tabs = bid_tabs
            self._bids_state.tabs_read = [t.name for t in bid_tabs]
            await self._hand_over(bid_tabs)
        if job_tabs is not None:
            self._job_tabs = job_tabs
            self._jobs_state.tabs_read = [t.name for t in job_tabs]
        # Joining thousands of rows takes a moment; a worker thread keeps other requests moving meanwhile.
        self._snapshot = await asyncio.to_thread(
            _build_ready,
            self._bid_tabs,
            self._job_tabs,
            now=self._now(),
            bids_source=snap.SourceState(**vars(self._bids_state) | {"tabs_read": list(self._bids_state.tabs_read)}),
            jobs_source=snap.SourceState(**vars(self._jobs_state) | {"tabs_read": list(self._jobs_state.tabs_read)}),
            taken=self._taken,
        )
        self._loaded_at = self._monotonic() if generation == self._generation else float("-inf")
        log.info(
            "bidding.sheets_read",
            bids=len(self._snapshot.bids),
            jobs=len(self._snapshot.jobs),
            bids_error=bool(self._bids_state.error),
            jobs_error=bool(self._jobs_state.error),
        )


def from_config(cfg: SourceConfig) -> SnapshotCache:
    bids_reader: BidsReader | None = None
    jobs_reader: JobsReader | None = None
    if cfg.bids_configured:
        bids_reader = BidsClient(WebApp(cfg.bids_url, timeout=cfg.timeout_seconds), cfg.bids_secret).read_all
    if cfg.jobs_configured:
        jobs = JobsClient(WebApp(cfg.jobs_url, timeout=cfg.timeout_seconds), cfg.jobs_token)
        jobs_reader = functools.partial(jobs.read_tabs, list(cfg.jobs_tabs))
    return SnapshotCache(
        bids_reader=bids_reader,
        jobs_reader=jobs_reader,
        ttl_seconds=cfg.cache_seconds,
        tab_consumers=registered_tab_consumers(),
        jobs_sources=_jobs_sources,
    )


def _build_ready(*args: Any, **kwargs: Any) -> snap.Snapshot:
    """Builds the snapshot and, still in the worker thread, works out what every Jobs and All Bids request reads from
    it (their default orders, the job filters' choices, each row's search text and listings): with 100,000 jobs that
    is about half a second, which would otherwise hold up the first request after each refresh, and everyone else's
    with it."""
    built = snap.build(*args, **kwargs)
    service.ordered_jobs(built)
    service.ordered_bids(built)
    service.facets(built)
    for job in built.jobs:
        _ = job.search_text
    for bid in built.bids:
        _ = bid.search_text
    return built
