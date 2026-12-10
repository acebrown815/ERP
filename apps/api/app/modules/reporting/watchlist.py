"""Watchlist (Reports → Watchlist): employees, customers and projects that left their usual pattern, persistently
weak performers, and sudden incidents.

Everything is measured up to today, against the subject's own history, so a small customer isn't flagged for being
small: "now" is the last WINDOW_DAYS days, "usual" the average of the USUAL_WINDOWS windows of the same length before
it, and only subjects that were active in at least MIN_ACTIVE of those are judged. Customers who haven't paid for
INACTIVE_DAYS are no longer watched: they are gone, not an alert. Salary is only calculated per salary period, so the
salary checks use the last finished periods.

The detectors are plain functions over numbers, tested on their own (tests/test_watchlist.py); the endpoint only
gathers the numbers.
"""

import itertools
import statistics
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.core.errors import Forbidden, NotFound, ValidationFailed, field_error
from app.modules.accounting import api as accounting
from app.modules.attribution import api as attribution
from app.modules.auth.api import CurrentUser, require, require_any
from app.modules.categories import api as categories
from app.modules.employees import api as employees
from app.modules.payments import api as payments
from app.modules.projects import api as projects
from app.modules.rbac.api import Scope
from app.modules.reporting import findings, targets
from app.modules.reporting import income as income_checks
from app.modules.reporting.models import WatchlistFinding
from app.modules.reporting.periods import ZERO, PeriodCol, recent_periods
from app.modules.salary import api as salary
from app.modules.settings import api as settings
from app.modules.work_reports import api as work_reports

router = APIRouter(tags=["reports"])

WINDOW_DAYS = 30  # "now": the last 30 days, up to today
USUAL_WINDOWS = 6  # the windows before it that make up "usual" (six months)
MIN_ACTIVE = 3  # windows with activity before someone has a usual level at all
DROP_RATIO = Decimal("0.5")  # now below half of usual is a drop
SURGE_RATIO = Decimal("2.5")  # now above two and a half times usual is unusually high
QUIET_WINDOWS = 3  # no revenue for this many windows (90 days)
INACTIVE_DAYS = 90  # customers silent this long are no longer watched
LOW_PERIODS = 3  # finished salary periods for the salary checks
SALARY_HEAVY_PCT = Decimal(50)  # salary earned above this share of net revenue
EXPENSE_HEAVY_PCT = Decimal(50)  # expenses above this share of the revenue they bring in
TEAM_LOW_RATIO = Decimal("0.25")  # net revenue below a quarter of the team median
OVERDUE_FACTOR = 2  # no payment for twice the usual gap between payments
OVERDUE_MIN_DAYS = 30
SPIKE_FACTOR = 3  # a payment over three times the party's usual one
COST_JUMP_FACTOR = 2  # a cost category at twice its usual level

Severity = Literal["high", "medium", "low"]
Kind = Literal["employee", "customer", "project", "incident", "income", "group"]
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


class Flag(BaseModel):
    kind: Kind
    severity: Severity
    code: str  # stopped, dropped, surged, ... (stable, for filters and tests)
    subject_id: uuid.UUID | None
    subject: str
    title: str
    detail: str
    usual: Decimal | None = None
    now: Decimal | None = None
    href: str
    evidence: list[str] = []  # what it rests on, e.g. lines of weekly reports (income.py)
    employee_id: uuid.UUID | None = None  # whose work it is about, for possible unrecorded income (income.py)
    # Remembered (reporting/findings.py): what someone did about it, and since when.
    finding_id: uuid.UUID | None = None
    state: str = "open"  # open, seen, snoozed
    first_seen: date | None = None
    snoozed_until: date | None = None
    note: str | None = None
    acted_by: str | None = None
    acted_at: datetime | None = None
    earlier: int = 0  # times it was flagged and went away before
    explanation: findings.Explanation | None = None  # the AI's reading of it, when asked (explain.py)


class HistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    code: str
    severity: str
    subject_id: uuid.UUID | None
    subject: str
    title: str
    detail: str
    href: str
    first_seen: date
    last_seen: date
    resolved_on: date | None
    status: str
    snoozed_until: date | None
    note: str | None


class ActIn(BaseModel):
    action: findings.Action
    days: int | None = Field(default=None, ge=1, le=365)
    note: str | None = Field(default=None, max_length=2000)


class PatternOut(BaseModel):
    """One customer's or project's payment pattern, up to today."""

    subject_id: uuid.UUID
    name: str
    payments: int  # days with a payment
    first_payment: date
    last_payment: date
    usual_gap_days: int | None  # median days between payments, all history
    recent_gap_days: int | None  # median of the last RECENT gaps
    usual_amount: Decimal | None  # median payment, before the last RECENT ones
    recent_amount: Decimal | None  # median of the last RECENT payments
    last_90: Decimal  # received in the last 90 days
    previous_90: Decimal  # and in the 90 days before
    change_pct: Decimal | None
    next_expected: date | None  # last payment + usual gap
    days_late: int
    status: str  # steady, new, late, slowing, dropping, smaller, small_payment, larger, faster; projects: lapsed
    href: str


class WatchlistOut(BaseModel):
    base_currency: str
    as_of: date
    now_from: date  # "now": the last WINDOW_DAYS days
    now_to: date
    usual_from: date  # "usual": the windows before it
    usual_to: date
    window_days: int
    flags: list[Flag]
    customers: list[PatternOut]  # every customer paid within INACTIVE_DAYS
    projects: list[PatternOut]  # every active project with payments


# ---- detectors: numbers in, a verdict out ---------------------------------------------------------


@dataclass
class Change:
    code: Literal["stopped", "dropped", "surged"]
    usual: Decimal
    now: Decimal


