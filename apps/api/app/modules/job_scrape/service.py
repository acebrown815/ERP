"""The job scraper's settings, runs and saved jobs. The scraping itself is runner.py, in its own process."""

import tomllib
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed, field_error
from app.modules.audit import api as audit
from app.modules.job_scrape.engine.crawl import FEED_STATE, PLATFORMS
from app.modules.job_scrape.engine.fetchers import FEED_EVERY, FEEDS
from app.modules.job_scrape.engine.filters import job_identity
from app.modules.job_scrape.models import DeadCompany, JobScrapeRun, JobScrapeSettings, ProxySite, ScrapedJob
from app.modules.settings import api as company_settings

log = structlog.get_logger()

DEFAULT_PLATFORMS = ["greenhouse", "lever", "ashby", "workday", "workable"]
PLATFORM_NAMES = {
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
    "bamboohr": "BambooHR",
    "workday": "Workday",
    "icims": "iCIMS",
    "paylocity": "Paylocity",
    "workable": "Workable",
}
ACTIVE = ("queued", "running")
RUN_LOG_KEEP = 500
# A gone company (404 / 410) is skipped for this long, then checked again: boards come back (a company reopens its
# careers page, or the site answered 404 for a while), and their new jobs should be found the same day.
RECHECK_DEAD_AFTER = timedelta(hours=12)
STALE_AFTER = timedelta(minutes=10)  # running, but the scraper process hasn't said so for this long
MAX_EVERY_HOURS = 168  # a week
LogLevel = Literal["info", "warn", "error"]


@cache
def config() -> dict[str, Any]:
    """Filters, roles and tabs (default_config.toml)."""
    with (Path(__file__).resolve().parent / "default_config.toml").open("rb") as f:
        return tomllib.load(f)


def tab_names() -> list[str]:
    return [str(t["worksheet"]) for t in config()["tabs"]]


def tab_filters() -> list[tuple[str, dict[str, Any]]]:
    """(tab, its filters): [filters] with the tab's own keys on top, and the roles."""
    cfg = config()
    base = {**cfg.get("filters", {}), "roles": cfg.get("roles", [])}
    sheet_keys = {"worksheet", "prune_after_days", "max_rows"}
    return [(t["worksheet"], {**base, **{k: v for k, v in t.items() if k not in sheet_keys}}) for t in cfg["tabs"]]


def sheet_options() -> dict[str, Any]:
    return dict(config().get("sheet", {}))


async def company_zone(session: AsyncSession) -> ZoneInfo:
    try:
        return ZoneInfo((await company_settings.get_company(session)).timezone)
    except NotFound:  # a first install, before the seed
        return ZoneInfo("UTC")


async def company_today(session: AsyncSession) -> date:
    return datetime.now(await company_zone(session)).date()


# ---- settings ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    scheduled: bool = False
    every_hours: int = 24
    platforms: tuple[str, ...] = tuple(DEFAULT_PLATFORMS)
    max_companies: int | None = None
    write_sheet: bool = True
    use_direct: bool = False
    version: int = 0


async def _settings_row(session: AsyncSession) -> JobScrapeSettings | None:
    return (await session.execute(select(JobScrapeSettings))).scalar_one_or_none()


async def load_settings(session: AsyncSession) -> Settings:
    row = await _settings_row(session)
    if row is None:
        return Settings()
    return Settings(
        scheduled=row.scheduled,
        every_hours=row.every_hours,
        platforms=tuple(p for p in row.platforms if p in PLATFORMS),
        max_companies=row.max_companies,
        write_sheet=row.write_sheet,
        use_direct=row.use_direct,
        version=row.version,
    )


async def update_settings(
    session: AsyncSession, *, actor_id: uuid.UUID, version: int, changes: dict[str, Any]
) -> Settings:
    row = await _settings_row(session)
    if row is None:
        row = JobScrapeSettings(platforms=list(DEFAULT_PLATFORMS), version=0)
        session.add(row)
        await session.flush()
    if row.version != version:
        raise PreconditionFailed()
    errors = []
    if "platforms" in changes:
        platforms = [p for p in PLATFORMS if p in set(changes["platforms"] or [])]
        if not platforms:
            errors.append(field_error("platforms", "Choose at least one job site"))
        changes["platforms"] = platforms
    if "every_hours" in changes and not 1 <= int(changes["every_hours"]) <= MAX_EVERY_HOURS:
        errors.append(field_error("every_hours", f"From 1 to {MAX_EVERY_HOURS} hours"))
    if changes.get("max_companies") is not None and not 1 <= int(changes["max_companies"]) <= 100_000:
        errors.append(field_error("max_companies", "From 1, or empty for all"))
    if errors:
        raise ValidationFailed("Invalid job scraper settings", errors=errors)
    before, after = {}, {}
    for name, value in changes.items():
        if getattr(row, name) != value:
            before[name], after[name] = getattr(row, name), value
            setattr(row, name, value)
    if after:
        row.version += 1
        row.updated_by = actor_id
        await session.flush()
        await audit.record(
            session,
            actor_id=actor_id,
            action="job_scrape_settings.updated",
            entity_type="job_scrape_settings",
            entity_id=row.id,
            before=before,
            after=after,
        )
    return await load_settings(session)


