import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import Select, func, or_, select
from sqlalchemy import delete as sql_delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, NotFound, PreconditionFailed, ValidationFailed, field_error
from app.modules.audit import api as audit
from app.modules.auth.api import CurrentUser
from app.modules.bidding import api as bidding
from app.modules.employees import api as employees
from app.modules.platform_bids import importer
from app.modules.platform_bids.models import JOB_BOARDS, BidPlatform, BidSheetTab, PlatformBid, PlatformBidEvent
from app.modules.projects import api as projects
from app.modules.rbac.api import Scope

WRITE = "platform_bids.write"
BID_FIELDS = (
    "platform_id",
    "account",
    "bid_date",
    "kind",
    "title",
    "url",
    "client",
    "rate_type",
    "amount",
    "currency",
    "connects",
    "status",
    "project_id",
    "notes",
)
ROW_FIELDS = (
    "bid_date",
    "kind",
    "title",
    "url",
    "client",
    "rate_type",
    "amount",
    "currency",
    "connects",
    "status",
    "account",
    "notes",
)
# How far a bid got. The endings (declined, withdrawn, no response) keep the furthest stage it reached before.
STAGES = ("submitted", "viewed", "replied", "interview", "offer", "hired")
RANK = {s: i for i, s in enumerate(STAGES)}
FROM_SHEET = "This bid comes from the bids sheet: change it there"
# A tab just assigned to a platform: its bids come in with the next read of the sheet (a large one takes minutes).
WAITING = "Waiting for the next read of the bids sheet…"


# ---- platforms ------------------------------------------------------------------------------------------------------

# (name, kind, website, uses Connects): the starting list; administrators edit it under Settings → Bid Platforms.
DEFAULT_PLATFORMS = (
    ("Upwork", "freelance", "https://www.upwork.com", True),
    ("Toptal", "freelance", "https://www.toptal.com", False),
    ("micro1", "ai_training", "https://www.micro1.ai", False),
    ("Outlier", "ai_training", "https://outlier.ai", False),
    ("Mercor", "ai_training", "https://mercor.com", False),
    ("Alignerr", "ai_training", "https://www.alignerr.com", False),
    ("DataAnnotation", "ai_training", "https://www.dataannotation.tech", False),
    ("LinkedIn", "job_board", "https://www.linkedin.com", False),
    ("Other", "other", None, False),
)


async def seed(session: AsyncSession) -> int:
    """The "Job boards" platform, always; and the starting platforms once, when there are no others (so ones an
    administrator removed stay removed)."""
    added = 0
    if await job_boards(session, required=False) is None:
        session.add(BidPlatform(name="Job boards", system_key=JOB_BOARDS, kind="job_board", position=0))
        added += 1
    others = await session.execute(select(BidPlatform.id).where(BidPlatform.system_key.is_(None)).limit(1))
    if others.first() is None:
        for i, (name, kind, website, connects) in enumerate(DEFAULT_PLATFORMS):
            p = BidPlatform(name=name, kind=kind, website=website, uses_connects=connects, position=(i + 1) * 10)
            session.add(p)
            added += 1
    await session.flush()
    return added


async def job_boards(session: AsyncSession, *, required: bool = True) -> BidPlatform | None:
    """The platform the bids sheet's job-board applications are shown under."""
    p = (await session.execute(select(BidPlatform).where(BidPlatform.system_key == JOB_BOARDS))).scalars().first()
    if p is None and required:
        raise NotFound("The Job boards platform is missing: run the seed")
    return p


def default_kind(platform: BidPlatform) -> str:
    """A bid's type when none is given: a proposal on a freelance site, an application everywhere else."""
    return "proposal" if platform.kind == "freelance" else "application"


async def platforms(session: AsyncSession, *, active_only: bool = False) -> list[BidPlatform]:
    stmt = select(BidPlatform).order_by(BidPlatform.position, func.lower(BidPlatform.name))
    if active_only:
        stmt = stmt.where(BidPlatform.is_active.is_(True))
    return list((await session.execute(stmt)).scalars())