def usual_level(history: list[Decimal]) -> Decimal | None:
    """The average of `history`, once there are at least MIN_ACTIVE windows with something in them."""
    if not history or sum(1 for v in history if v > 0) < MIN_ACTIVE:
        return None
    return sum(history, ZERO) / len(history)


def change(history: list[Decimal], now: Decimal, *, floor: Decimal, surges: bool = False) -> Change | None:
    """Whether `now` stopped, fell well below or (with `surges`) rose far above the usual level of `history`.
    `floor` keeps small wobbles out: the difference must be at least that much."""
    usual = usual_level(history)
    if usual is None or abs(usual - now) < floor:
        return None
    if now <= 0:
        return Change("stopped", usual, ZERO)
    if now < usual * DROP_RATIO:
        return Change("dropped", usual, now)
    if surges and now > usual * SURGE_RATIO:
        return Change("surged", usual, now)
    return None


@dataclass
class Overdue:
    usual_gap: int
    days_since: int
    severity: Severity


def overdue(days: list[date], today: date) -> Overdue | None:
    """A regular payer who has gone quiet for longer than usual. `days`: the days they paid on. Silent for more
    than INACTIVE_DAYS: gone, not watched."""
    days = sorted(set(days))
    if len(days) < MIN_ACTIVE:
        return None
    gap = int(statistics.median((b - a).days for a, b in itertools.pairwise(days)))
    since = (today - days[-1]).days
    if since > INACTIVE_DAYS or since <= max(OVERDUE_FACTOR * gap, OVERDUE_MIN_DAYS):
        return None
    return Overdue(gap, since, "high" if since > 3 * max(gap, 1) else "medium")


def spike(previous: list[Decimal], amount: Decimal, *, floor: Decimal) -> Decimal | None:
    """The usual amount, when `amount` is far above it (at least SPIKE_FACTOR times, and by `floor`)."""
    if len(previous) < MIN_ACTIVE:
        return None
    usual = Decimal(statistics.median(previous))
    return usual if amount >= SPIKE_FACTOR * usual and amount - usual >= floor else None


RECENT = 3  # the last payments that are compared with the ones before
GAP_SLOW_RATIO = 2  # recent gaps over twice the usual: paying less often
GAP_FAST_RATIO = Decimal("0.5")  # under half: paying more often
AMOUNT_SMALL_RATIO = Decimal("0.5")  # recent payments under half of the usual ones
AMOUNT_LARGE_RATIO = Decimal("2.5")
SMALL_PAYMENT_RATIO = Decimal("0.4")  # the latest single payment under 40% of their usual one
# Most important first: a pattern's status is its first signal in this order; the tables sort by it.
STATUS_ORDER = ("late", "slowing", "dropping", "smaller", "small_payment", "larger", "faster")
STATUS_RANK = {s: i for i, s in enumerate(("lapsed", *STATUS_ORDER, "new", "steady"))}


@dataclass
class Signal:
    code: str
    severity: Severity
    title: str
    detail: str
    usual: Decimal | None = None
    now: Decimal | None = None


@dataclass
class Pattern:
    payments: int
    first: date
    last: date
    usual_gap: int | None
    recent_gap: int | None
    usual_amount: Decimal | None
    recent_amount: Decimal | None
    last_90: Decimal
    previous_90: Decimal
    change_pct: Decimal | None
    next_expected: date | None
    days_late: int
    signals: list[Signal]

    @property
    def status(self) -> str:
        codes = {s.code for s in self.signals}
        first = next((c for c in STATUS_ORDER if c in codes), None)
        return first or ("new" if self.payments < MIN_ACTIVE else "steady")


def _median(values: list[Any]) -> Any:
    return statistics.median(values) if values else None


