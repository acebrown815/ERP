"""Runs the scrapes: the `scraper` process (python -m app.job_scraper), apart from the API and the worker, because a
full crawl takes hours and uses many connections at once.

One run at a time. A run:
  1. removes saved jobs (and sheet rows) older than the keep period, and reads what each tab already has
  2. on a tab's first run here, copies the jobs already in the job-list sheet into the database (their first_seen
     kept), so Bidding -> Jobs keeps every job it listed from the sheet
  3. crawls the chosen sites through the saved proxies (engine.net switches between them when a site blocks one),
     saving each tab's new jobs to the database and to the sheet as they come
  4. says how far it got every few seconds (progress, proxies, activity log), and stops when asked
The sheet is the second copy: if it fails, the run carries on with the database and says so in its log.
"""

import asyncio
import os
import sys
import threading
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.bidding import api as bidding
from app.modules.dev_search import api as dev_search
from app.modules.job_scrape import service
from app.modules.job_scrape.engine import net
from app.modules.job_scrape.engine.crawl import Progress, Stopped, crawl
from app.modules.job_scrape.engine.fetchers import FEEDS
from app.modules.job_scrape.engine.filters import Job, job_identity, title_wanted
from app.modules.job_scrape.engine.sheet import SheetWriter, WebAppClient
from app.modules.job_scrape.engine.stream import Streamer, Tab
from app.modules.job_scrape.models import JobScrapeRun

log = structlog.get_logger()

SessionFactory = async_sessionmaker[AsyncSession]
REPORT_SECONDS = 5.0  # progress, proxies and the log are saved this often while a run goes
WRITE_TIMEOUT_SECONDS = 600.0


def _open_files() -> int | None:
    """Files and sockets this process has open (Linux); None where that can't be counted."""
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return None


def _open_files_limit() -> int | None:
    if sys.platform == "win32":
        return None
    import resource

    soft, _ = resource.getrlimit(resource.RLIMIT_NOFILE)
    return None if soft == resource.RLIM_INFINITY else soft


def _memory() -> tuple[int, int] | None:
    """This process's memory in bytes (Linux): (now, the most since it started). None where that can't be read."""
    try:
        with open("/proc/self/status", encoding="ascii") as f:
            fields = dict(line.split(":", 1) for line in f if ":" in line)
        now, peak = (int(fields[k].split()[0]) * 1024 for k in ("VmRSS", "VmHWM"))  # reported in kB
    except (OSError, KeyError, ValueError):
        return None
    return now, peak


def _gb(n: int) -> str:
    return f"{n / 1024**3:.1f} GB"


class OpenFiles:
    """The most files and sockets open at once during a run, for its activity log: a peak that keeps growing from
    run to run would mean connections aren't being closed; one that drops back after the run means they are."""

    def __init__(self) -> None:
        self.peak = 0

    def sample(self) -> int | None:
        n = _open_files()
        if n is not None:
            self.peak = max(self.peak, n)
        return n

    def report(self, events: "Events", after: int | None) -> None:
        if not self.peak:
            return
        limit = _open_files_limit()
        text = f"Open files and connections: at most {self.peak:,} during the crawl"
        if after is not None:
            text += f", {after:,} once it ended"
        if limit:
            text += f" (limit {limit:,})"
        level: service.LogLevel = "warn" if limit and self.peak >= limit * 0.8 else "info"
        events.add(level, text, {"peak": self.peak, "after": after, "limit": limit})
        # Memory too, read once the run's connections are closed: "now" should fall back between runs.
        memory = _memory()
        if memory is not None:
            now, peak = memory
            events.add(
                "info",
                f"Scraper memory: {_gb(now)} now, {_gb(peak)} at most since the scraper started",
                {"memory_bytes": now, "memory_peak_bytes": peak},
            )