async def get_platform(session: AsyncSession, platform_id: uuid.UUID) -> BidPlatform:
    p = await session.get(BidPlatform, platform_id)
    if p is None:
        raise NotFound("Platform not found")
    return p


async def _name_taken(session: AsyncSession, name: str, except_id: uuid.UUID | None = None) -> bool:
    stmt = select(BidPlatform.id).where(func.lower(BidPlatform.name) == name.strip().lower())
    if except_id:
        stmt = stmt.where(BidPlatform.id != except_id)
    return (await session.execute(stmt)).first() is not None


async def create_platform(session: AsyncSession, *, actor_id: uuid.UUID, data: dict[str, Any]) -> BidPlatform:
    if await _name_taken(session, data["name"]):
        raise ValidationFailed("Name taken", errors=[field_error("name", "There is already a platform with this name")])
    p = BidPlatform(**data, created_by=actor_id, updated_by=actor_id)
    session.add(p)
    await session.flush()
    await audit.record(
        session, actor_id=actor_id, action="create", entity_type="bid_platform", entity_id=p.id, after=data
    )
    return p


async def update_platform(
    session: AsyncSession, *, actor_id: uuid.UUID, platform_id: uuid.UUID, version: int, changes: dict[str, Any]
) -> BidPlatform:
    p = await get_platform(session, platform_id)
    if p.version != version:
        raise PreconditionFailed()
    if p.system_key and changes.get("is_active") is False:
        raise ValidationFailed("Always on", errors=[field_error("is_active", "The bids sheet's job boards stay on")])
    if "name" in changes and await _name_taken(session, changes["name"], p.id):
        raise ValidationFailed("Name taken", errors=[field_error("name", "There is already a platform with this name")])
    before = {k: getattr(p, k) for k in changes}
    for k, v in changes.items():
        setattr(p, k, v)
    p.version += 1
    p.updated_by = actor_id
    await audit.record(
        session,
        actor_id=actor_id,
        action="update",
        entity_type="bid_platform",
        entity_id=p.id,
        before=before,
        after=changes,
    )
    return p


# ---- who may change what ---------------------------------------------------------------------------------------------


async def own_employee_id(session: AsyncSession, user: CurrentUser) -> uuid.UUID | None:
    e = await employees.for_user(session, user.id)
    return e.id if e else None


def may_record_for_others(user: CurrentUser) -> bool:
    return user.scope_for(WRITE) == Scope.ALL


async def can_edit(session: AsyncSession, user: CurrentUser, bid: PlatformBid, own: uuid.UUID | None = None) -> bool:
    if bid.source == "sheet" or not user.can(WRITE):
        return False
    if may_record_for_others(user):
        return True
    own = own if own is not None else await own_employee_id(session, user)
    return own is not None and bid.employee_id == own


async def _bidder(session: AsyncSession, user: CurrentUser, employee_id: uuid.UUID | None) -> uuid.UUID:
    """Whose bid this is: their own, or (for those who record everyone's) the person named."""
    own = await own_employee_id(session, user)
    if employee_id is None or employee_id == own:
        if own is None:
            raise ValidationFailed(
                "Choose whose bid this is",
                errors=[field_error("employee_id", "Your sign-in isn't linked to an employee record")],
            )
        return own
    if not may_record_for_others(user):
        raise Forbidden("You can only record your own bids")
    await employees.get(session, employee_id)
    return employee_id


# ---- bids ------------------------------------------------------------------------------------------------------------


@dataclass
class Filters:
    platform_id: uuid.UUID | None = None
    employee_id: uuid.UUID | None = None
    status: str | None = None
    kind: str | None = None
    q: str | None = None
    date_from: date | None = None
    date_to: date | None = None