def analyse(paid: list[tuple[date, Decimal]], today: date, *, floor: Decimal, base: str, who: str) -> Pattern:
    """Everything about one payer's rhythm and amounts, and what in it is unusual. `paid`: (day, total) per day."""
    paid = sorted(paid)
    days = [d for d, _ in paid]
    amounts = [a for _, a in paid]
    gaps = [(b - a).days for a, b in itertools.pairwise(days)]
    usual_gap = int(_median(gaps)) if gaps else None
    has_history = len(paid) >= RECENT + MIN_ACTIVE  # enough to compare the recent payments with the earlier ones
    recent_gap = int(_median(gaps[-RECENT:])) if has_history else None
    earlier_gap = int(_median(gaps[:-RECENT])) if has_history else None
    recent_amount = Decimal(_median(amounts[-RECENT:])) if has_history else None
    usual_amount = Decimal(_median(amounts[:-RECENT] if has_history else amounts))
    last_90 = sum((a for d, a in paid if (today - d).days < 90), ZERO)
    previous_90 = sum((a for d, a in paid if 90 <= (today - d).days < 180), ZERO)
    change_pct = ((last_90 - previous_90) * 100 / previous_90).quantize(Decimal(1)) if previous_90 else None
    # Two payments make no rhythm: no next date until there are MIN_ACTIVE.
    next_expected = days[-1] + timedelta(days=usual_gap) if usual_gap and len(paid) >= MIN_ACTIVE else None
    days_late = max(0, (today - next_expected).days) if next_expected else 0

    signals: list[Signal] = []
    late = overdue(days, today)
    if late:
        signals.append(
            Signal(
                "late",
                late.severity,
                f"No payment for {late.days_since} days",
                f"{who} usually pays about every {late.usual_gap} days, and last paid {late.days_since} days ago"
                f" ({days[-1].isoformat()}).",
            )
        )
    if recent_gap is not None and earlier_gap:
        if recent_gap > GAP_SLOW_RATIO * earlier_gap and recent_gap - earlier_gap >= 14 and not late:
            signals.append(
                Signal(
                    "slowing",
                    "medium",
                    "Paying less often",
                    f"{who}'s last {RECENT} payments came about every {recent_gap} days; before that, every"
                    f" {earlier_gap}.",
                    Decimal(earlier_gap),
                    Decimal(recent_gap),
                )
            )
        elif recent_gap < GAP_FAST_RATIO * earlier_gap and earlier_gap - recent_gap >= 7:
            signals.append(
                Signal(
                    "faster",
                    "low",
                    "Paying more often",
                    f"{who}'s last {RECENT} payments came about every {recent_gap} days; before that, every"
                    f" {earlier_gap}. Bigger work, or one payment split into several?",
                    Decimal(earlier_gap),
                    Decimal(recent_gap),
                )
            )
    if recent_amount is not None and usual_amount:
        if recent_amount < usual_amount * AMOUNT_SMALL_RATIO and usual_amount - recent_amount >= floor:
            signals.append(
                Signal(
                    "smaller",
                    "medium",
                    "Payments getting smaller",
                    f"{who}'s last {RECENT} payments were about {_money(recent_amount, base)} each; before that,"
                    f" about {_money(usual_amount, base)}.",
                    usual_amount,
                    recent_amount,
                )
            )
        elif recent_amount > usual_amount * AMOUNT_LARGE_RATIO and recent_amount - usual_amount >= floor:
            signals.append(
                Signal(
                    "larger",
                    "low",
                    "Payments getting larger",
                    f"{who}'s last {RECENT} payments were about {_money(recent_amount, base)} each; before that,"
                    f" about {_money(usual_amount, base)}.",
                    usual_amount,
                    recent_amount,
                )
            )
    usual_each = Decimal(_median(amounts[:-1])) if len(amounts) > MIN_ACTIVE else None
    if (
        usual_each
        and not any(sig.code == "smaller" for sig in signals)
        and amounts[-1] < usual_each * SMALL_PAYMENT_RATIO
        and usual_each - amounts[-1] >= floor
    ):
        signals.append(
            Signal(
                "small_payment",
                "low",
                "Last payment smaller than usual",
                f"{who} paid {_money(amounts[-1], base)} on {days[-1].isoformat()}; they usually pay about"
                f" {_money(usual_each, base)}.",
                usual_each.quantize(Decimal("0.01")),
                amounts[-1],
            )
        )
    if previous_90 and last_90 < previous_90 * DROP_RATIO and previous_90 - last_90 >= floor and not late:
        fall = ((1 - last_90 / previous_90) * 100).quantize(Decimal(1))
        signals.append(
            Signal(
                "dropping",
                "medium",
                f"Paid {fall}% less in the last 90 days",
                f"{_money(last_90, base)} in the last 90 days, against {_money(previous_90, base)} in the 90 days"
                " before.",
                previous_90,
                last_90,
            )
        )
    return Pattern(
        payments=len(paid),
        first=days[0],
        last=days[-1],
        usual_gap=usual_gap,
        recent_gap=recent_gap,
        usual_amount=usual_amount.quantize(Decimal("0.01")) if usual_amount is not None else None,
        recent_amount=recent_amount.quantize(Decimal("0.01")) if recent_amount is not None else None,
        last_90=last_90,
        previous_90=previous_90,
        change_pct=change_pct,
        next_expected=next_expected,
        days_late=days_late,
        signals=signals,
    )


def _pattern_out(subject_id: uuid.UUID, name: str, href: str, pat: Pattern) -> PatternOut:
    return PatternOut(
        subject_id=subject_id,
        name=name,
        payments=pat.payments,
        first_payment=pat.first,
        last_payment=pat.last,
        usual_gap_days=pat.usual_gap,
        recent_gap_days=pat.recent_gap,
        usual_amount=pat.usual_amount,
        recent_amount=pat.recent_amount,
        last_90=pat.last_90,
        previous_90=pat.previous_90,
        change_pct=pat.change_pct,
        next_expected=pat.next_expected,
        days_late=pat.days_late,
        status=pat.status,
        href=href,
    )


# ---- the report -----------------------------------------------------------------------------------


@dataclass
class Window:
    start: date
    end: date


def windows(today: date) -> tuple[Window, list[Window]]:
    """Now (the last WINDOW_DAYS days, today included) and the usual windows before it, oldest first."""
    spans = [
        Window(today - timedelta(days=WINDOW_DAYS * (k + 1) - 1), today - timedelta(days=WINDOW_DAYS * k))
        for k in range(USUAL_WINDOWS + 1)
    ]
    return spans[0], list(reversed(spans[1:]))


def _money(v: Decimal, base: str) -> str:
    return f"{v:,.2f} {base}"


@dataclass
class Ctx:
    base: str
    today: date
    now: Window
    usual: list[Window]
    floor: Decimal

    @property
    def usual_span(self) -> str:
        return f"{self.usual[0].start.isoformat()} – {self.usual[-1].end.isoformat()}"


Report = Depends(require("reports.financial"))
# Finance: the company. A department manager: their group (docs/department-managers-plan.md).
ReportOrGroup = Depends(require_any("reports.financial", "salary.read"))


@dataclass
class Group:
    """What a department manager's Watchlist covers: them and their members, the projects those people are
    connected to, and those projects' customers."""

    people: set[uuid.UUID]
    projects: set[uuid.UUID]
    customers: set[uuid.UUID]

    def covers(self, kind: str, subject_id: uuid.UUID | None, employee_id: uuid.UUID | None = None) -> bool:
        if kind == "employee":
            return subject_id in self.people
        if kind == "income":  # who did the work with no money in for it
            return employee_id in self.people
        if kind == "project":
            return subject_id in self.projects
        if kind == "group":  # a group against its target: the manager's own, and those of sub-departments
            return subject_id in self.people
        return subject_id in self.customers  # customers, and incidents about a party


