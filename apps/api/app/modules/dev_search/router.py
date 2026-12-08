"""Developer search (GitHub): your tokens, search runs (start, stop, resume), the developers found and everyone's
status for each (seen, contacted, replied, not a fit; each person sets their own).

Shared with everyone who has dev_search.use: every developer found, every search (with its progress), and every
token's details (never its value). Only the person who started a search stops or resumes it (or an administrator,
with dev_search.use at scope all); anyone checks a token, only its owner removes it. Searches share every token (a
random working one per request).
"""

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.core.errors import ValidationFailed, field_error
from app.core.pagination import Page, PageParams, page_params, paginate
from app.core.sorting import DescParam, SortParam, sort_items
from app.modules.auth.api import CurrentUser, active_user_ids, get_user, require
from app.modules.dev_search import contactout, importer, proxies, service, sheets
from app.modules.dev_search.audit_log import record
from app.modules.dev_search.models import DevSearchRun, DevSheetExport, SheetWebhook
from app.modules.job_scrape import api as job_scrape
from app.modules.settings import api as settings

router = APIRouter(prefix="/dev-search", tags=["dev-search"])

User = Depends(require(service.PERMISSION))
# A running search that hasn't moved for this long: the background worker is probably not running.
STALE_AFTER = timedelta(minutes=5)


class TokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    hint: str
    github_login: str | None
    status: str
    limited_until: datetime | None
    expires_at: datetime | None
    last_used_at: datetime | None
    last_error: str | None
    created_at: datetime
    # The proxy its requests go through (none yet: given one at its next request; no proxies saved: direct).
    proxy_id: uuid.UUID | None = None
    proxy_since: datetime | None = None
    proxy_note: str | None = None  # why it last moved to another proxy


class SharedTokenOut(TokenOut):
    """A token in everyone's list: whose it is. Never the token itself."""

    user_id: uuid.UUID
    owner_name: str = ""
    mine: bool = False
    owner_active: bool = True  # false: its owner was deactivated, so searches no longer use it
    proxy_label: str | None = None


class TokenIn(BaseModel):
    label: str = Field(default="", max_length=80)
    token: str = Field(min_length=1, max_length=500)


class RunIn(BaseModel):
    locations: list[Annotated[str, Field(max_length=200)]] = Field(max_length=service.MAX_TERMS)
    keywords: list[Annotated[str, Field(max_length=200)]] = Field(max_length=service.MAX_TERMS)
    # Start it even though a search with the same conditions was already run (409 duplicate_search otherwise).
    confirm_duplicate: bool = False
    # Start it even though it will take more than a few hours (409 long_search otherwise).
    confirm_long: bool = False


class RunOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    user_name: str
    locations: list[str]
    keywords: list[str]
    status: str
    note: str | None
    resume_at: datetime | None
    current_location: str | None
    current_keyword: str | None
    page: int
    queued: int
    searches_done: int
    searches_total: int
    checked: int
    saved: int
    last_activity_at: datetime | None
    stale: bool  # running, yet nothing happened for a while: is the background worker running?
    created_at: datetime
    finished_at: datetime | None
    mine: bool  # started by the viewer
    can_manage: bool  # the viewer may stop / resume it


MarkStatus = Literal["seen", "contacted", "replied", "not_fit"]


class MarkOut(BaseModel):
    """One person's status for a developer."""

    user_id: uuid.UUID
    name: str
    status: MarkStatus
    updated_at: datetime
    mine: bool


class ExportedToOut(BaseModel):
    label: str  # the sheet's name, as its owner calls it
    user_name: str
    mine: bool
    exported_at: datetime


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source: str  # github, contactout or csv (uploaded from a file)
    login: str | None  # GitHub only
    linkedin_url: str | None  # ContactOut (or an uploaded file) only
    title: str | None
    name: str | None
    email: str
    location: str | None
    company: str | None
    bio: str | None
    blog: str | None
    twitter: str | None
    hireable: bool | None
    public_repos: int
    followers: int
    profile_url: str
    found_location: str
    found_keyword: str
    created_at: datetime
    email_source: str
    email_commit_url: str | None
    found_by: uuid.UUID | None
    found_by_name: str | None = None
    my_status: MarkStatus | None = None  # the viewer's own mark
    marks: list[MarkOut] = []  # everyone's marks, most recent first
    exports: list[ExportedToOut] = []  # the sheets they were exported to, by anyone, most recent first


class FinderOut(BaseModel):
    user_id: uuid.UUID
    name: str
    found: int