def _filtered(stmt: Select[Any], f: Filters) -> Select[Any]:
    if f.platform_id:
        stmt = stmt.where(PlatformBid.platform_id == f.platform_id)
    if f.employee_id:
        stmt = stmt.where(PlatformBid.employee_id == f.employee_id)
    if f.status:
        stmt = stmt.where(PlatformBid.status == f.status)
    if f.kind:
        stmt = stmt.where(PlatformBid.kind == f.kind)
    if f.date_from:
        stmt = stmt.where(PlatformBid.bid_date >= f.date_from)
    if f.date_to:
        stmt = stmt.where(PlatformBid.bid_date <= f.date_to)
    if f.q:
        like = f"%{f.q.strip()}%"
        stmt = stmt.where(
            or_(
                PlatformBid.title.ilike(like),
                PlatformBid.client.ilike(like),
                PlatformBid.account.ilike(like),
                PlatformBid.notes.ilike(like),
            )
        )
    return stmt


async def matching(session: AsyncSession, f: Filters) -> list[PlatformBid]:
    stmt = _filtered(select(PlatformBid), f).order_by(PlatformBid.bid_date.desc(), PlatformBid.created_at.desc())
    return list((await session.execute(stmt)).scalars())


async def get(session: AsyncSession, bid_id: uuid.UUID) -> PlatformBid:
    bid = await session.get(PlatformBid, bid_id)
    if bid is None:
        raise NotFound("Bid not found")
    return bid


async def _check(session: AsyncSession, data: dict[str, Any], *, new: bool) -> None:
    if "platform_id" in data:
        platform = await session.get(BidPlatform, data["platform_id"])
        if platform is None or (new and not platform.is_active):
            raise ValidationFailed("Unknown platform", errors=[field_error("platform_id", "Choose a platform")])
        if not platform.uses_connects:
            data["connects"] = None
    if data.get("project_id"):
        await projects.get(session, data["project_id"])
    if data.get("currency"):
        data["currency"] = data["currency"].upper()
    if data.get("bid_date") and data["bid_date"] > datetime.now(UTC).date() + timedelta(days=1):
        raise ValidationFailed("Date in the future", errors=[field_error("bid_date", "A bid can't be in the future")])


def _event(session: AsyncSession, bid: PlatformBid, actor_id: uuid.UUID | None) -> None:
    session.add(PlatformBidEvent(bid_id=bid.id, status=bid.status, at=datetime.now(UTC), actor_id=actor_id))


async def create(session: AsyncSession, *, user: CurrentUser, data: dict[str, Any]) -> PlatformBid:
    employee_id = await _bidder(session, user, data.pop("employee_id", None))
    await _check(session, data, new=True)
    bid = PlatformBid(**data, employee_id=employee_id, source="app", created_by=user.id, updated_by=user.id)
    bid.status_at = datetime.now(UTC)
    session.add(bid)
    await session.flush()
    _event(session, bid, user.id)
    await audit.record(
        session, actor_id=user.id, action="create", entity_type="platform_bid", entity_id=bid.id, after=_snapshot(bid)
    )
    return bid


def _snapshot(bid: PlatformBid) -> dict[str, Any]:
    return {k: getattr(bid, k) for k in (*BID_FIELDS, "employee_id")}


async def update(
    session: AsyncSession, *, user: CurrentUser, bid_id: uuid.UUID, version: int, changes: dict[str, Any]
) -> PlatformBid:
    bid = await get(session, bid_id)
    if bid.source == "sheet":
        raise Forbidden(FROM_SHEET)
    if not await can_edit(session, user, bid):
        raise Forbidden("You can only change your own bids")
    if bid.version != version:
        raise PreconditionFailed()
    if "employee_id" in changes:
        changes["employee_id"] = await _bidder(session, user, changes["employee_id"])
    if "platform_id" not in changes:
        platform = await session.get(BidPlatform, bid.platform_id)
        if platform is not None and not platform.uses_connects:
            changes["connects"] = None
    await _check(session, changes, new=False)
    before = _snapshot(bid)
    old_status = bid.status
    for k, v in changes.items():
        setattr(bid, k, v)
    if bid.status != old_status:
        bid.status_at = datetime.now(UTC)
        _event(session, bid, user.id)
    bid.version += 1
    bid.updated_by = user.id
    old, new = audit.diff(before, _snapshot(bid))
    await audit.record(
        session, actor_id=user.id, action="update", entity_type="platform_bid", entity_id=bid.id, before=old, after=new
    )
    return bid