async def group_of(session: AsyncSession, user: CurrentUser) -> Group | None:
    """None for finance (the company); a department manager's group; otherwise refused."""
    if user.can("reports.financial"):
        return None
    me = await employees.for_user(session, user.id)
    if user.restricted or me is None or user.scope_for("salary.read") != Scope.DEPARTMENT:
        raise Forbidden("Requires permission reports.financial")
    return await group_for(session, me.id)


async def group_for(session: AsyncSession, manager_id: uuid.UUID) -> Group:
    """The group of the person with this employee id: them, the people under the departments they manage, the
    projects those people are connected to and those projects' customers."""
    people = {manager_id} | await employees.team_ids(session, manager_id)
    project_ids = await projects.connected_project_ids(session, people)
    return Group(people, project_ids, await projects.customer_ids_for(session, project_ids))


def for_group(out: WatchlistOut, group: Group) -> WatchlistOut:
    return out.model_copy(
        update={
            "flags": [f for f in out.flags if group.covers(f.kind, f.subject_id, f.employee_id)],
            "customers": [c for c in out.customers if c.subject_id in group.customers],
            "projects": [p for p in out.projects if p.subject_id in group.projects],
        }
    )


@router.get("/reports/watchlist", response_model=WatchlistOut)
async def watchlist(user: CurrentUser = ReportOrGroup, session: AsyncSession = Depends(get_session)) -> WatchlistOut:
    """What left its usual pattern up to today, what performs poorly, and what happened suddenly; each finding with
    what someone did about it. Viewing it records today's findings (reporting/findings.py). A department manager:
    what is about their group."""
    group = await group_of(session, user)
    out = await refresh(session)
    await session.commit()
    return for_group(out, group) if group else out


@router.get("/reports/watchlist/history", response_model=list[HistoryOut])
async def watchlist_history(
    subject_id: uuid.UUID | None = None, user: CurrentUser = ReportOrGroup, session: AsyncSession = Depends(get_session)
) -> list[HistoryOut]:
    """Everything the Watchlist has found, including what has gone away; for one subject when given. A department
    manager: their group's."""
    group = await group_of(session, user)
    rows = await findings.history(session, subject_id=subject_id)
    if group:
        rows = [r for r in rows if group.covers(r.kind, r.subject_id, r.employee_id)]
    return [HistoryOut.model_validate(r) for r in rows]


@router.post("/reports/watchlist/findings/{finding_id}", response_model=HistoryOut)
async def act_on_finding(
    finding_id: uuid.UUID,
    body: ActIn,
    user: CurrentUser = ReportOrGroup,
    session: AsyncSession = Depends(get_session),
) -> HistoryOut:
    """Seen (with a note), snoozed for some days, or open again. A department manager: their group's findings."""
    group = await group_of(session, user)
    if group and finding_id not in {f.finding_id for f in for_group(await refresh(session), group).flags}:
        raise NotFound("Finding not found")
    row = await findings.act(
        session,
        finding_id=finding_id,
        action=body.action,
        days=body.days,
        note=body.note,
        actor_id=user.id,
        today=await settings.today(session),
    )
    await session.commit()
    return HistoryOut.model_validate(row)


class NameIn(BaseModel):
    """What a name in weekly reports is: part of a project (it becomes one of the project's other names), or not a
    client at all."""

    project_id: uuid.UUID | None = None
    not_client: bool = False
    note: str | None = Field(default=None, max_length=2000)


class NotClientOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    note: str | None
    created_at: datetime


@router.post("/reports/watchlist/findings/{finding_id}/name", response_model=HistoryOut)
async def resolve_name(
    finding_id: uuid.UUID,
    body: NameIn,
    user: CurrentUser = Report,
    session: AsyncSession = Depends(get_session),
) -> HistoryOut:
    """For "work for someone who isn't a customer here": teach the checks what the name is, and set the finding aside.
    The same name is then never flagged again, for anyone."""
    row = await session.get(WatchlistFinding, finding_id)
    if row is None or row.resolved_on is not None or row.code != "unknown_client":
        raise NotFound("Finding not found, or it isn't about a name in weekly reports")
    name = row.subject.split(" · ", 1)[-1]
    extra = f" {body.note.strip()}" if body.note and body.note.strip() else ""
    if body.project_id is not None:
        project = await projects.add_alias(session, project_id=body.project_id, name=name, actor_id=user.id)
        note = f"Part of project {project.name}.{extra}"
    elif body.not_client:
        await work_reports.add_not_client(session, name=name, note=body.note, actor_id=user.id)
        note = f"Not a client.{extra}"
    else:
        raise ValidationFailed(
            "Choose a project, or say it isn't a client", errors=[field_error("project_id", "Choose a project")]
        )
    acted = await findings.act(
        session,
        finding_id=finding_id,
        action="seen",
        days=None,
        note=note,
        actor_id=user.id,
        today=await settings.today(session),
    )
    await session.commit()
    return HistoryOut.model_validate(acted)


@router.get("/reports/watchlist/not-clients", response_model=list[NotClientOut])
async def list_not_clients(_: CurrentUser = Report, session: AsyncSession = Depends(get_session)) -> list[NotClientOut]:
    """Names in weekly reports someone said aren't clients."""
    return [NotClientOut.model_validate(r) for r in await work_reports.not_clients(session)]


@router.delete("/reports/watchlist/not-clients/{row_id}", status_code=204)
async def delete_not_client(
    row_id: uuid.UUID, user: CurrentUser = Report, session: AsyncSession = Depends(get_session)
) -> None:
    """Flag the name again when it comes up."""
    await work_reports.remove_not_client(session, row_id=row_id, actor_id=user.id)
    await session.commit()