class Events:
    """Log lines from the crawl's threads, saved to the run by the reporting loop."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[tuple[service.LogLevel, str, dict[str, Any] | None]] = []

    def add(self, level: service.LogLevel, text: str, detail: dict[str, Any] | None = None) -> None:
        with self._lock:
            self._items.append((level, text, detail))

    def take(self) -> list[tuple[service.LogLevel, str, dict[str, Any] | None]]:
        with self._lock:
            out, self._items = self._items, []
        return out


class DatabaseWriter:
    """stream.Writer for the database: new jobs per tab (by key, or company + title), first_seen = today."""

    name = "saved"

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        session_factory: SessionFactory,
        run_id: uuid.UUID,
        today: date,
        known: dict[str, tuple[set[str], set[str]]],
    ) -> None:
        self.loop, self.session_factory, self.run_id, self.today = loop, session_factory, run_id, today
        self.known = known

    def add(self, tab: str, jobs: list[Job]) -> int:
        keys, idents = self.known.setdefault(tab, (set(), set()))
        fresh = []
        for job in jobs:
            ident = job_identity(job.get("company"), job.get("title"))
            if job["key"] in keys or ident in idents:
                continue
            keys.add(job["key"])
            idents.add(ident)
            fresh.append(job)
        if not fresh:
            return 0
        future = asyncio.run_coroutine_threadsafe(self._save(tab, fresh), self.loop)
        return future.result(timeout=WRITE_TIMEOUT_SECONDS)

    async def _save(self, tab: str, jobs: list[Job]) -> int:
        async with self.session_factory() as session:
            added = await service.save_jobs(session, tab, jobs, first_seen=self.today, run_id=self.run_id)
            await session.commit()
        return added


class SheetCopy:
    """stream.Writer for the sheet that never stops the run: a failure is logged and the sheet left for this run."""

    name = "sheet"

    def __init__(self, writer: SheetWriter, events: Events) -> None:
        self.writer, self.events = writer, events
        self.broken: str | None = None

    def add(self, tab: str, jobs: list[Job]) -> int:
        if self.broken or tab not in self.writer.tabs:
            return 0
        try:
            return self.writer.add(tab, jobs)
        except Exception as e:
            self.broken = str(e)
            self.events.add(
                "error",
                "Writing to the job-list sheet failed: the rest of this scrape is saved in the database only",
                {"error": str(e)[:500]},
            )
            return 0


async def _save_state(
    session_factory: SessionFactory,
    run_id: uuid.UUID,
    progress: Progress,
    tabs: list[Tab],
    pool: net.Pool,
    events: Events,
    extra_tabs: dict[str, dict[str, Any]],
    stop: threading.Event,
) -> None:
    async with session_factory() as session:
        run = await session.get(JobScrapeRun, run_id)
        if run is None:
            stop.set()
            return
        run.progress = progress.snapshot()
        run.tabs = {
            t.name: {**extra_tabs.get(t.name, {}), "matched": t.matched, **{k: v for k, v in t.added.items()}}
            for t in tabs
        }
        run.proxies = pool.stats()
        run.heartbeat_at = datetime.now(UTC)
        for level, text, detail in events.take():
            service.add_log(run, level, text, detail)
        if run.stop_requested:
            stop.set()
        await session.commit()


def _sites(platforms: list[str]) -> str:
    return ", ".join(service.PLATFORM_NAMES.get(p, p) for p in platforms)


async def _exits(session: AsyncSession, use_direct: bool) -> list[net.Exit]:
    exits = [
        net.Exit(label=label, url=url, id=pid) for pid, label, url in await dev_search.proxies_for_scraping(session)
    ]
    if use_direct or not exits:
        exits.append(net.Exit(label="Direct (the server's own address)", url=None))
    return exits


async def execute(
    session_factory: SessionFactory, run_id: uuid.UUID, *, shutdown: threading.Event | None = None
) -> None:
    """Runs one queued scrape to its end (done, stopped or failed)."""
    loop = asyncio.get_running_loop()
    events = Events()
    stop = threading.Event()
    sheet: SheetWriter | None = None
    sheet_copy: SheetCopy | None = None
    extra_tabs: dict[str, dict[str, Any]] = {}
    options = service.sheet_options()
    keep_days = int(options.get("prune_after_days", 30))

    async with session_factory() as session:
        run = await session.get(JobScrapeRun, run_id)
        if run is None or run.status != "queued":
            return
        settings = await service.load_settings(session)
        run.status, run.started_at, run.heartbeat_at = "running", datetime.now(UTC), datetime.now(UTC)
        today = await service.company_today(session)
        exits = await _exits(session, settings.use_direct)
        by_id = {e.id: e for e in exits if e.id}
        now = datetime.now(UTC)
        for pid, site, worked, frozen in await service.proxy_sites(session):
            if pid in by_id:
                by_id[pid].load(site, worked, frozen, now)
        proxies = [e for e in exits if e.url]
        if proxies:
            service.add_log(
                run,
                "info",
                f"Going through {len(proxies)} prox{'y' if len(proxies) == 1 else 'ies'}"
                + (" and the server's own address" if len(exits) > len(proxies) else "")
                + ", switching when a site blocks one",
            )
        else:
            service.add_log(
                run, "warn", "No proxies saved (GitHub -> Proxies): the server's own address is used for every site"
            )
        removed = await service.prune(session, today=today, days=keep_days)
        if removed:
            service.add_log(run, "info", f"Removed {removed:,} saved jobs first seen over {keep_days} days ago")
        counts = await service.tab_counts(session)
        known = {name: await service.known(session, name) for name in service.tab_names()}
        dead = await service.dead_companies(session, datetime.now(UTC))
        sheet_cfg = await bidding.job_sheet(session) if run.write_sheet else None
        if run.write_sheet and sheet_cfg is None:
            service.add_log(
                run,
                "warn",
                "The job-list sheet isn't set (Bidding -> Bidding Sheets): jobs are saved in the database only",
            )
        platforms, max_companies = list(run.platforms), run.max_companies
        skip = {p: set(v) for p, v in (run.resume or {}).items()}
        feeds = await service.feed_state(session, datetime.now(UTC))
        for p in platforms:
            until = service.feed_wait(feeds.get(p, {}), datetime.now(UTC)) if p in FEEDS else None
            if until is not None and p not in skip.get(p, set()):
                # Workable blocks an address for a day if its feed is downloaded twice within an hour.
                skip.setdefault(p, set()).add(p)
                hours = (until - datetime.now(UTC)).total_seconds() / 3600
                wait = f"{hours:.0f} hours" if hours >= 1.5 else f"{hours * 60:.0f} minutes"
                service.add_log(
                    run,
                    "info",
                    f"{service.PLATFORM_NAMES[p]} skipped this time: its feed was downloaded (or asked for) too "
                    f"recently. It may be downloaded again in {wait}",
                )
        await session.commit()

    pool = net.Pool(
        exits, on_rest=lambda label, site, why: events.add("warn", f"{site} {why} through {label}: resting it")
    )
    pool.start()
    net.use(pool)
    for site in sorted(pool.sites()):
        n_frozen, n_good = pool.known(site)
        if n_frozen or n_good:
            events.add(
                "info",
                f"{site}: {n_good:,} proxies known to work there (used first), {n_frozen:,} frozen there "
                f"(refused within the last {net.FREEZE.days} days; each unfreezes by itself)",
            )
    progress = Progress()
    tabs = [Tab(name, filters) for name, filters in service.tab_filters()]
    open_files = OpenFiles()
    open_files.sample()

    # Ended by a signal, not cancelled: a cancel in the middle of a save lost the log lines it had taken.
    reporting_done = asyncio.Event()

    async def report_forever() -> None:
        while True:
            try:
                await asyncio.wait_for(reporting_done.wait(), REPORT_SECONDS)
                return
            except TimeoutError:
                pass
            open_files.sample()
            try:
                await _save_state(session_factory, run_id, progress, tabs, pool, events, extra_tabs, stop)
            except Exception:
                log.exception("job_scrape.report_failed")
            if shutdown is not None and shutdown.is_set():
                stop.set()

    reporter = asyncio.create_task(report_forever())
    status, error = "done", None
    try:
        if sheet_cfg is not None:
            sheet, sheet_copy = await _open_sheet(
                session_factory, run_id, sheet_cfg, today, counts, known, events, extra_tabs, options
            )
        writers: list[Any] = [DatabaseWriter(loop, session_factory, run_id, today, known)]
        if sheet_copy is not None:
            writers.append(sheet_copy)
        streamer = Streamer(
            tabs,
            writers,
            batch_size=int(options.get("batch_size", 100)),
            flush_seconds=float(options.get("flush_seconds", 60)),
        )
        events.add("info", f"Crawling {_sites(platforms)}")
        started = time.monotonic()
        try:
            total = await asyncio.to_thread(
                crawl,
                platforms,
                streamer.put,
                progress=progress,
                stop=stop,
                dead=dead,
                max_companies=max_companies,
                skip=skip,
                wanted_title=title_wanted([t.filters for t in tabs]),
                feed_state=feeds,
                on_note=lambda p, ok, text: events.add(
                    "info" if ok else "warn", f"{service.PLATFORM_NAMES[p]}: {text}"
                ),
            )
        finally:
            await asyncio.to_thread(streamer.close)
        minutes = (time.monotonic() - started) / 60
        events.add("info", f"Crawled {total:,} jobs in {minutes:.0f} minutes")
    except Stopped:
        # Stopped by the server shutting down (a deploy restarts it) rather than by a person: started again.
        status = "interrupted" if shutdown is not None and shutdown.is_set() else "stopped"
    except Exception as e:
        status, error = "failed", f"{type(e).__name__}: {e}"[:1000]
        log.exception("job_scrape.run_failed", run_id=str(run_id))
    finally:
        reporting_done.set()
        await reporter
        if sheet is not None:
            try:
                await asyncio.to_thread(sheet.finish)
            except Exception as e:
                events.add("error", "Trimming the job-list sheet failed", {"error": str(e)[:500]})
        open_files.sample()
        pool.close()
        open_files.report(events, _open_files())
    await _finish(session_factory, run_id, status, error, progress, tabs, pool, events, extra_tabs)


async def _open_sheet(
    session_factory: SessionFactory,
    run_id: uuid.UUID,
    sheet_cfg: tuple[str, str],
    today: date,
    counts: dict[str, int],
    known: dict[str, tuple[set[str], set[str]]],
    events: Events,
    extra_tabs: dict[str, dict[str, Any]],
    options: dict[str, Any],
) -> tuple[SheetWriter | None, SheetCopy | None]:
    """Opens every tab of the job-list sheet. A tab with nothing in the database yet is read in full and copied in
    (first_seen kept). If the sheet can't be opened, the run goes on with the database only."""
    url, token = sheet_cfg
    writer = SheetWriter(WebAppClient(url, token))
    keep_days = int(options.get("prune_after_days", 30))
    max_rows = options.get("max_rows")
    try:
        for name in service.tab_names():
            first_time = not counts.get(name)
            tab = await asyncio.to_thread(
                writer.open, name, today=today, prune_after_days=keep_days, max_rows=max_rows, full=first_time
            )
            info = {"sheet_rows_before": tab.existing_rows, "sheet_removed": tab.deleted}
            if first_time and tab.rows:
                copied = await _import_sheet_rows(session_factory, run_id, name, tab.rows, today, keep_days, known)
                info["imported"] = copied
                if copied:
                    events.add("info", f'Copied {copied:,} jobs already in the sheet\'s "{name}" tab into the database')
            extra_tabs[name] = info
    except Exception as e:
        events.add(
            "error",
            "The job-list sheet couldn't be opened: this scrape is saved in the database only",
            {"error": str(e)[:500]},
        )
        writer.client.close()
        return None, None
    return writer, SheetCopy(writer, events)