# ---- runs --------------------------------------------------------------------------------------------------------


def add_log(
    run: JobScrapeRun, level: LogLevel, text: str, detail: dict[str, Any] | None = None, now: datetime | None = None
) -> None:
    """Adds to the run's activity log (Bidding -> Job scraper: the server's own logs can't be read from the app).
    The same message again is counted on the last entry rather than repeated."""
    now = now or datetime.now(UTC)
    entries = list(run.log or [])
    text = text[:600]
    last = entries[-1] if entries else None
    if last and last.get("text") == text and last.get("level") == level:
        count = int(last.get("count", 1)) + 1
        entries[-1] = {**last, "at": now.isoformat(), "count": count, "detail": detail or last.get("detail")}
    else:
        entries.append({"at": now.isoformat(), "level": level, "text": text, "count": 1, "detail": detail})
    run.log = entries[-RUN_LOG_KEEP:]  # a new list: JSONB changes are only saved on assignment
    (log.info if level == "info" else log.warning)("job_scrape.run_log", run_id=str(run.id), text=text, detail=detail)


async def active_run(session: AsyncSession) -> JobScrapeRun | None:
    return (
        await session.execute(
            select(JobScrapeRun).where(JobScrapeRun.status.in_(ACTIVE)).order_by(JobScrapeRun.created_at).limit(1)
        )
    ).scalar_one_or_none()


@dataclass
class ProxyTraffic:
    requests: int = 0
    blocked: int = 0  # a job site refused it (403 / 429)
    failed: int = 0  # the proxy itself didn't carry the request


async def proxy_traffic(session: AsyncSession, since: datetime) -> dict[str, ProxyTraffic]:
    """Requests each proxy carried for the scrapes running since `since` (one still running, or that finished
    after it), by proxy id. A scrape counts whole, even the part before `since`: runs keep only their totals."""
    rows = await session.execute(
        select(JobScrapeRun.proxies).where(
            JobScrapeRun.started_at.is_not(None),
            (JobScrapeRun.finished_at.is_(None)) | (JobScrapeRun.finished_at >= since),
        )
    )
    out: dict[str, ProxyTraffic] = {}
    for (exits,) in rows:
        for e in exits or []:
            if not isinstance(e, dict) or not e.get("id"):
                continue  # the server's own address
            t = out.setdefault(str(e["id"]), ProxyTraffic())
            t.requests += int(e.get("requests") or 0)
            t.blocked += int(e.get("blocked") or 0)
            t.failed += int(e.get("failed") or 0)
    return out


async def start_run(
    session: AsyncSession, *, user_id: uuid.UUID | None, trigger: Literal["manual", "schedule"] = "manual"
) -> JobScrapeRun:
    """Queues a run with the current settings; the scraper process picks it up within seconds. One at a time."""
    if await active_run(session):
        raise Conflict("A scrape is already queued or running: stop it first, or wait for it to finish")
    s = await load_settings(session)
    run = JobScrapeRun(
        status="queued",
        trigger=trigger,
        started_by=user_id,
        platforms=list(s.platforms),
        max_companies=s.max_companies,
        write_sheet=s.write_sheet,
        progress={},
        tabs={},
        proxies=[],
        log=[],
        resume={},
    )
    session.add(run)
    await session.flush()
    sites = ", ".join(PLATFORM_NAMES[p] for p in s.platforms)
    limit = f", the first {s.max_companies:,} companies of each" if s.max_companies else ""
    add_log(run, "info", f"{'Started by the schedule' if trigger == 'schedule' else 'Queued'}: {sites}{limit}")
    return run