async def refresh(session: AsyncSession) -> WatchlistOut:
    """Work out today's findings and match them with the remembered ones. The caller commits."""
    out = await compute(session)
    current = await findings.sync(session, out.flags, out.as_of)
    people = await lookup.resolve(session, "user", [c.row.acted_by for c in current.values() if c.row.acted_by])
    flags = []
    for f in out.flags:
        c = current.get(findings.finding_key(f.kind, f.code, f.subject_id, f.subject))
        if c is None:  # a less serious duplicate of another finding for the same subject
            continue
        flags.append(
            f.model_copy(
                update={
                    "finding_id": c.row.id,
                    "state": c.row.status,
                    "first_seen": c.row.first_seen,
                    "snoozed_until": c.row.snoozed_until,
                    "note": c.row.note,
                    "acted_by": people.get(c.row.acted_by) if c.row.acted_by else None,
                    "acted_at": c.row.acted_at,
                    "earlier": c.earlier,
                    "explanation": findings.stored(c.row),
                }
            )
        )
    return out.model_copy(update={"flags": flags})


async def compute(session: AsyncSession) -> WatchlistOut:
    """Today's findings and patterns, nothing remembered."""
    base = (await settings.base_currency(session)).code
    today = await settings.today(session)
    now, usual = windows(today)
    ctx = Ctx(base, today, now, usual, await _floor(session, usual))
    customer_flags, customer_patterns = await _customers(session, ctx)
    project_flags, project_patterns = await _projects(session, ctx)
    flags = [
        *await _employees(session, ctx),
        *await _weekly_reports(session, ctx),
        *customer_flags,
        *project_flags,
        *await _incidents(session, ctx),
        *await _income(session, ctx),
        *await _targets(session, ctx),
    ]
    flags.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.kind, f.subject))
    return WatchlistOut(
        base_currency=base,
        as_of=today,
        now_from=now.start,
        now_to=now.end,
        usual_from=usual[0].start,
        usual_to=usual[-1].end,
        window_days=WINDOW_DAYS,
        flags=flags,
        customers=sorted(customer_patterns, key=lambda x: (STATUS_RANK.get(x.status, 9), -x.last_90)),
        projects=sorted(project_patterns, key=lambda x: (STATUS_RANK.get(x.status, 9), -x.last_90)),
    )


async def _floor(session: AsyncSession, usual: list[Window]) -> Decimal:
    """The smallest change worth showing: 2% of a usual 30 days' income, and at least 100."""
    totals = [await accounting.period_totals(session, w.start, w.end) for w in usual]
    avg_income = sum((t.income for t in totals), ZERO) / len(totals)
    return max(Decimal(100), (avg_income * Decimal("0.02")).quantize(Decimal(1)))


def _change_flag(kind: Kind, subject_id: uuid.UUID, name: str, href: str, moved: Change, ctx: Ctx, what: str) -> Flag:
    usual = _money(moved.usual, ctx.base)
    window = f"the last {WINDOW_DAYS} days"
    if moved.code == "stopped":
        title, severity = f"{what.capitalize()} stopped", "high"
        detail = f"No {what} in {window}, against a usual {usual} every {WINDOW_DAYS} days ({ctx.usual_span})."
    elif moved.code == "dropped":
        fall = ((1 - moved.now / moved.usual) * 100).quantize(Decimal(1))
        title, severity = f"{what.capitalize()} down {fall}%", "medium"
        detail = f"{_money(moved.now, ctx.base)} in {window}, against a usual {usual} ({ctx.usual_span})."
    else:
        times = (moved.now / moved.usual).quantize(Decimal("0.1"))
        title, severity = f"{what.capitalize()} unusually high ({times}×)", "low"
        detail = (
            f"{_money(moved.now, ctx.base)} in {window}, against a usual {usual} ({ctx.usual_span})."
            " Worth checking it was recorded against the right person."
        )
    return Flag(
        kind=kind,
        severity=severity,  # type: ignore[arg-type]
        code=moved.code,
        subject_id=subject_id,
        subject=name,
        title=title,
        detail=detail,
        usual=moved.usual.quantize(Decimal("0.01")),
        now=moved.now,
        href=href,
    )


async def _by_window(fetch: Any, wins: list[Window]) -> list[dict[uuid.UUID, Decimal]]:
    return [await fetch(w) for w in wins]