async def delete(session: AsyncSession, *, user: CurrentUser, bid_id: uuid.UUID) -> None:
    bid = await get(session, bid_id)
    if bid.source == "sheet":
        raise Forbidden(FROM_SHEET)
    if not await can_edit(session, user, bid):
        raise Forbidden("You can only delete your own bids")
    await audit.record(
        session, actor_id=user.id, action="delete", entity_type="platform_bid", entity_id=bid.id, before=_snapshot(bid)
    )
    await session.delete(bid)


# ---- import (CSV) ----------------------------------------------------------------------------------------------------


@dataclass
class ImportResult:
    rows: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    errors: list[tuple[int, str]] = field(default_factory=list)  # (line, message)
    preview: list[dict[str, Any]] = field(default_factory=list)  # the rows as they would be saved


def _match_key(data: dict[str, Any]) -> tuple[str, ...]:
    """The same bid: the same job link, or without one, the same job title on the same date."""
    if data.get("url"):
        return ("url", str(data["url"]).strip())
    return ("title", str(data["title"]).strip().lower(), str(data["bid_date"]))


async def import_rows(
    session: AsyncSession, *, user: CurrentUser, rows: list[importer.Row], commit: bool
) -> ImportResult:
    """Adds the rows, or updates the bid each one already is (the same person and platform, and _match_key). Bids
    from the bids sheet are left alone. With `commit` false, nothing is saved: the result is a preview."""
    out = ImportResult(rows=len(rows))
    own = await own_employee_id(session, user)
    others = may_record_for_others(user)
    by_name = {p.name.lower(): p for p in await platforms(session)}
    people: dict[str, uuid.UUID] = {}
    if others:
        everyone = await session.execute(select(employees.Employee.id, employees.Employee.full_name))
        people = {name.strip().lower(): eid for eid, name in everyone.all()}

    for row in rows:
        v = row.values
        errors = list(row.errors)
        platform = by_name.get((v.get("platform") or "").lower())
        if v.get("platform") and platform is None:
            errors.append(
                f"Platform '{v['platform']}' isn't in the list. Choose one of: "
                + ", ".join(p.name for p in by_name.values() if p.is_active)
            )
        employee_id = own
        if v.get("person") and others:
            employee_id = people.get(v["person"].lower())
            if employee_id is None:
                errors.append(f"Person '{v['person']}' isn't an employee")
        if employee_id is None:
            errors.append("Your sign-in isn't linked to an employee record")
        if errors:
            out.errors += [(row.line, e) for e in errors]
            continue
        assert platform is not None and employee_id is not None
        data = {k: v[k] for k in ROW_FIELDS}
        data["kind"] = data["kind"] or default_kind(platform)
        if not platform.uses_connects:
            data["connects"] = None
        data["platform_id"] = platform.id
        existing = await _existing(session, employee_id, platform.id, data)
        action = "create"
        if existing is None:
            out.created += 1
            if commit:
                bid = PlatformBid(**data, employee_id=employee_id, source="app", created_by=user.id, updated_by=user.id)
                bid.status_at = datetime.now(UTC)
                session.add(bid)
                await session.flush()
                _event(session, bid, user.id)
        else:
            changes = {k: val for k, val in data.items() if getattr(existing, k) != val and val is not None}
            if not changes:
                out.unchanged += 1
                action = "unchanged"
            else:
                out.updated += 1
                action = "update"
                if commit:
                    _apply(session, existing, changes, user.id)
                    existing.updated_by = user.id
        if len(out.preview) < 200:
            out.preview.append(
                {**data, "platform_name": platform.name, "employee_id": employee_id, "action": action, "line": row.line}
            )
    if commit and (out.created or out.updated):
        await audit.record(
            session,
            actor_id=user.id,
            action="import",
            entity_type="platform_bid",
            after={"created": out.created, "updated": out.updated},
        )
    return out