async def get_run(session: AsyncSession, run_id: uuid.UUID) -> JobScrapeRun:
    run = await session.get(JobScrapeRun, run_id)
    if run is None:
        raise NotFound("Scrape not found")
    return run


async def stop_run(session: AsyncSession, run_id: uuid.UUID, *, by: str) -> JobScrapeRun:
    run = await get_run(session, run_id)
    if run.status == "queued":
        run.status, run.finished_at = "stopped", datetime.now(UTC)
        add_log(run, "info", f"Stopped by {by} before it started")
    elif run.status == "running" and not run.stop_requested:
        run.stop_requested = True
        add_log(run, "info", f"Stop asked by {by}; the jobs found so far are kept")
    await session.flush()
    return run


async def next_scheduled_at(session: AsyncSession) -> datetime | None:
    """When the schedule starts the next scrape: every_hours after the last scrape started (by hand or by the
    schedule), or straight away if none ever has. None: no schedule. A scrape still going past that time is let
    finish; the next one then starts as soon as it does."""
    s = await load_settings(session)
    if not s.scheduled:
        return None
    last = await session.scalar(select(func.max(JobScrapeRun.started_at)))
    if last is None:
        settings_row = await _settings_row(session)
        return settings_row.updated_at if settings_row else datetime.now(UTC)
    return last + timedelta(hours=s.every_hours)


async def due_for_schedule(session: AsyncSession, now: datetime) -> bool:
    """The schedule is on, its time has come, and no scrape is queued or running."""
    at = await next_scheduled_at(session)
    return at is not None and at <= now and await active_run(session) is None


# ---- saved jobs --------------------------------------------------------------------------------------------------


def _row(tab: str, job: dict[str, Any], first_seen: date, run_id: uuid.UUID | None) -> dict[str, Any]:
    posted = str(job.get("updated_at") or job.get("posted_at") or "")[:10]
    try:
        posted_at = date.fromisoformat(posted) if posted else None
    except ValueError:
        posted_at = None
    salary = job.get("salary")
    return {
        "id": uuid.uuid4(),
        "tab": tab[:100],
        "key": str(job["key"])[:1000],
        "identity": job_identity(job.get("company"), job.get("title"))[:600],
        "title": str(job.get("title") or "")[:500],
        "company": str(job.get("company") or "")[:300],
        "location": str(job.get("location") or "")[:300],
        "country": str(job.get("country") or "")[:10],
        "remote": bool(job.get("remote")),
        "skill_level": str(job.get("skill_level") or "")[:20],
        "salary": "" if salary in (None, "") else str(salary)[:50],
        "ats": str(job.get("ats") or "")[:30],
        "is_recruiter": bool(job.get("is_recruiter")),
        "posted_at": posted_at,
        "first_seen": first_seen,
        "url": str(job.get("url") or "")[:2000],
        "run_id": run_id,
    }


async def known(session: AsyncSession, tab: str) -> tuple[set[str], set[str]]:
    """The keys and company + title identities already saved in a tab."""
    rows = await session.execute(select(ScrapedJob.key, ScrapedJob.identity).where(ScrapedJob.tab == tab))
    keys, idents = set(), set()
    for k, i in rows:
        keys.add(k)
        idents.add(i)
    return keys, idents


async def save_jobs(
    session: AsyncSession, tab: str, jobs: list[dict[str, Any]], *, first_seen: date, run_id: uuid.UUID | None
) -> int:
    """Inserts the jobs; one already in the tab (same key) is left alone. Returns how many were new."""
    if not jobs:
        return 0
    added = 0
    for start in range(0, len(jobs), 1000):
        values = [_row(tab, j, first_seen, run_id) for j in jobs[start : start + 1000]]
        stmt = insert(ScrapedJob).values(values).on_conflict_do_nothing(index_elements=["tab", "key"])
        result = await session.execute(stmt.returning(ScrapedJob.id))
        added += len(result.all())
    return added


async def tab_counts(session: AsyncSession) -> dict[str, int]:
    rows = await session.execute(select(ScrapedJob.tab, func.count()).group_by(ScrapedJob.tab))
    return {t: n for t, n in rows}


async def prune(session: AsyncSession, *, today: date, days: int) -> int:
    if not days:
        return 0
    result = await session.execute(delete(ScrapedJob).where(ScrapedJob.first_seen < today - timedelta(days=days)))
    return int(getattr(result, "rowcount", 0) or 0)