async def _employees(session: AsyncSession, ctx: Ctx) -> list[Flag]:
    wins = [*ctx.usual, ctx.now]
    revenue = await _by_window(lambda w: attribution.employee_totals(session, date_from=w.start, date_to=w.end), wins)
    spent = await _by_window(lambda w: salary.expense_totals(session, date_from=w.start, date_to=w.end), wins)
    balances = await salary.balances(session, None, until=ctx.today)
    people = set(balances) | {e for r in revenue for e in r}
    hires = await employees.hire_ids(session, list(people))
    names = await employees.names(session, list(people))
    periods, _today = await recent_periods(session, LOW_PERIODS + 1)
    recent: list[PeriodCol] = [p for p in periods if not p.in_progress][-LOW_PERIODS:]
    span = f"{recent[0].label} – {recent[-1].label}" if recent else ""
    out: list[Flag] = []
    net_90: dict[uuid.UUID, Decimal] = {}
    for emp in people:
        if emp in hires or (await employees.get(session, emp)).status == "terminated":
            continue
        name = names.get(emp, "?")
        href = f"/employees/{emp}/analysis"

        def flag(
            severity: Severity,
            code: str,
            title: str,
            detail: str,
            name: str = name,
            href: str = href,
            emp: uuid.UUID = emp,
            **kw: Any,
        ) -> Flag:
            return Flag(
                kind="employee",
                severity=severity,
                code=code,
                subject_id=emp,
                subject=name,
                title=title,
                detail=detail,
                href=href,
                **kw,
            )

        gross = [r.get(emp, ZERO) for r in revenue]
        costs = [s.get(emp, ZERO) for s in spent]
        # Revenue: quiet for 90 days, stopped, dropped, or far above their own usual.
        quiet = all(v <= 0 for v in gross[-QUIET_WINDOWS:]) and any(v > 0 for v in gross[:-QUIET_WINDOWS])
        if quiet:
            out.append(
                flag(
                    "high",
                    "no_revenue",
                    f"No revenue for {QUIET_WINDOWS * WINDOW_DAYS} days",
                    f"{name} brought in revenue before, but nothing since"
                    f" {(ctx.today - timedelta(days=QUIET_WINDOWS * WINDOW_DAYS - 1)).isoformat()}.",
                    now=ZERO,
                )
            )
        else:
            moved = change(gross[:-1], gross[-1], floor=ctx.floor, surges=True)
            if moved:
                out.append(_change_flag("employee", emp, name, href, moved, ctx, "revenue"))
        # Expenses tagged to them: far above their usual, or eating most of what they bring in.
        cost_jump = change(costs[:-1], costs[-1], floor=ctx.floor, surges=True)
        if cost_jump and cost_jump.code == "surged":
            out.append(
                flag(
                    "medium",
                    "expenses_surged",
                    "Expenses unusually high",
                    f"{_money(costs[-1], ctx.base)} of expenses tagged to {name}"
                    f" in the last {WINDOW_DAYS} days,"
                    f" against a usual {_money(cost_jump.usual, ctx.base)}.",
                    usual=cost_jump.usual.quantize(Decimal("0.01")),
                    now=costs[-1],
                )
            )
        elif gross[-1] > 0 and costs[-1] >= ctx.floor and costs[-1] * 100 > gross[-1] * EXPENSE_HEAVY_PCT:
            share = (costs[-1] * 100 / gross[-1]).quantize(Decimal(1))
            out.append(
                flag(
                    "medium",
                    "expenses_heavy",
                    f"Expenses are {share}% of their revenue",
                    f"In the last {WINDOW_DAYS} days {name} brought in {_money(gross[-1], ctx.base)}"
                    f" and had {_money(costs[-1], ctx.base)} of expenses tagged to them.",
                    usual=gross[-1],
                    now=costs[-1],
                )
            )
        net_90[emp] = sum(gross[-QUIET_WINDOWS:], ZERO) - sum(costs[-QUIET_WINDOWS:], ZERO)
        # Salary is calculated per salary period: the last finished ones.
        bal = balances.get(emp)
        if bal and recent:
            lines = {line.period.id: line for line in bal.lines}
            net = sum((lines[p.id].revenue for p in recent if p.id in lines), ZERO)
            earned = sum((lines[p.id].calculated for p in recent if p.id in lines), ZERO)
            if earned > 0 and net <= 0:
                out.append(
                    flag(
                        "high",
                        "salary_without_revenue",
                        "Salary with no net revenue",
                        f"{name} earned {_money(earned, ctx.base)} of salary in {span} with no net revenue behind it.",
                        now=net,
                    )
                )
            elif net > 0 and earned * 100 > net * SALARY_HEAVY_PCT:
                share = (earned * 100 / net).quantize(Decimal(1))
                out.append(
                    flag(
                        "medium",
                        "salary_heavy",
                        f"Salary is {share}% of their revenue",
                        f"In {span}, {name} earned {_money(earned, ctx.base)} of salary"
                        f" on {_money(net, ctx.base)} of net revenue, leaving the company little.",
                        usual=net,
                        now=earned,
                    )
                )
    # Far below colleagues over the same 90 days: only meaningful with a few people bringing in revenue.
    producing = [v for v in net_90.values() if v > 0]
    if len(producing) >= 3:
        median = Decimal(statistics.median(producing))
        for emp, net in net_90.items():
            if 0 < net < median * TEAM_LOW_RATIO:
                name = names.get(emp, "?")
                out.append(
                    Flag(
                        kind="employee",
                        severity="low",
                        code="below_team",
                        subject_id=emp,
                        subject=name,
                        title="Far below the team",
                        detail=f"{name} brought in {_money(net, ctx.base)} net in the last"
                        f" {QUIET_WINDOWS * WINDOW_DAYS} days, under a quarter of the team's middle figure"
                        f" ({_money(median, ctx.base)}).",
                        usual=median,
                        now=net,
                        href=f"/employees/{emp}/analysis",
                    )
                )
    return out


async def _targets(session: AsyncSession, ctx: Ctx) -> list[Flag]:
    """Groups against their targets (Settings → Departments): behind the pace this period needs (once a third of it
    has gone), or short of it in the period that just ended. The subject is the group's manager."""
    out: list[Flag] = []
    current = await salary.period_for(session, ctx.today)
    before = await targets.previous_period(session, current)
    for m in await employees.department_managers(session):
        name = f"{m.full_name}'s group"
        href = f"/reports/group-month?manager_id={m.id}"
        now = await targets.group_month(session, m.id, current, ctx.today)
        if now.target_revenue is None and now.target_contribution is None:
            continue
        subject = f"{name} ({', '.join(now.departments)})" if now.departments else name
        if now.elapsed >= targets.EARLIEST:
            for what, done, target in (
                ("revenue", now.revenue, now.target_revenue),
                ("contribution", now.contribution, now.target_contribution),
            ):
                pace = now.pace(done, target)
                if pace is None or pace >= targets.BEHIND or target is None:
                    continue
                out.append(
                    Flag(
                        kind="group",
                        severity="high" if pace < targets.FAR_BEHIND else "medium",
                        code=f"behind_{what}",
                        subject_id=m.id,
                        subject=subject,
                        title=f"Behind its {what} target",
                        detail=(
                            f"{_money(done, ctx.base)} of the {_money(target, ctx.base)} {what} target for "
                            f"{now.label}, with {round(now.elapsed * 100)}% of the period gone: "
                            f"{round(pace * 100)}% of the pace it needs."
                        ),
                        usual=target,
                        now=done,
                        href=href,
                    )
                )
        if before.status != "closed" or (ctx.today - before.end_date).days > WINDOW_DAYS:
            continue
        last = await targets.group_month(session, m.id, before, ctx.today)
        for what, done, target in (
            ("revenue", last.revenue, last.target_revenue),
            ("contribution", last.contribution, last.target_contribution),
        ):
            if target is None or done >= target:
                continue
            out.append(
                Flag(
                    kind="group",
                    severity="medium",
                    code=f"missed_{what}",
                    subject_id=m.id,
                    subject=subject,
                    title=f"Missed its {what} target in {last.label}",
                    detail=f"{_money(done, ctx.base)} against a target of {_money(target, ctx.base)}.",
                    usual=target,
                    now=done,
                    href=f"{href}&period_id={last.period_id}",
                )
            )
    return out


