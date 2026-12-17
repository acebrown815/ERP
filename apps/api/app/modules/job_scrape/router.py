"""Bidding -> Job scraper: its settings, Run now / Stop, and each run's progress and activity log. Anyone who sees the
job list (bidding.read) sees this; whoever manages the bidding sources (bidding.manage) runs it and changes it."""

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import NotFound
from app.core.pagination import Page, PageParams, page_params
from app.core.sorting import DescParam, SortParam, apply_sort
from app.modules.auth.api import CurrentUser, get_user, require, user_name_sql
from app.modules.bidding import api as bidding
from app.modules.dev_search import api as dev_search
from app.modules.job_scrape import service
from app.modules.job_scrape.engine.crawl import PLATFORMS, company_counts
from app.modules.job_scrape.engine.fetchers import FEEDS
from app.modules.job_scrape.models import JobScrapeRun

router = APIRouter(prefix="/job-scrape", tags=["job-scrape"])
Reader = Depends(require("bidding.read"))
Manager = Depends(require("bidding.manage"))


class JobScrapePlatformOut(BaseModel):
    key: str
    name: str
    companies: int
    dead: int  # known gone, skipped
    feed: bool = False  # one feed with every company's jobs (Workable), not a company list


class JobScrapeSettingsOut(BaseModel):
    scheduled: bool
    every_hours: int  # a new scrape this long after the last one started
    platforms: list[str]
    max_companies: int | None
    write_sheet: bool
    use_direct: bool
    version: int


class JobScrapeSettingsIn(BaseModel):
    version: int
    scheduled: bool | None = None
    every_hours: int | None = Field(default=None, ge=1, le=service.MAX_EVERY_HOURS)
    platforms: list[str] | None = None
    max_companies: int | None = Field(default=None, ge=1, le=100_000)
    write_sheet: bool | None = None
    use_direct: bool | None = None


class JobScrapeRunOut(BaseModel):
    id: uuid.UUID
    status: Literal["queued", "running", "done", "failed", "stopped"]
    trigger: Literal["manual", "schedule"]
    started_by_name: str | None
    platforms: list[str]
    max_companies: int | None
    write_sheet: bool
    stop_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    heartbeat_at: datetime | None
    progress: dict[str, dict[str, Any]]
    tabs: dict[str, dict[str, Any]]
    proxies: list[dict[str, Any]]
    error: str | None
    saved: int  # new jobs saved to the database
    problems: int  # warnings and errors in its log


class JobScrapeLogEntryOut(BaseModel):
    at: datetime
    level: Literal["info", "warn", "error"]
    text: str
    count: int = 1
    detail: dict[str, Any] | None = None


class JobScrapeRunDetailOut(JobScrapeRunOut):
    log: list[JobScrapeLogEntryOut]  # newest first


class JobScrapeTabOut(BaseModel):
    name: str
    jobs: int


class JobScrapeOverviewOut(BaseModel):
    settings: JobScrapeSettingsOut
    platforms: list[JobScrapePlatformOut]
    tabs: list[JobScrapeTabOut]
    jobs: int
    sheet_configured: bool
    proxies: int
    current: JobScrapeRunOut | None  # queued or running
    next_scheduled_at: datetime | None  # None: no schedule; in the past: as soon as the current one ends
    latest: JobScrapeRunOut | None  # the last one to end
    keep_days: int
    can_manage: bool


async def _names(session: AsyncSession, runs: list[JobScrapeRun]) -> dict[uuid.UUID, str]:
    out = {}
    for uid in {r.started_by for r in runs if r.started_by}:
        try:
            out[uid] = (await get_user(session, uid)).full_name
        except NotFound:
            continue
    return out


def _run_out(run: JobScrapeRun, names: dict[uuid.UUID, str]) -> dict[str, Any]:
    tabs = run.tabs or {}
    return {
        "id": run.id,
        "status": run.status,
        "trigger": run.trigger,
        "started_by_name": names.get(run.started_by) if run.started_by else None,
        "platforms": run.platforms,
        "max_companies": run.max_companies,
        "write_sheet": run.write_sheet,
        "stop_requested": run.stop_requested,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "heartbeat_at": run.heartbeat_at,
        "progress": run.progress or {},
        "tabs": tabs,
        "proxies": run.proxies or [],
        "error": run.error,
        "saved": sum(int(t.get("saved", 0)) + int(t.get("imported", 0)) for t in tabs.values()),
        "problems": sum(int(e.get("count", 1)) for e in run.log or [] if e.get("level") != "info"),
    }


def _settings_out(s: service.Settings) -> JobScrapeSettingsOut:
    return JobScrapeSettingsOut(
        scheduled=s.scheduled,
        every_hours=s.every_hours,
        platforms=list(s.platforms),
        max_companies=s.max_companies,
        write_sheet=s.write_sheet,
        use_direct=s.use_direct,
        version=s.version,
    )