def _apply(session: AsyncSession, bid: PlatformBid, changes: dict[str, Any], actor_id: uuid.UUID | None) -> None:
    old_status = bid.status
    for k, val in changes.items():
        setattr(bid, k, val)
    if bid.status != old_status:
        bid.status_at = datetime.now(UTC)
        _event(session, bid, actor_id)
    bid.version += 1


async def _existing(
    session: AsyncSession, employee_id: uuid.UUID, platform_id: uuid.UUID, data: dict[str, Any]
) -> PlatformBid | None:
    stmt = select(PlatformBid).where(
        PlatformBid.employee_id == employee_id, PlatformBid.platform_id == platform_id, PlatformBid.source == "app"
    )
    if data.get("url"):
        stmt = stmt.where(PlatformBid.url == data["url"])
    else:
        stmt = stmt.where(
            func.lower(PlatformBid.title) == data["title"].lower(), PlatformBid.bid_date == data["bid_date"]
        )
    return (await session.execute(stmt.limit(1))).scalars().first()


# ---- tabs of the bids sheet assigned to a platform ------------------------------------------------------------------


async def tab_owners(session: AsyncSession) -> dict[str, uuid.UUID]:
    """Tab key -> employee: whoever has the tab name as a bidding profile name (the same rule as job-board tabs)."""
    return {
        bidding.name_key(n): e.id for e, names in await employees.bidding_profiles(session) for n in names if n.strip()
    }


async def sheet_tabs(session: AsyncSession) -> list[BidSheetTab]:
    return list((await session.execute(select(BidSheetTab).order_by(func.lower(BidSheetTab.tab_name)))).scalars())


async def assign_tab(
    session: AsyncSession, *, user: CurrentUser, tab_name: str, platform_id: uuid.UUID | None
) -> BidSheetTab | None:
    """Assigns a tab to a platform, or (None) back to job boards. Its bids, if any, go: the next read of the sheet
    brings them in again under the tab's new platform."""
    key = bidding.name_key(tab_name)
    if not key:
        raise ValidationFailed("No tab", errors=[field_error("tab_name", "Name the tab")])
    current = (await session.execute(select(BidSheetTab).where(BidSheetTab.tab_key == key))).scalars().first()
    if platform_id is not None:
        platform = await get_platform(session, platform_id)
        if platform.system_key == JOB_BOARDS:
            platform_id = None  # job boards: the tab's rows are job-board applications again
    if current is not None and (platform_id is None or current.platform_id != platform_id):
        await session.execute(
            sql_delete(PlatformBid).where(PlatformBid.source == "sheet", PlatformBid.sheet_tab == key)
        )
    if platform_id is None:
        if current is not None:
            await session.delete(current)
        out = None
    elif current is None:
        out = BidSheetTab(
            tab_key=key, tab_name=tab_name.strip(), platform_id=platform_id, created_by=user.id, last_result=WAITING
        )
        session.add(out)
    else:
        if current.platform_id != platform_id:
            current.last_result, current.last_synced_at = WAITING, None
        current.platform_id, current.tab_name, current.updated_by = platform_id, tab_name.strip(), user.id
        out = current
    await audit.record(
        session,
        actor_id=user.id,
        action="update",
        entity_type="bid_sheet_tab",
        entity_id=key,
        after={"tab": tab_name, "platform_id": platform_id},
    )
    await session.flush()
    return out