async def _weekly_reports(session: AsyncSession, ctx: Ctx) -> list[Flag]:
    """Missed weekly reports, a project blocked for weeks, plans slipping, low ratings (work_reports module)."""
    return [
        Flag(
            kind="employee",
            severity=s.severity,  # type: ignore[arg-type]
            code=s.code,
            subject_id=s.employee_id,
            subject=s.name,
            title=s.title,
            detail=s.detail,
            href=f"/weekly-report/people/{s.employee_id}",
        )
        for s in await work_reports.watch_signals(session, ctx.today)
    ]


def _signal_flags(kind: Kind, subject_id: uuid.UUID, name: str, href: str, pat: Pattern) -> list[Flag]:
    return [
        Flag(
            kind=kind,
            severity=sig.severity,
            code=sig.code,
            subject_id=subject_id,
            subject=name,
            title=sig.title,
            detail=sig.detail,
            usual=sig.usual,
            now=sig.now,
            href=href,
        )
        for sig in pat.signals
    ]


async def _customers(session: AsyncSession, ctx: Ctx) -> tuple[list[Flag], list[PatternOut]]:
    """Every customer who paid in the last INACTIVE_DAYS: their rhythm and amounts, and what is unusual in them."""
    days = await payments.party_daily_totals(
        session, direction="receive", date_from=ctx.today - timedelta(days=730), date_to=ctx.today
    )
    paid: dict[uuid.UUID, list[tuple[date, Decimal]]] = {}
    for party, day, _n, total in days:
        if party is not None:
            paid.setdefault(party, []).append((day, total))
    names = await lookup.resolve(session, "party", list(paid))
    flags: list[Flag] = []
    patterns: list[PatternOut] = []
    for party, rows in paid.items():
        if (ctx.today - max(d for d, _ in rows)).days > INACTIVE_DAYS:
            continue  # gone, not an alert
        name = names.get(party, "?")
        href = f"/parties/{party}"
        pat = analyse(rows, ctx.today, floor=ctx.floor, base=ctx.base, who=name)
        patterns.append(_pattern_out(party, name, href, pat))
        flags += _signal_flags("customer", party, name, href, pat)
    return flags, patterns


async def _projects(session: AsyncSession, ctx: Ctx) -> tuple[list[Flag], list[PatternOut]]:
    """Every active project: its payment rhythm and amounts, and whether it stopped earning, loses money, is over
    budget or late."""
    from app.modules.reporting.router import _financials  # the same figures as Project Financials

    stmt = projects.list_stmt(q=None, status="active", customer_party_id=None, only_ids=None)
    rows = list((await session.execute(stmt)).scalars())
    if not rows:
        return [], []
    fin = {f.project_id: f for f in await _financials(session, rows, None, None)}
    income: dict[uuid.UUID, list[tuple[date, Decimal]]] = {}
    for pid, day, total in await payments.project_daily_income(
        session, date_from=ctx.today - timedelta(days=730), date_to=ctx.today
    ):
        income.setdefault(pid, []).append((day, total))
    flags: list[Flag] = []
    patterns: list[PatternOut] = []
    for proj in rows:
        f = fin[proj.id]
        href = f"/projects/{proj.id}?tab=financials"
        common: dict[str, Any] = {"kind": "project", "subject_id": proj.id, "subject": proj.name, "href": href}
        if proj.id in income:
            pat = analyse(income[proj.id], ctx.today, floor=ctx.floor, base=ctx.base, who=proj.name)
            row = _pattern_out(proj.id, proj.name, href, pat)
            patterns.append(row.model_copy(update={"status": "lapsed"}) if f.lapsed else row)
            if not f.lapsed:  # lapsed says it more plainly
                flags += _signal_flags("project", proj.id, proj.name, href, pat)
        if f.lapsed:
            detail = f"{proj.name} is active but has had no income for 3 months."
            flags.append(Flag(**common, severity="high", code="lapsed", title="No income for 3 months", detail=detail))
        if f.profit_cash < 0 and f.revenue > 0:
            detail = (
                f"{proj.name} has cost {_money(-f.profit_cash, ctx.base)} more than it brought in"
                f" ({_money(f.revenue, ctx.base)} income)."
            )
            flags.append(
                Flag(**common, severity="medium", code="losing", title="Losing money", detail=detail, now=f.profit_cash)
            )
        if f.budget_remaining is not None and f.budget_remaining < 0:
            detail = (
                f"{proj.name} has spent {_money(-f.budget_remaining, ctx.base)} more than its budget"
                f" of {_money(f.budget or ZERO, ctx.base)}."
            )
            flags.append(
                Flag(
                    **common,
                    severity="medium",
                    code="over_budget",
                    title="Over budget",
                    detail=detail,
                    now=f.budget_remaining,
                )
            )
        if proj.deadline and proj.deadline < ctx.today:
            days = (ctx.today - proj.deadline).days
            detail = f"{proj.name} was due {proj.deadline.isoformat()}, {days} days ago, and is still active."
            flags.append(Flag(**common, severity="low", code="past_deadline", title="Past its deadline", detail=detail))
    return flags, patterns