async def _import_sheet_rows(
    session_factory: SessionFactory,
    run_id: uuid.UUID,
    tab: str,
    rows: list[dict[str, Any]],
    today: date,
    keep_days: int,
    known: dict[str, tuple[set[str], set[str]]],
) -> int:
    keys, idents = known.setdefault(tab, (set(), set()))
    by_day: dict[date, list[Job]] = {}
    for r in rows:
        key = _text(r.get("key")) or _text(r.get("url"))
        if not key:
            continue
        first_seen = _date(r.get("first_seen")) or today
        if keep_days and (today - first_seen).days > keep_days:
            continue  # pruned from the sheet this run anyway
        job: Job = {
            c: _text(r.get(c)) for c in ("title", "company", "location", "country", "skill_level", "ats", "url")
        }
        job.update(
            key=key,
            remote=_bool(r.get("remote")),
            is_recruiter=_bool(r.get("is_recruiter")),
            salary=_text(r.get("salary")),
            posted_at=_text(r.get("posted_at"))[:10],
        )
        ident = job_identity(job["company"], job["title"])
        if key in keys or ident in idents:
            continue
        keys.add(key)
        idents.add(ident)
        by_day.setdefault(first_seen, []).append(job)
    added = 0
    async with session_factory() as session:
        for day, jobs in by_day.items():
            added += await service.save_jobs(session, tab, jobs, first_seen=day, run_id=run_id)
        await session.commit()
    return added