@dataclass
class TabSync:
    rows: int = 0
    added: int = 0
    updated: int = 0
    removed: int = 0
    problems: list[tuple[int, str]] = field(default_factory=list)

    def text(self, bids: int) -> str:
        out = (
            f"{bids} bid{'' if bids == 1 else 's'}: {self.added} added, {self.updated} updated, {self.removed} removed"
        )
        if self.problems:
            line, message = self.problems[0]
            n = len(self.problems)
            out += f". {n} row{'' if n == 1 else 's'} with problems, e.g. row {line}: {message}"
        return out[:500]


async def sync_tabs(session: AsyncSession, tabs: list[bidding.BidTab]) -> set[str]:
    """Brings the bids of every tab assigned to a platform up to date with the sheet (the sheet wins: rows gone from
    it are removed here too). Returns the keys of all assigned tabs, which aren't job-board applications."""
    assigned = {t.tab_key: t for t in await sheet_tabs(session)}
    if not assigned:
        return set()
    owners = await tab_owners(session)
    by_id = {p.id: p for p in await platforms(session)}
    now = datetime.now(UTC)
    present: set[str] = set()
    for tab in tabs:
        key = bidding.name_key(tab.name)
        setting = assigned.get(key)
        if setting is None:
            continue
        present.add(key)
        setting.tab_name = tab.name
        setting.last_synced_at = now
        owner = owners.get(key)
        platform = by_id.get(setting.platform_id)
        if owner is None or platform is None:
            setting.last_result = "Nobody has this tab as a bidding profile name yet, so its bids aren't read"
            continue
        try:
            rows = importer.parse_tab(tab.header, tab.rows, platform.name)
        except importer.UnreadableImport as e:
            setting.last_result = str(e)[:500]
            continue
        result, bids = await _sync_tab(session, key, owner, platform, rows)
        setting.last_result = result.text(bids)
    for key, setting in assigned.items():
        if key not in present:
            setting.last_result = "This tab isn't in the bids sheet any more"
    await session.flush()
    return set(assigned)


async def _sync_tab(
    session: AsyncSession, key: str, owner: uuid.UUID, platform: BidPlatform, rows: list[importer.Row]
) -> tuple[TabSync, int]:
    existing: dict[tuple[str, ...], PlatformBid] = {}
    for bid in (
        await session.execute(select(PlatformBid).where(PlatformBid.source == "sheet", PlatformBid.sheet_tab == key))
    ).scalars():
        existing.setdefault(_match_key({"url": bid.url, "title": bid.title, "bid_date": bid.bid_date}), bid)
    out = TabSync(rows=len(rows))
    kept: set[uuid.UUID] = set()
    for row in rows:
        if row.errors:
            out.problems += [(row.line, e) for e in row.errors]
            continue
        data: dict[str, Any] = {k: row.values[k] for k in ROW_FIELDS}
        data["kind"] = data["kind"] or default_kind(platform)
        if not platform.uses_connects:
            data["connects"] = None
        data["platform_id"], data["employee_id"] = platform.id, owner
        match = existing.get(_match_key(data))
        if match is not None and match.id in kept:
            out.problems.append((row.line, "The same job is on an earlier row"))
            continue
        if match is None:
            match = PlatformBid(**data, source="sheet", sheet_tab=key)
            match.status_at = datetime.now(UTC)
            session.add(match)
            await session.flush()
            _event(session, match, None)
            existing[_match_key(data)] = match
            out.added += 1
        else:
            changes = {k: v for k, v in data.items() if getattr(match, k) != v}
            if changes:
                _apply(session, match, changes, None)
                out.updated += 1
        kept.add(match.id)
    for gone in existing.values():
        if gone.id not in kept:
            await session.delete(gone)
            out.removed += 1
    return out, len(kept)


# ---- the bids sheet's job-board applications ------------------------------------------------------------------------