async def _income(session: AsyncSession, ctx: Ctx) -> list[Flag]:
    """Possible unrecorded income: work with no money coming in for it (income.py)."""
    return [
        Flag(
            kind="income",
            severity=f.severity,  # type: ignore[arg-type]
            code=f.code,
            subject_id=f.subject_id,
            subject=f.subject,
            title=f.title,
            detail=f.detail,
            href=f.href,
            evidence=f.evidence,
            employee_id=f.employee_id,
        )
        for f in await income_checks.find(session, ctx.today)
    ]


async def _incidents(session: AsyncSession, ctx: Ctx) -> list[Flag]:
    out: list[Flag] = []
    since = ctx.now.start
    for direction, who in (("receive", "from"), ("pay", "to")):
        days = await payments.party_daily_totals(
            session, direction=direction, date_from=ctx.today - timedelta(days=730), date_to=ctx.today
        )
        by_party: dict[uuid.UUID, list[tuple[date, Decimal]]] = {}
        for party, day, _n, total in days:
            if party is not None:
                by_party.setdefault(party, []).append((day, total))
        names = await lookup.resolve(session, "party", list(by_party))
        for party, rows in by_party.items():
            rows.sort()
            for i, (day, total) in enumerate(rows):
                if day < since:
                    continue
                usual = spike([t for _, t in rows[:i]], total, floor=ctx.floor)
                if usual is not None:
                    name = names.get(party, "?")
                    out.append(
                        Flag(
                            kind="incident",
                            severity="medium" if direction == "pay" else "low",
                            code="unusual_payment",
                            subject_id=party,
                            subject=name,
                            title=f"Unusually large payment {who} {name}",
                            detail=f"{_money(total, ctx.base)} on {day.isoformat()},"
                            f" against a usual {_money(usual, ctx.base)}.",
                            usual=usual,
                            now=total,
                            href=f"/accounting/payment-entries?party_id={party}&direction={direction}"
                            f"&from={day.isoformat()}&to={day.isoformat()}",
                        )
                    )
    # A cost category far above its usual level in the last 30 days, against the three windows before.
    before: dict[tuple[str, str | None], list[Decimal]] = {}
    for w in ctx.usual[-3:]:
        for t in await accounting.category_totals(session, root_type="expense", date_from=w.start, date_to=w.end):
            before.setdefault((str(t.account_id), str(t.category_id) if t.category_id else None), []).append(t.amount)
    now_rows = await accounting.category_totals(
        session, root_type="expense", date_from=ctx.now.start, date_to=ctx.now.end
    )
    used = [await categories.get(session, t.category_id) for t in now_rows if t.category_id]
    category_names = {c.id: c.name for c in used}
    for t in now_rows:
        key = (str(t.account_id), str(t.category_id) if t.category_id else None)
        name = (category_names.get(t.category_id) if t.category_id else None) or t.name
        usual = sum(before.get(key, []), ZERO) / 3
        if usual > 0 and t.amount >= COST_JUMP_FACTOR * usual and t.amount - usual >= ctx.floor:
            out.append(
                Flag(
                    kind="incident",
                    severity="medium",
                    code="cost_jump",
                    subject_id=None,
                    subject=name,
                    title=f"{name} costs jumped",
                    detail=f"{_money(t.amount, ctx.base)} in the last {WINDOW_DAYS} days, against a usual"
                    f" {_money(usual.quantize(Decimal('0.01')), ctx.base)}.",
                    usual=usual.quantize(Decimal("0.01")),
                    now=t.amount,
                    href="/reports/trends",
                )
            )
    return out


async def nightly_watchlist(session: AsyncSession) -> int:
    """Worker, nightly: record today's findings, and tell everyone who sees reports about new serious ones (the bell
    icon; once per finding), and each department manager about the new serious ones about their group. Returns how
    many were new. The caller commits."""
    from app.modules.calendar import api as calendar
    from app.modules.rbac import api as rbac

    # Weekly reports AI hasn't read yet (submitted while it was down, or before it was set up): who the work was for.
    await work_reports.read_pending(session, income_checks.since(await settings.today(session)))
    out = await refresh(session)
    fresh = await findings.to_notify(session)
    if not fresh:
        return 0

    async def tell(user_id: uuid.UUID, rows: list[WatchlistFinding], whose: str) -> None:
        lines = "; ".join(f"{r.subject}: {r.title}" for r in rows[:10])
        more = f" and {len(rows) - 10} more" if len(rows) > 10 else ""
        await calendar.notify(
            session,
            user_id=user_id,
            kind="watchlist",
            title=f"{len(rows)} new serious finding{'' if len(rows) == 1 else 's'} on {whose} Watchlist",
            body=f"{lines}{more}."[:2000],
            link="/reports/watchlist",
            dedupe_key=f"watchlist:{out.as_of.isoformat()}:{user_id}",
        )

    finance = await rbac.user_ids_with(session, "reports.financial")
    for user_id in finance:
        await tell(user_id, fresh, "the")
    for manager in await employees.department_managers(session):
        if manager.user_id is None or manager.user_id in finance:
            continue
        group = await group_for(session, manager.id)
        theirs = [r for r in fresh if group.covers(r.kind, r.subject_id, r.employee_id)]
        if theirs:
            await tell(manager.user_id, theirs, "your group's")
    stamp = datetime.now(UTC)
    for r in fresh:
        r.notified_at = stamp
    return len(fresh)