async def dead_companies(session: AsyncSession, now: datetime) -> dict[str, set[str]]:
    """The companies to skip: found gone within RECHECK_DEAD_AFTER. Older ones are checked again by this run."""
    out: dict[str, set[str]] = {}
    rows = await session.execute(
        select(DeadCompany.platform, DeadCompany.slug).where(DeadCompany.found_at > now - RECHECK_DEAD_AFTER)
    )
    for platform, slug in rows:
        out.setdefault(platform, set()).add(slug)
    return out


async def feed_state(session: AsyncSession, now: datetime) -> dict[str, dict[str, Any]]:
    """Each feed's (Workable's) latest tried_at, wait_until and last_modified, from the runs of the last two days
    (a block lasts a day): the run that tried it last may not be the latest run."""
    out: dict[str, dict[str, Any]] = {}
    rows = await session.execute(
        select(JobScrapeRun.progress)
        .where(JobScrapeRun.created_at > now - timedelta(days=2))
        .order_by(JobScrapeRun.created_at)
    )
    for (progress,) in rows:
        for platform in FEEDS:
            p = (progress or {}).get(platform) or {}
            state = out.setdefault(platform, {})
            for key in FEED_STATE:  # ISO times compare as text; a later run's last_modified is the newer one
                value = p.get(key)
                if value and (key == "last_modified" or value > (state.get(key) or "")):
                    state[key] = value
    return out


def feed_wait(state: dict[str, Any], now: datetime) -> datetime | None:
    """Until when a feed mustn't be downloaded again (FEED_EVERY after the last try, or when the site said); None:
    it may be now."""
    times = [datetime.fromisoformat(state["tried_at"]) + FEED_EVERY] if state.get("tried_at") else []
    if state.get("wait_until"):
        times.append(datetime.fromisoformat(state["wait_until"]))
    until = max(times, default=None)
    return until if until and until > now else None


ProxySiteRow = tuple[str, str, datetime | None, datetime | None]  # proxy id, site, worked_at, frozen_until


async def proxy_sites(session: AsyncSession) -> list[ProxySiteRow]:
    """What each site thinks of each saved proxy, from earlier runs (net.Exit.load)."""
    rows = await session.execute(
        select(ProxySite.proxy_id, ProxySite.site, ProxySite.worked_at, ProxySite.frozen_until)
    )
    return [(str(pid), site, worked, frozen) for pid, site, worked, frozen in rows]


async def save_proxy_sites(session: AsyncSession, changes: list[ProxySiteRow]) -> None:
    """A run's changes (net.Pool.site_changes). A freeze keeps the worked_at saved before; a proxy deleted during
    the run is left out."""
    ids = {uuid.UUID(pid) for pid, *_ in changes}
    if not ids:
        return
    # By table name, as the foreign key does: the proxies belong to dev_search (Sourcing -> Keys & Proxies).
    found = await session.execute(text("SELECT id FROM github_proxies WHERE id = ANY(:ids)"), {"ids": list(ids)})
    existing = set(found.scalars())
    values = [
        {"proxy_id": uuid.UUID(pid), "site": site[:100], "worked_at": worked, "frozen_until": frozen}
        for pid, site, worked, frozen in changes
        if uuid.UUID(pid) in existing
    ]
    for start in range(0, len(values), 1000):
        stmt = insert(ProxySite).values(values[start : start + 1000])
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["proxy_id", "site"],
                set_={
                    "worked_at": func.coalesce(stmt.excluded.worked_at, ProxySite.worked_at),
                    "frozen_until": stmt.excluded.frozen_until,
                },
            )
        )


async def add_dead(session: AsyncSession, dead: dict[str, set[str]], now: datetime) -> None:
    """Gone companies found (or found gone again) by a run: skipped for the next RECHECK_DEAD_AFTER."""
    values = [{"platform": p, "slug": s[:300], "found_at": now} for p, slugs in dead.items() for s in slugs]
    for start in range(0, len(values), 1000):
        stmt = insert(DeadCompany).values(values[start : start + 1000])
        await session.execute(
            stmt.on_conflict_do_update(index_elements=["platform", "slug"], set_={"found_at": stmt.excluded.found_at})
        )


async def revive(session: AsyncSession, alive: dict[str, set[str]]) -> int:
    """Companies a run checked again and found answering: off the gone list. Returns how many."""
    n = 0
    for platform, slugs in alive.items():
        batch = sorted(slugs)
        for start in range(0, len(batch), 1000):
            result = await session.execute(
                delete(DeadCompany).where(
                    DeadCompany.platform == platform, DeadCompany.slug.in_(batch[start : start + 1000])
                )
            )
            n += int(getattr(result, "rowcount", 0) or 0)
    return n