@dataclass
class JobBoardBid:
    """A job-board application from the bids sheet, shown next to the platform bids. Read-only."""

    id: str
    employee_id: uuid.UUID | None
    tab: str
    bid_date: date | None
    title: str
    url: str
    company: str
    location: str
    salary: str
    resume: str
    score: float | None
    duplicate: bool
    in_job_list: bool


def job_board_bids(
    snap: bidding.Snapshot, owners: dict[str, uuid.UUID], f: Filters, visible: set[uuid.UUID] | None
) -> list[JobBoardBid]:
    """The sheet's job-board applications that pass the filters. `visible`: the people whose ones may be seen (the
    bidding.read scope), None for everyone. Their status isn't tracked: they count as submitted applications."""
    if f.status not in (None, "submitted") or f.kind not in (None, "application"):
        return []
    q = (f.q or "").strip().lower()
    out = []
    for b in snap.bids:
        owner = owners.get(b.tab_key)
        if visible is not None and (owner is None or owner not in visible):
            continue
        if f.employee_id and owner != f.employee_id:
            continue
        if f.date_from and (b.date is None or b.date < f.date_from):
            continue
        if f.date_to and (b.date is None or b.date > f.date_to):
            continue
        if q and q not in b.title.lower() and q not in b.company.lower():
            continue
        out.append(
            JobBoardBid(
                id=f"sheet:{b.tab_key}:{b.row}",
                employee_id=owner,
                tab=b.tab,
                bid_date=b.date,
                title=b.title,
                url=b.link,
                company=b.company,
                location=b.location,
                salary=b.salary,
                resume=b.resume,
                score=b.score,
                duplicate=b.duplicate,
                in_job_list=b.job is not None,
            )
        )
    return out


# ---- figures ---------------------------------------------------------------------------------------------------------


@dataclass
class Funnel:
    bids: int = 0
    tracked: int = 0  # bids whose status is followed (all but the sheet's job-board applications): the rates' base
    viewed: int = 0
    replied: int = 0
    interview: int = 0
    offer: int = 0
    hired: int = 0
    open: int = 0  # still waiting: not hired, declined, withdrawn or without response
    connects: int = 0
    won: dict[str, Decimal] = field(default_factory=lambda: defaultdict(Decimal))  # hired bids' amounts, by currency

    def add(self, bid: Any, reached: int) -> None:
        self.bids += 1
        self.tracked += 1
        self.viewed += reached >= RANK["viewed"]
        self.replied += reached >= RANK["replied"]
        self.interview += reached >= RANK["interview"]
        self.offer += reached >= RANK["offer"]
        self.hired += bid.status == "hired"
        self.open += bid.status in ("submitted", "viewed", "replied", "interview", "offer")
        self.connects += bid.connects or 0
        if bid.status == "hired" and bid.amount is not None:
            self.won[bid.currency] += bid.amount

    def add_untracked(self) -> None:
        self.bids += 1


@dataclass
class Figures:
    total: Funnel
    by_platform: dict[uuid.UUID, Funnel]
    by_person: dict[uuid.UUID, Funnel]
    weeks: dict[date, Funnel]