@router.get("/overview", response_model=JobScrapeOverviewOut)
async def overview(user: CurrentUser = Reader, session: AsyncSession = Depends(get_session)) -> JobScrapeOverviewOut:
    settings = await service.load_settings(session)
    counts = await service.tab_counts(session)
    dead = await service.dead_counts(session)
    current = await service.active_run(session)
    latest = (
        await session.execute(
            select(JobScrapeRun)
            .where(JobScrapeRun.status.not_in(service.ACTIVE))
            .order_by(JobScrapeRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    names = await _names(session, [r for r in (current, latest) if r])
    companies = company_counts()
    return JobScrapeOverviewOut(
        settings=_settings_out(settings),
        platforms=[
            JobScrapePlatformOut(
                key=p,
                name=service.PLATFORM_NAMES[p],
                companies=companies.get(p, 0),
                dead=dead.get(p, 0),
                feed=p in FEEDS,
            )
            for p in PLATFORMS
        ],
        tabs=[JobScrapeTabOut(name=n, jobs=counts.get(n, 0)) for n in service.tab_names()],
        jobs=sum(counts.values()),
        sheet_configured=await bidding.job_sheet(session) is not None,
        proxies=len(await dev_search.proxies_for_scraping(session)),
        current=JobScrapeRunOut(**_run_out(current, names)) if current else None,
        next_scheduled_at=await service.next_scheduled_at(session),
        latest=JobScrapeRunOut(**_run_out(latest, names)) if latest else None,
        keep_days=int(service.sheet_options().get("prune_after_days", 30)),
        can_manage=user.can("bidding.manage"),
    )


@router.put("/settings", response_model=JobScrapeSettingsOut)
async def update_settings(
    body: JobScrapeSettingsIn, user: CurrentUser = Manager, session: AsyncSession = Depends(get_session)
) -> JobScrapeSettingsOut:
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    for name in ("scheduled", "every_hours", "platforms", "write_sheet", "use_direct"):
        if name in changes and changes[name] is None:
            del changes[name]  # these can't be emptied; max_companies can (all companies)
    saved = await service.update_settings(session, actor_id=user.id, version=body.version, changes=changes)
    await session.commit()
    return _settings_out(saved)


@router.get("/runs", response_model=Page[JobScrapeRunOut])
async def list_runs(
    params: PageParams = Depends(page_params),
    sort: SortParam = None,
    desc: DescParam = False,
    _: CurrentUser = Reader,
    session: AsyncSession = Depends(get_session),
) -> Page[JobScrapeRunOut]:
    total = await session.scalar(select(func.count()).select_from(JobScrapeRun)) or 0
    stmt = apply_sort(
        select(JobScrapeRun).order_by(JobScrapeRun.created_at.desc()),
        sort,
        desc,
        {
            "started": func.coalesce(JobScrapeRun.started_at, JobScrapeRun.created_at),
            "by": user_name_sql(JobScrapeRun.started_by),
            "status": JobScrapeRun.status,
            "took": JobScrapeRun.finished_at - JobScrapeRun.started_at,
        },
        unique=JobScrapeRun.id,
    )
    runs = list((await session.execute(stmt.offset(params.offset).limit(params.page_size))).scalars())
    names = await _names(session, runs)
    return Page(
        items=[JobScrapeRunOut(**_run_out(r, names)) for r in runs],
        total=total,
        page=params.page,
        page_size=params.page_size,
    )


@router.post("/runs", response_model=JobScrapeRunOut, status_code=201)
async def run_now(user: CurrentUser = Manager, session: AsyncSession = Depends(get_session)) -> JobScrapeRunOut:
    run = await service.start_run(session, user_id=user.id)
    await session.commit()
    return JobScrapeRunOut(**_run_out(run, {user.id: user.full_name}))


@router.get("/runs/{run_id}", response_model=JobScrapeRunDetailOut)
async def get_run(
    run_id: uuid.UUID, _: CurrentUser = Reader, session: AsyncSession = Depends(get_session)
) -> JobScrapeRunDetailOut:
    run = await service.get_run(session, run_id)
    out = _run_out(run, await _names(session, [run]))
    return JobScrapeRunDetailOut(**out, log=[JobScrapeLogEntryOut.model_validate(e) for e in reversed(run.log or [])])


@router.post("/runs/{run_id}/stop", response_model=JobScrapeRunOut)
async def stop_run(
    run_id: uuid.UUID, user: CurrentUser = Manager, session: AsyncSession = Depends(get_session)
) -> JobScrapeRunOut:
    run = await service.stop_run(session, run_id, by=user.full_name)
    await session.commit()
    return JobScrapeRunOut(**_run_out(run, await _names(session, [run])))


class JobScrapeForgotOut(BaseModel):
    forgotten: int


@router.post("/dead-companies/forget", response_model=JobScrapeForgotOut)
async def forget_dead(_: CurrentUser = Manager, session: AsyncSession = Depends(get_session)) -> JobScrapeForgotOut:
    """Companies whose job board was gone are checked again on the next run."""
    n = await service.forget_dead(session)
    await session.commit()
    return JobScrapeForgotOut(forgotten=n)
