"""All bids, on every platform (models.py): the bids sheet's job-board applications, tabs of the sheet assigned to a
platform, and bids entered in the app or uploaded as CSV."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import ValidationFailed, field_error
from app.core.pagination import Page, PageParams, page_params
from app.core.sorting import DescParam, SortParam, sort_items
from app.modules.auth.api import CurrentUser, require
from app.modules.bidding import api as bidding
from app.modules.employees import api as employees
from app.modules.platform_bids import importer, service
from app.modules.platform_bids.models import BidPlatform, PlatformBid
from app.modules.projects import api as projects
from app.modules.rbac.api import Scope

router = APIRouter(tags=["platform bids"])

Read = Depends(require("platform_bids.read"))
Write = Depends(require("platform_bids.write"))
Manage = Depends(require("platform_bids.manage"))
SheetManager = Depends(require("bidding.manage"))
Cache = Depends(bidding.get_cache)

PlatformKind = Literal["freelance", "ai_training", "job_board", "other"]
BidKind = Literal["proposal", "application", "assessment"]
RateType = Literal["fixed", "hourly", "none"]
Status = Literal[
    "submitted", "viewed", "replied", "interview", "offer", "hired", "declined", "withdrawn", "no_response"
]


# ---- platforms ------------------------------------------------------------------------------------------------------


class BidPlatformOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    system_key: str | None  # "job_boards": the bids sheet's job-board applications
    kind: str
    website: str | None
    uses_connects: bool
    is_active: bool
    position: int
    version: int


class PlatformIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: PlatformKind = "freelance"
    website: str | None = Field(default=None, max_length=200)
    uses_connects: bool = False
    is_active: bool = True
    position: int = Field(default=100, ge=0, le=1000)


class PlatformPatch(BaseModel):
    version: int
    name: str | None = Field(default=None, min_length=1, max_length=80)
    kind: PlatformKind | None = None
    website: str | None = Field(default=None, max_length=200)
    uses_connects: bool | None = None
    is_active: bool | None = None
    position: int | None = Field(default=None, ge=0, le=1000)


@router.get("/bid-platforms", response_model=list[BidPlatformOut])
async def list_platforms(
    active: bool = False, _: CurrentUser = Read, session: AsyncSession = Depends(get_session)
) -> Any:
    return await service.platforms(session, active_only=active)


@router.post("/bid-platforms", response_model=BidPlatformOut, status_code=201)
async def create_platform(
    body: PlatformIn, user: CurrentUser = Manage, session: AsyncSession = Depends(get_session)
) -> Any:
    p = await service.create_platform(session, actor_id=user.id, data=body.model_dump())
    await session.commit()
    return p


@router.patch("/bid-platforms/{platform_id}", response_model=BidPlatformOut)
async def update_platform(
    platform_id: uuid.UUID,
    body: PlatformPatch,
    user: CurrentUser = Manage,
    session: AsyncSession = Depends(get_session),
) -> Any:
    p = await service.update_platform(
        session,
        actor_id=user.id,
        platform_id=platform_id,
        version=body.version,
        changes=body.model_dump(exclude_unset=True, exclude={"version"}),
    )
    await session.commit()
    return p


# ---- bids -----------------------------------------------------------------------------------------------------------

Source = Literal["app", "sheet", "job_board"]


class PlatformBidOut(BaseModel):
    id: str  # a bid's id; for a job-board application from the sheet, "sheet:<tab>:<row>"
    source: Source  # app: entered here; sheet: a platform's tab of the bids sheet; job_board: the sheet's job boards
    sheet_tab: str | None  # the sheet tab it comes from
    employee_id: uuid.UUID | None  # None: a job-board tab nobody has claimed
    employee_name: str
    platform_id: uuid.UUID
    platform_name: str
    account: str | None
    bid_date: date | None
    kind: str
    title: str
    url: str | None
    client: str | None
    rate_type: str
    amount: Decimal | None
    currency: str
    connects: int | None
    status: str
    status_at: datetime | None
    project_id: uuid.UUID | None
    project_name: str | None
    notes: str | None
    # Job-board applications only (the bids sheet's columns):
    location: str | None = None
    salary: str | None = None
    resume: str | None = None
    score: float | None = None
    duplicate: bool | None = None  # another tab applied to the same job
    in_job_list: bool | None = None  # matched to a job of the job list
    can_edit: bool
    version: int


class BidFields(BaseModel):
    platform_id: uuid.UUID
    account: str | None = Field(default=None, max_length=120)
    bid_date: date
    kind: BidKind = "proposal"
    title: str = Field(min_length=1, max_length=300)
    url: str | None = Field(default=None, max_length=1000, pattern=r"^https?://")
    client: str | None = Field(default=None, max_length=200)
    rate_type: RateType = "fixed"
    amount: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    currency: str = Field(default="USD", min_length=3, max_length=10)
    connects: int | None = Field(default=None, ge=0, le=1000)
    status: Status = "submitted"
    project_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=5000)


class BidIn(BidFields):
    employee_id: uuid.UUID | None = None  # someone else's: only for those who record everyone's bids


class BidPatch(BaseModel):
    version: int
    employee_id: uuid.UUID | None = None
    platform_id: uuid.UUID | None = None
    account: str | None = Field(default=None, max_length=120)
    bid_date: date | None = None
    kind: BidKind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=300)
    url: str | None = Field(default=None, max_length=1000, pattern=r"^https?://")
    client: str | None = Field(default=None, max_length=200)
    rate_type: RateType | None = None
    amount: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    currency: str | None = Field(default=None, min_length=3, max_length=10)
    connects: int | None = Field(default=None, ge=0, le=1000)
    status: Status | None = None
    project_id: uuid.UUID | None = None
    notes: str | None = Field(default=None, max_length=5000)


async def _out(session: AsyncSession, user: CurrentUser, bids: list[PlatformBid]) -> list[PlatformBidOut]:
    people = await employees.names(session, list({b.employee_id for b in bids}))
    platforms = {p.id: p.name for p in await service.platforms(session)}
    project_names = await projects.names(session, [b.project_id for b in bids if b.project_id])
    tab_names = {t.tab_key: t.tab_name for t in await service.sheet_tabs(session)}
    own = await service.own_employee_id(session, user)
    return [
        PlatformBidOut(
            id=str(b.id),
            source="sheet" if b.source == "sheet" else "app",
            sheet_tab=tab_names.get(b.sheet_tab, b.sheet_tab) if b.sheet_tab else None,
            employee_id=b.employee_id,
            employee_name=people.get(b.employee_id, "?"),
            platform_id=b.platform_id,
            platform_name=platforms.get(b.platform_id, "?"),
            account=b.account,
            bid_date=b.bid_date,
            kind=b.kind,
            title=b.title,
            url=b.url,
            client=b.client,
            rate_type=b.rate_type,
            amount=b.amount,
            currency=b.currency,
            connects=b.connects,
            status=b.status,
            status_at=b.status_at,
            project_id=b.project_id,
            project_name=project_names.get(b.project_id) if b.project_id else None,
            notes=b.notes,
            can_edit=await service.can_edit(session, user, b, own),
            version=b.version,
        )
        for b in bids
    ]


def _job_board_out(b: service.JobBoardBid, platform: BidPlatform, people: dict[uuid.UUID, str]) -> PlatformBidOut:
    return PlatformBidOut(
        id=b.id,
        source="job_board",
        sheet_tab=b.tab,
        employee_id=b.employee_id,
        employee_name=people.get(b.employee_id, b.tab) if b.employee_id else b.tab,
        platform_id=platform.id,
        platform_name=platform.name,
        account=None,
        bid_date=b.bid_date,
        kind="application",
        title=b.title or "(no title)",
        url=b.url or None,
        client=b.company or None,
        rate_type="none",
        amount=None,
        currency="USD",
        connects=None,
        status="submitted",
        status_at=None,
        project_id=None,
        project_name=None,
        notes=None,
        location=b.location or None,
        salary=b.salary or None,
        resume=b.resume or None,
        score=b.score,
        duplicate=b.duplicate,
        in_job_list=b.in_job_list,
        can_edit=False,
        version=0,
    )


async def _job_board_visible(session: AsyncSession, user: CurrentUser) -> set[uuid.UUID] | None:
    """Whose job-board applications they may see: the bidding pages' rule (bidding.read: their own, or everyone's)."""
    scope = user.scope_for("bidding.read")
    if scope == Scope.ALL:
        return None
    own = await service.own_employee_id(session, user) if scope is not None else None
    return {own} if own else set()


async def _job_board_rows(
    session: AsyncSession, user: CurrentUser, cache: Any, f: service.Filters, platform: BidPlatform
) -> list[service.JobBoardBid]:
    if f.platform_id not in (None, platform.id):
        return []
    visible = await _job_board_visible(session, user)
    if visible == set():
        return []
    snap = await cache.get()
    return service.job_board_bids(snap, await service.tab_owners(session), f, visible)


def _filters(
    platform_id: uuid.UUID | None = None,
    employee_id: uuid.UUID | None = None,
    status: Status | None = None,
    kind: BidKind | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> service.Filters:
    return service.Filters(platform_id, employee_id, status, kind, q, date_from, date_to)


BID_SORTS: dict[str, Any] = {
    "bid_date": lambda b: b.bid_date,
    "person": lambda b: b.employee_name,
    "platform": lambda b: b.platform_name,
    "job": lambda b: b.title,
    "amount": lambda b: b.amount,
    "status": lambda b: b.status,
}


@router.get("/platform-bids", response_model=Page[PlatformBidOut])
async def list_bids(
    params: PageParams = Depends(page_params),
    f: service.Filters = Depends(_filters),
    sort: SortParam = None,
    desc: DescParam = False,
    user: CurrentUser = Read,
    session: AsyncSession = Depends(get_session),
    cache: Any = Cache,
) -> Page[PlatformBidOut]:
    """Every bid, newest first: the platform bids (everyone's) and the bids sheet's job-board applications (as the
    bidding pages show them: their own, or everyone's)."""
    job_boards = await service.job_boards(session)
    assert job_boards is not None
    rows = await _out(session, user, await service.matching(session, f))
    sheet = await _job_board_rows(session, user, cache, f, job_boards)
    people = await employees.names(session, list({b.employee_id for b in sheet if b.employee_id}))
    rows += [_job_board_out(b, job_boards, people) for b in sheet]
    rows.sort(key=lambda b: b.bid_date or date.min, reverse=True)  # stable: platform bids keep their newest-first order
    rows = sort_items(rows, sort, desc, BID_SORTS)
    page = rows[params.offset : params.offset + params.page_size]
    return Page(items=page, total=len(rows), page=params.page, page_size=params.page_size)


class BidPerson(BaseModel):
    id: uuid.UUID
    name: str


class PlatformBidOptionsOut(BaseModel):
    platforms: list[BidPlatformOut]  # active ones, to choose from
    columns: list[str]  # the CSV header row, in the form's order
    tab_columns: list[str]  # the header row of a sheet tab assigned to a platform
    job_boards_id: uuid.UUID  # the platform of the bids sheet's job-board applications
    sees_job_boards: bool  # bidding.read: the job-board applications are in their list
    me: uuid.UUID | None  # their own employee record
    can_write: bool
    record_for_others: bool
    people: list[BidPerson]  # who can be filtered on, or (when recording for others) chosen


@router.get("/platform-bids/options", response_model=PlatformBidOptionsOut)
async def options(user: CurrentUser = Read, session: AsyncSession = Depends(get_session)) -> PlatformBidOptionsOut:
    others = service.may_record_for_others(user)
    stmt = select(employees.Employee.id, employees.Employee.full_name).order_by(employees.Employee.full_name)
    if not others:
        stmt = stmt.where(employees.Employee.status == "active")
    people = [BidPerson(id=i, name=n) for i, n in (await session.execute(stmt)).all()]
    job_boards = await service.job_boards(session)
    assert job_boards is not None
    return PlatformBidOptionsOut(
        platforms=[BidPlatformOut.model_validate(p) for p in await service.platforms(session, active_only=True)],
        columns=importer.HEADER_ROW,
        tab_columns=importer.TAB_HEADER_ROW,
        job_boards_id=job_boards.id,
        sees_job_boards=await _job_board_visible(session, user) != set(),
        me=await service.own_employee_id(session, user),
        can_write=user.can("platform_bids.write"),
        record_for_others=others,
        people=people,
    )


class PlatformBidFunnelOut(BaseModel):
    bids: int
    tracked: int  # bids whose status is followed; the rates are of these (job-board applications have no status)
    viewed: int
    replied: int
    interview: int
    offer: int
    hired: int
    open: int
    connects: int
    won: dict[str, Decimal]  # hired bids' amounts, by currency
    response_rate: Decimal | None  # replied or further, of the tracked bids
    interview_rate: Decimal | None
    hire_rate: Decimal | None
    connects_per_hire: Decimal | None


class PlatformBidGroupOut(PlatformBidFunnelOut):
    id: uuid.UUID
    name: str


class PlatformBidWeekOut(BaseModel):
    week_start: date
    bids: int
    replied: int
    hired: int


class PlatformBidStatsOut(BaseModel):
    total: PlatformBidFunnelOut
    platforms: list[PlatformBidGroupOut]
    people: list[PlatformBidGroupOut]
    weeks: list[PlatformBidWeekOut]


def _rate(part: int, whole: int) -> Decimal | None:
    return (Decimal(part) / whole).quantize(Decimal("0.001")) if whole else None


def _funnel(f: service.Funnel) -> dict[str, Any]:
    return {
        "bids": f.bids,
        "tracked": f.tracked,
        "viewed": f.viewed,
        "replied": f.replied,
        "interview": f.interview,
        "offer": f.offer,
        "hired": f.hired,
        "open": f.open,
        "connects": f.connects,
        "won": dict(f.won),
        "response_rate": _rate(f.replied, f.tracked),
        "interview_rate": _rate(f.interview, f.tracked),
        "hire_rate": _rate(f.hired, f.tracked),
        "connects_per_hire": (Decimal(f.connects) / f.hired).quantize(Decimal("0.1"))
        if f.hired and f.connects
        else None,
    }


@router.get("/platform-bids/stats", response_model=PlatformBidStatsOut)
async def bid_stats(
    f: service.Filters = Depends(_filters),
    user: CurrentUser = Read,
    session: AsyncSession = Depends(get_session),
    cache: Any = Cache,
) -> PlatformBidStatsOut:
    """How far bids get, per platform and per person, and bids per week; job-board applications count as bids."""
    job_boards = await service.job_boards(session)
    assert job_boards is not None
    sheet = await _job_board_rows(session, user, cache, f, job_boards)
    fig = await service.stats(session, f, sheet, job_boards.id)
    platform_names = {p.id: p.name for p in await service.platforms(session)}
    people = await employees.names(session, list(fig.by_person))

    def groups(data: dict[uuid.UUID, service.Funnel], names: dict[uuid.UUID, str]) -> list[PlatformBidGroupOut]:
        out = [PlatformBidGroupOut(id=k, name=names.get(k, "?"), **_funnel(v)) for k, v in data.items()]
        return sorted(out, key=lambda g: (-g.bids, g.name.lower()))

    return PlatformBidStatsOut(
        total=PlatformBidFunnelOut(**_funnel(fig.total)),
        platforms=groups(fig.by_platform, platform_names),
        people=groups(fig.by_person, people),
        weeks=[
            PlatformBidWeekOut(week_start=w, bids=v.bids, replied=v.replied, hired=v.hired)
            for w, v in sorted(fig.weeks.items())
        ],
    )


@router.post("/platform-bids", response_model=PlatformBidOut, status_code=201)
async def create_bid(
    body: BidIn, user: CurrentUser = Write, session: AsyncSession = Depends(get_session)
) -> PlatformBidOut:
    bid = await service.create(session, user=user, data=body.model_dump())
    await session.commit()
    return (await _out(session, user, [bid]))[0]


@router.patch("/platform-bids/{bid_id}", response_model=PlatformBidOut)
async def update_bid(
    bid_id: uuid.UUID, body: BidPatch, user: CurrentUser = Write, session: AsyncSession = Depends(get_session)
) -> PlatformBidOut:
    changes = body.model_dump(exclude_unset=True, exclude={"version"})
    for required in ("platform_id", "bid_date", "kind", "title", "rate_type", "currency", "status"):
        if required in changes and changes[required] is None:
            raise ValidationFailed("Missing value", errors=[field_error(required, "Required")])
    bid = await service.update(session, user=user, bid_id=bid_id, version=body.version, changes=changes)
    await session.commit()
    return (await _out(session, user, [bid]))[0]


@router.delete("/platform-bids/{bid_id}", status_code=204)
async def delete_bid(
    bid_id: uuid.UUID, user: CurrentUser = Write, session: AsyncSession = Depends(get_session)
) -> Response:
    await service.delete(session, user=user, bid_id=bid_id)
    await session.commit()
    return Response(status_code=204)


# ---- import (CSV) ----------------------------------------------------------------------------------------------------


class ImportIn(BaseModel):
    csv: str = Field(min_length=1, max_length=5_000_000)
    commit: bool = False  # false: a preview, nothing saved


class PlatformBidImportError(BaseModel):
    line: int
    message: str


class PlatformBidImportOut(BaseModel):
    rows: int
    created: int
    updated: int
    unchanged: int
    errors: list[PlatformBidImportError]
    preview: list[dict[str, Any]]
    committed: bool


@router.post("/platform-bids/import", response_model=PlatformBidImportOut)
async def import_csv(
    body: ImportIn, user: CurrentUser = Write, session: AsyncSession = Depends(get_session)
) -> PlatformBidImportOut:
    """Bids from a CSV file with the form's columns. Rows with errors are skipped; nothing is saved until `commit`."""
    try:
        rows = importer.parse(body.csv)
    except importer.UnreadableImport as e:
        raise ValidationFailed(str(e), errors=[field_error("csv", str(e))]) from e
    r = await service.import_rows(session, user=user, rows=rows, commit=body.commit)
    if body.commit:
        await session.commit()
    return PlatformBidImportOut(
        rows=r.rows,
        created=r.created,
        updated=r.updated,
        unchanged=r.unchanged,
        errors=[PlatformBidImportError(line=line, message=m) for line, m in r.errors[:500]],
        preview=r.preview,
        committed=body.commit,
    )


# ---- tabs of the bids sheet assigned to a platform (Bidding → Bidding Sheets) ------------------------------------


class SheetTabOut(BaseModel):
    tab_name: str
    platform_id: uuid.UUID
    platform_name: str
    last_synced_at: datetime | None
    last_result: str | None


class SheetTabIn(BaseModel):
    tab_name: str = Field(min_length=1, max_length=200)
    platform_id: uuid.UUID | None = None  # None (or Job boards): its rows are job-board applications


async def _tabs_out(session: AsyncSession) -> list[SheetTabOut]:
    names = {p.id: p.name for p in await service.platforms(session)}
    return [
        SheetTabOut(
            tab_name=t.tab_name,
            platform_id=t.platform_id,
            platform_name=names.get(t.platform_id, "?"),
            last_synced_at=t.last_synced_at,
            last_result=t.last_result,
        )
        for t in await service.sheet_tabs(session)
    ]


@router.get("/platform-bids/sheet-tabs", response_model=list[SheetTabOut])
async def list_sheet_tabs(_: CurrentUser = SheetManager, session: AsyncSession = Depends(get_session)) -> Any:
    """The tabs of the bids sheet assigned to a platform. Every other tab holds job-board applications."""
    return await _tabs_out(session)


@router.put("/platform-bids/sheet-tabs", response_model=list[SheetTabOut])
async def assign_sheet_tab(
    body: SheetTabIn,
    user: CurrentUser = SheetManager,
    session: AsyncSession = Depends(get_session),
    cache: Any = Cache,
) -> Any:
    """Assigns a tab to a platform (or back to job boards). The sheet is read again in the background (a large sheet
    takes minutes): the tab's result shows when that read is done."""
    await service.assign_tab(session, user=user, tab_name=body.tab_name, platform_id=body.platform_id)
    await session.commit()
    cache.reread_soon()
    return await _tabs_out(session)