async def stats(
    session: AsyncSession, f: Filters, job_board: Iterable[JobBoardBid] = (), job_board_id: uuid.UUID | None = None
) -> Figures:
    columns: Select[Any] = cast(
        Select[Any],
        select(
            PlatformBid.id,
            PlatformBid.employee_id,
            PlatformBid.platform_id,
            PlatformBid.bid_date,
            PlatformBid.status,
            PlatformBid.connects,
            PlatformBid.amount,
            PlatformBid.currency,
        ),
    )
    rows = (await session.execute(_filtered(columns, f))).all()
    reached: dict[uuid.UUID, int] = {r.id: RANK.get(r.status, 0) for r in rows}
    ids = list(reached)
    for i in range(0, len(ids), 5000):
        chunk = ids[i : i + 5000]
        events = await session.execute(
            select(PlatformBidEvent.bid_id, PlatformBidEvent.status).where(PlatformBidEvent.bid_id.in_(chunk))
        )
        for bid_id, status in events.all():
            reached[bid_id] = max(reached[bid_id], RANK.get(status, 0))

    fig = Figures(Funnel(), defaultdict(Funnel), defaultdict(Funnel), defaultdict(Funnel))
    for r in rows:
        stage = reached[r.id]
        fig.total.add(r, stage)
        fig.by_platform[r.platform_id].add(r, stage)
        fig.by_person[r.employee_id].add(r, stage)
        fig.weeks[r.bid_date - timedelta(days=r.bid_date.weekday())].add(r, stage)
    for b in job_board:
        fig.total.add_untracked()
        if job_board_id is not None:
            fig.by_platform[job_board_id].add_untracked()
        if b.employee_id is not None:
            fig.by_person[b.employee_id].add_untracked()
        if b.bid_date is not None:
            fig.weeks[b.bid_date - timedelta(days=b.bid_date.weekday())].add_untracked()
    return fig


@dataclass
class HiredBid:
    id: uuid.UUID
    employee_id: uuid.UUID
    platform: str
    title: str
    client: str | None
    project_id: uuid.UUID | None
    bid_date: date
    hired_on: date


async def hired_between(session: AsyncSession, date_from: date, date_to: date) -> list[HiredBid]:
    """Bids that are Hired now and were marked so between the two dates: work that should bring income."""
    rows = await session.execute(
        select(PlatformBid, BidPlatform.name)
        .join(BidPlatform, BidPlatform.id == PlatformBid.platform_id)
        .where(PlatformBid.status == "hired")
    )
    out = []
    for bid, platform in rows.all():
        hired_on = bid.status_at.date()
        if date_from <= hired_on <= date_to:
            out.append(
                HiredBid(
                    bid.id, bid.employee_id, platform, bid.title, bid.client, bid.project_id, bid.bid_date, hired_on
                )
            )
    return out


@dataclass
class OpenBid:
    """A bid still in play at the interview or offer stage: possible new work (reporting/forecast.py)."""

    id: uuid.UUID
    platform: str
    title: str
    client: str | None
    status: str  # interview | offer
    rate_type: str
    amount: Decimal | None
    currency: str
    status_on: date


@dataclass
class Pipeline:
    bids: list[OpenBid]
    hire_rate: dict[str, Decimal | None]  # of the bids that reached interview / offer in the last year, the share hired
    basis: dict[str, int]  # how many bids each rate rests on


async def pipeline(session: AsyncSession, today: date, *, stale_days: int = 60) -> Pipeline:
    """Bids now at interview or offer (moved there within `stale_days`: older ones have gone quiet), and how often
    such bids were hired over the last year."""
    since = today - timedelta(days=stale_days)
    rows = await session.execute(
        select(PlatformBid, BidPlatform.name)
        .join(BidPlatform, BidPlatform.id == PlatformBid.platform_id)
        .where(PlatformBid.status.in_(("interview", "offer")))
    )
    bids = [
        OpenBid(
            b.id,
            name,
            b.title,
            b.client,
            b.status,
            b.rate_type,
            b.amount,
            b.currency,
            b.status_at.astimezone(UTC).date(),
        )
        for b, name in rows.all()
        if b.status_at.astimezone(UTC).date() >= since
    ]
    year = (await stats(session, Filters(date_from=today - timedelta(days=365), date_to=today))).total
    rate = {
        "interview": (Decimal(year.hired) / year.interview).quantize(Decimal("0.01")) if year.interview else None,
        "offer": (Decimal(year.hired) / year.offer).quantize(Decimal("0.01")) if year.offer else None,
    }
    return Pipeline(bids, rate, {"interview": year.interview, "offer": year.offer})