async def _run_out(
    session: AsyncSession, user: CurrentUser, run: DevSearchRun, names: dict[uuid.UUID, str] | None = None
) -> RunOut:
    if names is None or run.user_id not in names:
        names = {**(names or {}), run.user_id: (await get_user(session, run.user_id)).full_name}
    now = datetime.now(UTC)
    going = run.status == "running"
    at_location = run.location_index < len(run.locations) and run.status != "done"
    return RunOut(
        id=run.id,
        user_id=run.user_id,
        user_name=names[run.user_id],
        locations=run.locations,
        keywords=run.keywords,
        status=run.status,
        note=run.note,
        resume_at=run.resume_at,
        current_location=(run.queue_location if run.queue else run.locations[run.location_index])
        if at_location
        else None,
        current_keyword=(run.queue_keyword if run.queue else run.keywords[run.keyword_index]) if at_location else None,
        page=run.page,
        queued=len(run.queue),
        searches_done=run.searches_done,
        searches_total=service.total_searches(run),
        checked=run.checked,
        saved=run.saved,
        last_activity_at=run.last_activity_at,
        stale=going and (run.last_activity_at is None or now - run.last_activity_at > STALE_AFTER),
        created_at=run.created_at,
        finished_at=run.finished_at,
        mine=run.user_id == user.id,
        can_manage=service.can_manage(user, run),
    )


# ---- tokens ---------------------------------------------------------------------------------------------------------