async def dead_counts(session: AsyncSession) -> dict[str, int]:
    rows = await session.execute(select(DeadCompany.platform, func.count()).group_by(DeadCompany.platform))
    return {p: n for p, n in rows}


async def forget_dead(session: AsyncSession) -> int:
    result = await session.execute(delete(DeadCompany))
    return int(getattr(result, "rowcount", 0) or 0)


async def mark_stale_runs(session: AsyncSession, now: datetime) -> list[JobScrapeRun]:
    """Runs left 'running' by a scraper process that stopped (a restart, e.g. a deploy). Returns them, failed."""
    rows = (
        await session.execute(
            select(JobScrapeRun).where(
                JobScrapeRun.status == "running",
                func.coalesce(JobScrapeRun.heartbeat_at, JobScrapeRun.started_at) < now - STALE_AFTER,
            )
        )
    ).scalars()
    out = []
    for run in rows:
        run.status, run.finished_at = "failed", now
        run.error = "The scraper stopped in the middle (the server restarted)"
        add_log(run, "error", run.error, now=now)
        out.append(run)
    return out


async def interrupt_running(session: AsyncSession, now: datetime) -> list[JobScrapeRun]:
    """At the scraper's start: whatever it was running when it last stopped can't still be running."""
    out = []
    for run in (await session.execute(select(JobScrapeRun).where(JobScrapeRun.status == "running"))).scalars():
        run.status, run.finished_at = "failed", now
        run.error = "Interrupted: the server restarted during the scrape"
        add_log(run, "error", run.error, now=now)
        out.append(run)
    return out


async def requeue(session: AsyncSession, old: JobScrapeRun, checked: dict[str, set[str]] | None = None) -> JobScrapeRun:
    """A fresh run with the interrupted one's choices. `checked`: the companies it got through (with those it had
    carried over itself), skipped by the new one; without (the process was killed), it starts over, which is safe:
    jobs already saved aren't added twice."""
    resume = {p: set(v) for p, v in (old.resume or {}).items()}
    for platform, slugs in (checked or {}).items():
        resume.setdefault(platform, set()).update(slugs)
    run = JobScrapeRun(
        status="queued",
        trigger=old.trigger,
        started_by=old.started_by,
        platforms=list(old.platforms),
        max_companies=old.max_companies,
        write_sheet=old.write_sheet,
        progress={},
        tabs={},
        proxies=[],
        log=[],
        resume={p: sorted(v) for p, v in resume.items()} if checked is not None else {},
    )
    session.add(run)
    await session.flush()
    went_on = sum(len(v) for v in resume.values()) if checked is not None else 0
    add_log(
        run,
        "info",
        f"Started again: the server restarted during the scrape started {old.created_at:%Y-%m-%d %H:%M} UTC"
        + (f"; the {went_on:,} companies it had checked are skipped" if went_on else "; from the start"),
    )
    return run


# ---- for Bidding -> Jobs -----------------------------------------------------------------------------------------

JOB_COLUMNS = (
    "key",
    "title",
    "company",
    "location",
    "country",
    "remote",
    "skill_level",
    "salary",
    "ats",
    "is_recruiter",
    "posted_at",
    "first_seen",
    "url",
)


async def jobs_by_tab(session: AsyncSession) -> dict[str, list[dict[str, Any]]] | None:
    """Every saved job, as the job-list sheet's rows, by tab. None until a run has got as far as crawling (so the jobs
    already in the sheet have all been copied in) and saved some: Bidding keeps reading the sheet until then."""
    crawled = select(JobScrapeRun.id).where(JobScrapeRun.progress != text("'{}'::jsonb")).limit(1)
    if await session.scalar(crawled) is None:
        return None
    if await session.scalar(select(ScrapedJob.id).limit(1)) is None:
        return None
    cols = [getattr(ScrapedJob, c) for c in JOB_COLUMNS]
    out: dict[str, list[dict[str, Any]]] = {t: [] for t in tab_names()}
    result = await session.execute(
        select(ScrapedJob.tab, *cols).order_by(ScrapedJob.first_seen.desc(), ScrapedJob.company, ScrapedJob.title)
    )
    for tab, *values in result:
        out.setdefault(tab, []).append(dict(zip(JOB_COLUMNS, values, strict=True)))
    return out