def _text(value: Any) -> str:
    s = "" if value is None else str(value).strip()
    return s[1:] if s.startswith("'") else s


def _bool(value: Any) -> bool:
    return value if isinstance(value, bool) else str(value or "").strip().lower() in ("true", "yes", "1")


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(_text(value)[:10])
    except ValueError:
        return None


async def _finish(
    session_factory: SessionFactory,
    run_id: uuid.UUID,
    status: str,
    error: str | None,
    progress: Progress,
    tabs: list[Tab],
    pool: net.Pool,
    events: Events,
    extra_tabs: dict[str, dict[str, Any]],
) -> None:
    stop = threading.Event()
    await _save_state(session_factory, run_id, progress, tabs, pool, events, extra_tabs, stop)
    async with session_factory() as session:
        run = await session.get(JobScrapeRun, run_id)
        if run is None:
            return
        now = datetime.now(UTC)
        with progress.lock:
            checked = {p: set(v) for p, v in progress.checked.items()}
        # Checked again (gone before, past their recheck time) and answering now: back in every scrape.
        alive = {p: slugs - progress.dead.get(p, set()) for p, slugs in checked.items()}
        back = await service.revive(session, alive)
        if back:
            service.add_log(run, "info", f"{back:,} companies whose job board was gone answer again")
        if progress.dead:
            await service.add_dead(session, progress.dead, now)
            gone = sum(len(s) for s in progress.dead.values())
            service.add_log(
                run,
                "info",
                f"{gone:,} companies' job boards are gone (HTTP 404 / 410): skipped for 12 hours, then checked again",
            )
        await service.save_proxy_sites(session, pool.site_changes())
        for site, frozen in sorted(pool.frozen.items()):
            service.add_log(
                run,
                "info",
                f"{site} refused {frozen:,} proxies that hadn't worked there lately: they're frozen for it for "
                f"{net.FREEZE.days} days",
            )
        saved = sum(t.added.get("saved", 0) for t in tabs)
        in_sheet = sum(t.added.get("sheet", 0) for t in tabs)
        summary = f"{saved:,} new jobs saved" + (f", {in_sheet:,} added to the sheet" if run.write_sheet else "")
        if status == "interrupted" and not run.stop_requested:
            run.status, run.finished_at = "failed", now
            run.error = "Interrupted: the server restarted during the scrape"
            service.add_log(run, "error", f"{run.error}. {summary} before it stopped")
            await service.requeue(session, run, checked)
            await session.commit()
            return
        if status == "interrupted":
            status = "stopped"
        run.status, run.finished_at, run.error = status, now, error
        if status == "done":
            service.add_log(run, "info", f"Finished: {summary}")
        elif status == "stopped":
            service.add_log(run, "info", f"Stopped: {summary}")
        else:
            service.add_log(run, "error", f"Failed: {error}. {summary} before it stopped")
        await session.commit()


async def tick(
    session_factory: SessionFactory,
    *,
    shutdown: threading.Event | None = None,
    now: Callable[[], datetime] | None = None,
) -> bool:
    """One look for work: a scheduled run that's due is queued, then the oldest queued run is run. True if it ran
    one."""
    current = (now or (lambda: datetime.now(UTC)))()
    async with session_factory() as session:
        for stale in await service.mark_stale_runs(session, current):
            await service.requeue(session, stale)
        if await service.active_run(session) is None and await service.due_for_schedule(session, current):
            await service.start_run(session, user_id=None, trigger="schedule")
        queued = await service.active_run(session)
        await session.commit()
        run_id = queued.id if queued is not None and queued.status == "queued" else None
    if run_id is None:
        return False
    await execute(session_factory, run_id, shutdown=shutdown)
    return True


async def recover(session_factory: SessionFactory) -> None:
    """At the process's start: a run it was in the middle of is failed and queued again."""
    async with session_factory() as session:
        for old in await service.interrupt_running(session, datetime.now(UTC)):
            await service.requeue(session, old)
        await session.commit()