@router.get("/tokens", response_model=list[TokenOut])
async def list_tokens(user: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> list[TokenOut]:
    return [TokenOut.model_validate(t) for t in await service.tokens_of(session, user.id)]


async def _everyones_tokens(session: AsyncSession, user: CurrentUser) -> list[SharedTokenOut]:
    """Yours first, then by owner and when added."""
    rows = await service.all_tokens(session)
    names = await lookup.resolve(session, "user", (t.user_id for t in rows))
    active = await active_user_ids(session, {t.user_id for t in rows})
    labels = {p.id: p.label for p in await proxies.all_proxies(session)}
    out = [
        SharedTokenOut.model_validate(t).model_copy(
            update={
                "owner_name": names.get(t.user_id, "Unknown"),
                "mine": t.user_id == user.id,
                "owner_active": t.user_id in active,
                "proxy_label": labels.get(t.proxy_id) if t.proxy_id else None,
            }
        )
        for t in rows
    ]
    return sorted(out, key=lambda t: (not t.mine, t.owner_name.lower(), t.created_at))


@router.get("/tokens/everyone", response_model=list[SharedTokenOut])
async def list_everyones_tokens(
    user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> list[SharedTokenOut]:
    """Every person's tokens: label, last 4 characters, account, status. The token itself is never returned.
    All of them (for the notices about the tokens); the Tokens page lists them a page at a time (below)."""
    return await _everyones_tokens(session, user)


TOKEN_SORTS: dict[str, Any] = {
    "owner": lambda t: t.owner_name,
    "label": lambda t: t.label,
    "github_login": lambda t: t.github_login,
    "status": lambda t: t.status if t.owner_active else "~",  # an inactive owner's token: after every status
    "proxy": lambda t: t.proxy_label,
    "expires_at": lambda t: t.expires_at,
    "last_used_at": lambda t: t.last_used_at,
}


@router.get("/tokens/everyone/page", response_model=Page[SharedTokenOut])
async def page_everyones_tokens(
    q: Annotated[str | None, Query(max_length=200)] = None,
    params: PageParams = Depends(page_params),
    sort: SortParam = None,
    desc: DescParam = False,
    user: CurrentUser = User,
    session: AsyncSession = Depends(get_session),
) -> Page[SharedTokenOut]:
    """Everyone's tokens a page at a time, in the same order; `q`: text in the owner's name, label or GitHub account."""
    rows = await _everyones_tokens(session, user)
    words = (q or "").casefold().split()
    if words:
        rows = [
            t
            for t in rows
            if all(
                w in f"{t.owner_name} {t.label} {t.github_login or ''} {t.hint} {t.proxy_label or ''}".casefold()
                for w in words
            )
        ]
    rows = sort_items(rows, sort, desc, TOKEN_SORTS)
    items = rows[params.offset : params.offset + params.page_size]
    return Page(items=items, total=len(rows), page=params.page, page_size=params.page_size)


@router.post("/tokens", response_model=TokenOut, status_code=201)
async def add_token(body: TokenIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> TokenOut:
    row = await service.add_token(session, user=user, label=body.label, token=body.token)
    await session.commit()
    return TokenOut.model_validate(row)


@router.post("/tokens/{token_id}/check", response_model=TokenOut)
async def check_token(
    token_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> TokenOut:
    row = await service.check_token(session, user=user, token_id=token_id)
    await session.commit()
    return TokenOut.model_validate(row)


@router.delete("/tokens/{token_id}", status_code=204)
async def delete_token(
    token_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> Response:
    await service.delete_token(session, user=user, token_id=token_id)
    await session.commit()
    return Response(status_code=204)


# ---- runs -----------------------------------------------------------------------------------------------------------


@router.get("/runs", response_model=Page[RunOut])
async def list_runs(
    mine: bool = False,
    params: PageParams = Depends(page_params),
    user: CurrentUser = User,
    session: AsyncSession = Depends(get_session),
) -> Page[RunOut]:
    """Everyone's searches, newest first; `mine=true`: only yours."""
    rows, total = await paginate(session, service.runs_stmt(user, mine=mine), params)
    names: dict[uuid.UUID, str] = {}
    items = []
    for run in rows:
        out = await _run_out(session, user, run, names)
        names[run.user_id] = out.user_name
        items.append(out)
    return Page(items=items, total=total, page=params.page, page_size=params.page_size)


@router.post("/runs", response_model=RunOut, status_code=201)
async def start_run(body: RunIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> RunOut:
    run = await service.start_run(
        session,
        user=user,
        locations=body.locations,
        keywords=body.keywords,
        confirm_duplicate=body.confirm_duplicate,
        confirm_long=body.confirm_long,
    )
    await session.commit()
    return await _run_out(session, user, run)


class SearchesTodayOut(BaseModel):
    limit: int | None  # searches per day, everyone together (company settings); None: no limit
    used: int
    left: int | None
    resets_at: datetime  # midnight in the company's time zone


@router.get("/searches-today", response_model=SearchesTodayOut)
async def searches_today(_: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> SearchesTodayOut:
    """How many searches were started today and how many are left, before starting one."""
    t = await service.searches_today(session)
    return SearchesTodayOut(limit=t.limit, used=t.used, left=t.left, resets_at=t.resets_at)


class GithubSettingsOut(BaseModel):
    searches_per_day: str  # "1" .. "20", or "off": no limit
    choices: list[str]
    can_edit: bool  # anyone with GitHub access


class GithubSettingsIn(BaseModel):
    searches_per_day: str


async def _settings_out(session: AsyncSession, user: CurrentUser) -> GithubSettingsOut:
    value = await settings.policy(session, service.SEARCHES_PER_DAY)
    choices = [*sorted(settings.POLICY_VALUES[service.SEARCHES_PER_DAY] - {"off"}, key=int), "off"]
    return GithubSettingsOut(searches_per_day=str(value), choices=choices, can_edit=True)


@router.get("/settings", response_model=GithubSettingsOut)
async def get_github_settings(
    user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> GithubSettingsOut:
    """The daily search limit, shown and changed on the Searches page by anyone with GitHub access."""
    return await _settings_out(session, user)


@router.put("/settings", response_model=GithubSettingsOut)
async def put_github_settings(
    body: GithubSettingsIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> GithubSettingsOut:
    await service.set_searches_per_day(session, user, body.searches_per_day)
    await session.commit()
    return await _settings_out(session, user)


class DuplicateCheckOut(BaseModel):
    same: list[RunOut]  # anyone's earlier searches with exactly these locations and skills
    already_searched: int  # of the location and skill pairs asked for, how many someone already searched
    total: int


@router.post("/runs/check", response_model=DuplicateCheckOut)
async def check_run(
    body: RunIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> DuplicateCheckOut:
    """Before starting: has anyone already run a search with these conditions, and how much of it is covered."""
    found = await service.check_duplicates(session, locations=body.locations, keywords=body.keywords)
    names: dict[uuid.UUID, str] = {}
    same = []
    for run in found.same:
        out = await _run_out(session, user, run, names)
        names[run.user_id] = out.user_name
        same.append(out)
    return DuplicateCheckOut(same=same, already_searched=found.already_searched, total=found.total)


class EstimateOut(BaseModel):
    searches: int  # location and skill pairs
    new_searches: int  # of those, the ones nobody has been through yet
    users: int  # GitHub users to look up, about
    accounts: int  # GitHub accounts with a working token, sharing the work
    hours: float
    duration: str  # the hours, in words ("about 3 hours")
    verdict: Literal["ok", "long", "too_big"]  # long: confirmed before starting; too_big: refused
    warn_hours: float
    max_hours: float


@router.post("/runs/estimate", response_model=EstimateOut)
async def estimate_run(body: RunIn, _: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> EstimateOut:
    """Before starting: about how long the search would take with the GitHub tokens there are, and whether it may
    start (too big ones are refused, long ones confirmed)."""
    e = await service.estimate(session, locations=body.locations, keywords=body.keywords)
    return EstimateOut(
        searches=e.searches,
        new_searches=e.new_searches,
        users=e.users,
        accounts=e.accounts,
        hours=round(e.hours, 2),
        duration=service.describe_hours(e.hours),
        verdict=e.verdict,
        warn_hours=service.WARN_HOURS,
        max_hours=service.MAX_HOURS,
    )


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> RunOut:
    return await _run_out(session, user, await service.get_run(session, user, run_id))


class RunLogEntryOut(BaseModel):
    """One line of a search's activity log. `count`: the same message this many times in a row (the last at `at`)."""

    at: datetime
    level: Literal["info", "warn", "error"]
    text: str
    count: int = 1
    detail: dict[str, Any] | None = None  # the GitHub request and its answer, or the error's traceback


@router.get("/runs/{run_id}/log", response_model=list[RunLogEntryOut])
async def get_run_log(
    run_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> list[RunLogEntryOut]:
    """What the search did and what went wrong, newest first: the server's own logs can't be read from the app."""
    run = await service.get_run(session, user, run_id)
    return [RunLogEntryOut.model_validate(e) for e in reversed(run.log or [])]


@router.post("/runs/{run_id}/stop", response_model=RunOut)
async def stop_run(run_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> RunOut:
    run = await service.stop_run(session, user, run_id)
    await session.commit()
    return await _run_out(session, user, run)


@router.post("/runs/{run_id}/resume", response_model=RunOut)
async def resume_run(
    run_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> RunOut:
    run = await service.resume_run(session, user, run_id)
    await session.commit()
    return await _run_out(session, user, run)


# ---- developers found -----------------------------------------------------------------------------------------------


def _filter(
    q: Annotated[str | None, Query(max_length=100)] = None,
    run_id: uuid.UUID | None = None,
    location: Annotated[list[str] | None, Query(max_length=200)] = None,  # any of them
    keyword: Annotated[list[str] | None, Query(max_length=200)] = None,  # any of them
    found_by: uuid.UUID | None = None,
    email_source: Literal["profile", "commit", "contactout", "csv"] | None = None,
    lives_in: Annotated[str | None, Query(max_length=200)] = None,
    min_followers: Annotated[int | None, Query(ge=0)] = None,
    min_repos: Annotated[int | None, Query(ge=0)] = None,
    hireable: bool | None = None,
    has_website: bool | None = None,
    added_from: date | None = None,
    added_to: date | None = None,
    sort: Literal[
        "newest",
        "oldest",
        "followers",
        "followers_asc",
        "repos",
        "name",
        "name_desc",
        "email",
        "email_desc",
        "location",
        "location_desc",
    ] = "newest",
    # Any of: none / seen / contacted / replied / not_fit (by anyone, or as status_by), or "me:" + one (by me).
    status: Annotated[list[str] | None, Query(max_length=40)] = None,
    status_by: Literal["anyone", "me"] = "anyone",
    exported: Literal["any", "none", "me", "not_me"] | None = None,
    user: CurrentUser = User,
) -> service.CandidateFilter:
    statuses = [s for s in status or [] if s]
    bad = [s for s in statuses if not service.STATUS_FILTER.match(s)]
    if bad:
        raise ValidationFailed("Unknown status", errors=[field_error("status", f"Unknown status: {bad[0]}")])
    return service.CandidateFilter(
        exported=exported,
        status=statuses,
        status_by=status_by,
        viewer_id=user.id,
        q=q,
        run_id=run_id,
        location=[v for v in location or [] if v][:200],
        keyword=[v for v in keyword or [] if v][:200],
        found_by=found_by,
        email_source=email_source,
        lives_in=lives_in,
        min_followers=min_followers,
        min_repos=min_repos,
        hireable=hireable,
        has_website=has_website,
        added_from=added_from,
        added_to=added_to,
        sort=sort,
    )


class FacetOut(BaseModel):
    value: str
    count: int


class FacetsOut(BaseModel):
    keywords: list[FacetOut]
    locations: list[FacetOut]


@router.get("/candidates/facets", response_model=FacetsOut)
async def candidate_facets(_: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> FacetsOut:
    """The skills and searched locations developers were found with, and how many each: the list's filters."""
    found = await service.facets(session)
    return FacetsOut(
        keywords=[FacetOut(value=v, count=n) for v, n in found.keywords],
        locations=[FacetOut(value=v, count=n) for v, n in found.locations],
    )


@router.get("/candidates", response_model=Page[CandidateOut])
async def list_candidates(
    f: service.CandidateFilter = Depends(_filter),
    params: PageParams = Depends(page_params),
    user: CurrentUser = User,
    session: AsyncSession = Depends(get_session),
) -> Page[CandidateOut]:
    rows, total = await paginate(session, service.candidates_stmt(f), params)
    marks = await service.marks_of(session, [c.id for c in rows])
    exports = await sheets.exported_to(session, [c.id for c in rows])
    names = await lookup.resolve(
        session,
        "user",
        [
            *(c.found_by for c in rows),
            *(m.user_id for ms in marks.values() for m in ms),
            *(e.user_id for es in exports.values() for e in es),
        ],
    )
    items = []
    for c in rows:
        out = CandidateOut.model_validate(c)
        out.found_by_name = names.get(c.found_by) if c.found_by else None
        out.marks = [
            MarkOut(
                user_id=m.user_id,
                name=names.get(m.user_id, "Unknown"),
                status=m.status,  # type: ignore[arg-type]
                updated_at=m.updated_at,
                mine=m.user_id == user.id,
            )
            for m in marks[c.id]
        ]
        out.my_status = next((m.status for m in out.marks if m.mine), None)
        out.exports = [
            ExportedToOut(
                label=e.label,
                user_name=names.get(e.user_id, "Unknown"),
                mine=e.user_id == user.id,
                exported_at=e.exported_at,
            )
            for e in exports[c.id]
        ]
        items.append(out)
    return Page(items=items, total=total, page=params.page, page_size=params.page_size)


class StatusCountsOut(BaseModel):
    none: int
    seen: int
    contacted: int
    replied: int
    not_fit: int


@router.get("/candidates/status-counts", response_model=StatusCountsOut)
async def count_statuses(
    f: service.CandidateFilter = Depends(_filter),
    _: CurrentUser = User,
    session: AsyncSession = Depends(get_session),
) -> StatusCountsOut:
    """Of the developers matching the other filters: how many are not marked, and how many have each status (by the
    viewer, or by anyone, as `status_by`)."""
    return StatusCountsOut(**await service.status_counts(session, f))


class StatusIn(BaseModel):
    status: MarkStatus | None  # null: clear your mark
    ids: list[uuid.UUID] = Field(default=[], max_length=service.MAX_BULK)
    # Instead of ids: every developer matching the filters in the query string (as the list shows them).
    all_matching: bool = False


class StatusResultOut(BaseModel):
    updated: int


@router.post("/candidates/status", response_model=StatusResultOut)
async def set_status(
    body: StatusIn,
    f: service.CandidateFilter = Depends(_filter),
    user: CurrentUser = User,
    session: AsyncSession = Depends(get_session),
) -> StatusResultOut:
    """Set your own status on several developers at once (or clear it). Others' marks are left as they are."""
    n = await service.set_status(
        session, user=user, status=body.status, ids=body.ids, matching=f if body.all_matching else None
    )
    await session.commit()
    return StatusResultOut(updated=n)


class RemoveIn(BaseModel):
    ids: list[uuid.UUID] = Field(default=[], max_length=service.MAX_BULK)
    # Instead of ids: every developer matching the filters in the query string (as the list shows them).
    all_matching: bool = False


class RemoveOut(BaseModel):
    removed: int
    not_yours: int  # left in the list: found by someone else (only they, or an administrator, remove them)


@router.post("/candidates/remove", response_model=RemoveOut)
async def remove_candidates(
    body: RemoveIn,
    f: service.CandidateFilter = Depends(_filter),
    user: CurrentUser = User,
    session: AsyncSession = Depends(get_session),
) -> RemoveOut:
    """Take developers off the shared list, for everyone: the ones you found, or any as an administrator. GitHub
    users removed aren't brought back by later searches."""
    r = await service.remove_candidates(session, user=user, ids=body.ids, matching=f if body.all_matching else None)
    await session.commit()
    return RemoveOut(removed=r.removed, not_yours=r.not_yours)


class EmailSourcesOut(BaseModel):
    profile: int
    commit: int
    contactout: int
    csv: int  # uploaded from a CSV file (not marked as from ContactOut)


@router.get("/candidates/email-sources", response_model=EmailSourcesOut)
async def count_email_sources(
    f: service.CandidateFilter = Depends(_filter),
    _: CurrentUser = User,
    session: AsyncSession = Depends(get_session),
) -> EmailSourcesOut:
    """Of the developers matching the other filters, how many have a public profile email and a commit one."""
    return EmailSourcesOut(**await service.email_sources(session, f))


@router.get("/candidates/finders", response_model=list[FinderOut])
async def list_finders(_: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> list[FinderOut]:
    """Everyone who found developers, with how many: the "Found by" filter."""
    rows = await service.finders(session)
    names = await lookup.resolve(session, "user", (uid for uid, _ in rows))
    return [FinderOut(user_id=uid, name=names.get(uid, "Unknown"), found=n) for uid, n in rows]


@router.get("/candidates/export")
async def export_candidates(
    f: service.CandidateFilter = Depends(_filter),
    user: CurrentUser = User,
    session: AsyncSession = Depends(get_session),
) -> Response:
    content = await service.candidates_csv(session, f)
    rows = sum(1 for _ in csv.reader(io.StringIO(content))) - 1
    await record(
        session,
        user,
        "developers.download",
        "dev_candidates",
        None,
        {"developers": rows, **service.filter_summary(f)},
    )
    await session.commit()
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="github-developers.csv"'},
    )


class DevImportIn(BaseModel):
    csv: str = Field(min_length=1, max_length=20_000_000)
    source: importer.ImportSource = "contactout"  # where the file came from
    label: str = Field(default="", max_length=200)  # what they are (the list's "skill" filter); default "CSV import"
    location: str = Field(default="", max_length=200)  # where they are (the "searched location" filter)
    commit: bool = False  # false: a preview, nothing saved


class DevImportErrorOut(BaseModel):
    line: int
    message: str


class DevImportPreviewOut(BaseModel):
    line: int
    name: str | None
    email: str
    title: str | None
    company: str | None
    location: str | None
    linkedin_url: str | None


class DevImportOut(BaseModel):
    rows: int
    new: int  # added, or (a preview) to be added
    already: int  # already in the list: the same email or LinkedIn profile
    duplicates: int  # in the file more than once
    errors: list[DevImportErrorOut]  # rows skipped, and why (the first 500)
    columns: dict[str, str]  # what each column was taken as: field -> the file's column name
    preview: list[DevImportPreviewOut]  # the first new ones
    committed: bool


@router.post("/candidates/import", response_model=DevImportOut)
async def import_candidates(
    body: DevImportIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> DevImportOut:
    """Developers from a CSV file (a ContactOut export, or any list with an email column), added to the shared list.
    Anyone already in it is skipped. Nothing is saved until `commit`."""
    try:
        r = await importer.run(
            session,
            user=user,
            text=body.csv,
            source=body.source,
            label=body.label,
            location=body.location,
            commit=body.commit,
        )
    except importer.UnreadableImport as e:
        raise ValidationFailed(str(e), errors=[field_error("csv", str(e))]) from e
    if body.commit:
        await session.commit()
    return DevImportOut(
        rows=r.rows,
        new=r.new,
        already=r.already,
        duplicates=r.duplicates,
        errors=[DevImportErrorOut(line=line, message=m) for line, m in r.errors[:500]],
        columns=r.columns,
        preview=[DevImportPreviewOut(**p) for p in r.preview],
        committed=body.commit,
    )


# ---- Google Sheets: your webhooks, and exports to them --------------------------------------------------------------


class WebhookOut(BaseModel):
    """One of your sheets. Never its secret, only whether it has one."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    url: str
    has_secret: bool = False
    last_used_at: datetime | None
    last_result: str | None  # the last export's, kept for the record
    last_error: str | None
    created_at: datetime
    # Every export to it so far: developers added, and those already in the sheet.
    exports: int = 0
    total_added: int = 0
    total_skipped: int = 0


class WebhookIn(BaseModel):
    label: str = Field(default="", max_length=80)
    url: str = Field(min_length=1, max_length=300)
    secret: str | None = Field(default=None, max_length=200)


class WebhookPatch(BaseModel):
    label: str | None = Field(default=None, max_length=80)
    url: str | None = Field(default=None, max_length=300)
    secret: str | None = Field(default=None, max_length=200)  # null: keep it; "": remove it


def _webhook_out(hook: SheetWebhook, totals: sheets.Totals | None = None) -> WebhookOut:
    out = WebhookOut.model_validate(hook)
    out.has_secret = bool(hook.secret_encrypted)
    t = totals or sheets.Totals()
    out.exports, out.total_added, out.total_skipped = t.exports, t.added, t.skipped
    return out


async def _one_out(session: AsyncSession, hook: SheetWebhook) -> WebhookOut:
    return _webhook_out(hook, (await sheets.totals(session, [hook.id])).get(hook.id))


SHEET_SCRIPT = Path(__file__).parent / "assets" / "AI-Collaboration-Email_Invitation_Sender.gs"


@router.get("/sheet-script", response_class=Response)
async def sheet_script(_: CurrentUser = User) -> Response:
    """The Apps Script to paste into a sheet (Sourcing -> My Sheets): it takes the exported developers and sends the
    invitations. The latest version, kept with the code."""
    return Response(
        SHEET_SCRIPT.read_bytes(),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{SHEET_SCRIPT.name}"', "Cache-Control": "no-store"},
    )


@router.get("/webhooks", response_model=list[WebhookOut])
async def list_webhooks(user: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> list[WebhookOut]:
    """Your own sheets (no one else sees them)."""
    hooks = await sheets.webhooks_of(session, user.id)
    totals = await sheets.totals(session, [h.id for h in hooks])
    return [_webhook_out(h, totals.get(h.id)) for h in hooks]


@router.post("/webhooks", response_model=WebhookOut, status_code=201)
async def add_webhook(
    body: WebhookIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> WebhookOut:
    hook = await sheets.add_webhook(session, user=user, label=body.label, url=body.url, secret=body.secret)
    await session.commit()
    return await _one_out(session, hook)


@router.patch("/webhooks/{webhook_id}", response_model=WebhookOut)
async def update_webhook(
    webhook_id: uuid.UUID, body: WebhookPatch, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> WebhookOut:
    hook = await sheets.update_webhook(
        session, user=user, webhook_id=webhook_id, label=body.label, url=body.url, secret=body.secret
    )
    await session.commit()
    return await _one_out(session, hook)


@router.delete("/webhooks/{webhook_id}", status_code=204)
async def delete_webhook(
    webhook_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> Response:
    await sheets.delete_webhook(session, user=user, webhook_id=webhook_id)
    await session.commit()
    return Response(status_code=204)


@router.post("/webhooks/{webhook_id}/test", response_model=WebhookOut)
async def test_webhook(
    webhook_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> WebhookOut:
    """Calls the sheet with no developers: is it reachable, does it take the secret, is its script up to date."""
    hook = await sheets.test_webhook(session, user=user, webhook_id=webhook_id)
    await session.commit()
    return await _one_out(session, hook)


class ExportIn(BaseModel):
    webhook_id: uuid.UUID
    ids: list[uuid.UUID] = Field(default=[], max_length=sheets.MAX_EXPORT)
    # Instead of ids: every developer matching the filters in the query string (as the list shows them).
    all_matching: bool = False


class ExportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    webhook_id: uuid.UUID | None
    webhook_label: str
    total: int = 0
    sent: int
    added: int
    skipped: int
    status: str
    error: str | None
    created_at: datetime
    finished_at: datetime | None


def _export_out(export: DevSheetExport) -> ExportOut:
    out = ExportOut.model_validate(export)
    out.total = len(export.candidate_ids)
    return out


@router.post("/exports", response_model=ExportOut, status_code=201)
async def start_export(
    body: ExportIn,
    f: service.CandidateFilter = Depends(_filter),
    user: CurrentUser = User,
    session: AsyncSession = Depends(get_session),
) -> ExportOut:
    """Send developers to one of your sheets; the background worker sends them in batches. As each batch reaches
    the sheet, your status on them becomes Contacted where you had none (any status you set stays as it is)."""
    ids = await service.matching_ids(session, f) if body.all_matching else body.ids
    export = await sheets.start_export(session, user=user, webhook_id=body.webhook_id, candidate_ids=ids)
    await session.commit()
    return _export_out(export)


@router.get("/exports", response_model=Page[ExportOut])
async def list_exports(
    params: PageParams = Depends(page_params), user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> Page[ExportOut]:
    """Your exports, newest first."""
    rows, total = await paginate(session, sheets.exports_stmt(user), params)
    return Page(items=[_export_out(e) for e in rows], total=total, page=params.page, page_size=params.page_size)


@router.get("/exports/{export_id}", response_model=ExportOut)
async def get_export(
    export_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> ExportOut:
    return _export_out(await sheets.get_export(session, user, export_id))


# ---- ContactOut: find people, reveal and save the ones chosen ------------------------------------------------------


class CreditsOut(BaseModel):
    email: int | None
    phone: int | None
    search: int | None
    error: str | None  # why they couldn't be read


class ContactOutStateOut(BaseModel):
    configured: bool
    hint: str | None  # the key's last 4 characters
    updated_at: datetime | None
    credits: CreditsOut | None
    can_manage: bool  # administrators set and remove the key
    seniorities: list[str]
    experience: list[str]


class ContactOutKeyIn(BaseModel):
    key: str = Field(min_length=1, max_length=500)


class ContactOutFiltersIn(BaseModel):
    job_title: list[str] = Field(default=[], max_length=50)
    skills: list[str] = Field(default=[], max_length=50)
    location: list[str] = Field(default=[], max_length=50)
    company: list[str] = Field(default=[], max_length=50)
    seniority: list[str] = Field(default=[], max_length=50)
    years_of_experience: list[str] = Field(default=[], max_length=50)
    industry: list[str] = Field(default=[], max_length=50)
    keyword: str = Field(default="", max_length=500)
    current_titles_only: bool = True
    company_filter: Literal["current", "past", "both"] = "both"

    def filters(self) -> contactout.Filters:
        return contactout.Filters(**self.model_dump(exclude={"page"}))


class ContactOutSearchIn(ContactOutFiltersIn):
    page: int = Field(default=1, ge=1, le=400)


class ContactOutCountOut(BaseModel):
    total: int
    with_email: int
    with_phone: int


class ContactOutPersonOut(BaseModel):
    linkedin_url: str
    name: str
    title: str | None
    headline: str | None
    company: str | None
    location: str | None
    skills: list[str]
    seniority: str | None
    has_email: bool
    has_phone: bool
    candidate_id: uuid.UUID | None  # already in the developer list


class ContactOutPageOut(BaseModel):
    page: int
    page_size: int
    total: int
    people: list[ContactOutPersonOut]


class ChosenIn(BaseModel):
    linkedin_url: str = Field(max_length=500)
    name: str = Field(default="", max_length=300)
    title: str | None = Field(default=None, max_length=300)
    headline: str | None = Field(default=None, max_length=2000)
    company: str | None = Field(default=None, max_length=300)
    location: str | None = Field(default=None, max_length=300)
    found_keyword: str = Field(default="", max_length=200)
    found_location: str = Field(default="", max_length=200)


class RevealIn(BaseModel):
    profiles: list[ChosenIn] = Field(min_length=1, max_length=contactout.MAX_REVEAL)


class RevealOut(BaseModel):
    saved: int  # new developers, with their email
    saved_urls: list[str]  # their LinkedIn URLs, as sent
    no_email: int  # ContactOut had no email for them
    already: int  # already in the list: not revealed again
    same_email: int  # their email was already in the list


async def _contactout_out(session: AsyncSession, user: CurrentUser) -> ContactOutStateOut:
    st = await contactout.state(session)
    return ContactOutStateOut(
        configured=st.configured,
        hint=st.hint,
        updated_at=st.updated_at,
        credits=CreditsOut(**st.credits.__dict__) if st.credits else None,
        can_manage=service.sees_all(user),
        seniorities=list(contactout.SENIORITIES),
        experience=list(contactout.EXPERIENCE),
    )


@router.get("/contactout", response_model=ContactOutStateOut)
async def contactout_state(
    user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> ContactOutStateOut:
    """Whether ContactOut is set up, and the credits left (email, phone, search). Never the key."""
    return await _contactout_out(session, user)


@router.put("/contactout/key", response_model=ContactOutStateOut)
async def set_contactout_key(
    body: ContactOutKeyIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> ContactOutStateOut:
    """Administrators: the company's ContactOut API key, checked with ContactOut first."""
    await contactout.set_key(session, user=user, key=body.key)
    await session.commit()
    return await _contactout_out(session, user)


@router.delete("/contactout/key", status_code=204)
async def delete_contactout_key(user: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> Response:
    await contactout.delete_key(session, user=user)
    await session.commit()
    return Response(status_code=204)


@router.post("/contactout/count", response_model=ContactOutCountOut)
async def contactout_count(
    body: ContactOutFiltersIn, _: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> ContactOutCountOut:
    """Free: how many people match, and about how many have an email."""
    c = await contactout.count(session, body.filters())
    return ContactOutCountOut(total=c.total, with_email=c.with_email, with_phone=c.with_phone)


@router.post("/contactout/search", response_model=ContactOutPageOut)
async def contactout_search(
    body: ContactOutSearchIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> ContactOutPageOut:
    """One page of people (up to 25), without emails or phones: 1 search credit per person returned."""
    result = await contactout.search(session, user=user, filters=body.filters(), page=body.page)
    await session.commit()
    return ContactOutPageOut(
        page=result.page,
        page_size=contactout.PAGE_SIZE,
        total=result.total,
        people=[ContactOutPersonOut(**p.__dict__) for p in result.people],
    )


@router.post("/contactout/reveal", response_model=RevealOut)
async def contactout_reveal(
    body: RevealIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> RevealOut:
    """The emails of the people chosen (1 email credit per email found), saved to the developer list."""
    chosen = [contactout.Chosen(**c.model_dump()) for c in body.profiles]
    r = await contactout.reveal(session, user=user, chosen=chosen)
    await session.commit()
    return RevealOut(
        saved=len(r.saved), saved_urls=r.saved_urls, no_email=r.no_email, already=r.already, same_email=r.same_email
    )


# ---- proxies for GitHub requests ------------------------------------------------------------------------------------


class ProxyUsageOut(BaseModel):
    """How GitHub answered through the proxy over the last 24 hours."""

    requests: int
    limited: int  # GitHub's rate limits
    blocked: int  # GitHub refused the address (HTTP 451, or 403 without a limit)
    failed: int  # the proxy itself couldn't carry the request (unreachable, expired)
    state: Literal["unused", "healthy", "often_limited", "blocked", "failing"]


class ScraperUsageOut(BaseModel):
    """What the job scraper sent through the proxy, in the scrapes of the last 24 hours."""

    requests: int
    blocked: int  # a job site refused it (403 / 429)
    failed: int  # the proxy itself couldn't carry the request


class ProxyOut(BaseModel):
    """A proxy, as everyone sees it: never its password or full address."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    address: str  # scheme://host:port
    last_checked_at: datetime | None
    last_ok: bool | None
    last_ip: str | None
    last_error: str | None
    created_at: datetime
    resting_until: datetime | None = None  # given to no token until then, after problems (last_error says which)
    tokens: int = 0  # GitHub tokens whose requests go through it
    usage: ProxyUsageOut | None = None
    scraper: ScraperUsageOut | None = None


class ProxiesOut(BaseModel):
    items: list[ProxyOut]
    can_manage: bool  # administrators add and remove them; anyone with GitHub access checks them


async def _proxies_out(session: AsyncSession, user: CurrentUser) -> ProxiesOut:
    rows = await proxies.all_proxies(session)
    usage = await proxies.health(session)
    tokens = await proxies.token_counts(session)
    scraped = await job_scrape.proxy_traffic(session, datetime.now(UTC) - proxies.STATS_WINDOW)
    items = []
    for p in rows:
        h = usage.get(p.id, proxies.Health())
        out = ProxyOut.model_validate(p)
        out.tokens = tokens.get(p.id, 0)
        out.usage = ProxyUsageOut(
            requests=h.requests, limited=h.limited, blocked=h.blocked, failed=h.failed, state=h.state
        )
        s = scraped.get(str(p.id), job_scrape.ProxyTraffic())
        out.scraper = ScraperUsageOut(requests=s.requests, blocked=s.blocked, failed=s.failed)
        items.append(out)
    return ProxiesOut(items=items, can_manage=proxies.can_manage(user))


class ProxyIn(BaseModel):
    label: str = Field(default="", max_length=80)
    url: str = Field(min_length=1, max_length=500)


@router.get("/proxies", response_model=ProxiesOut)
async def list_proxies(user: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> ProxiesOut:
    """The proxies GitHub requests go through, how many tokens each carries, and how GitHub answered through each."""
    return await _proxies_out(session, user)


@router.post("/proxies", response_model=ProxyOut, status_code=201)
async def add_proxy(body: ProxyIn, user: CurrentUser = User, session: AsyncSession = Depends(get_session)) -> ProxyOut:
    row = await proxies.add_proxy(session, user=user, label=body.label, url=body.url)
    await session.commit()
    return ProxyOut.model_validate(row)


@router.post("/proxies/{proxy_id}/check", response_model=ProxyOut)
async def check_proxy(
    proxy_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> ProxyOut:
    """Through the proxy: is GitHub reachable, and which address does it see."""
    row = await proxies.check(session, user=user, proxy_id=proxy_id)
    await session.commit()
    return ProxyOut.model_validate(row)


@router.delete("/proxies/{proxy_id}", status_code=204)
async def delete_proxy(
    proxy_id: uuid.UUID, user: CurrentUser = User, session: AsyncSession = Depends(get_session)
) -> Response:
    """Its tokens move to the other proxies at their next request (direct if it was the last one)."""
    await proxies.delete_proxy(session, user=user, proxy_id=proxy_id)
    await session.commit()
    return Response(status_code=204)
