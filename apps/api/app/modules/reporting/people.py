"""Analysis pages: one employee in depth (Employees → an employee → Analysis), and the brokers report (customers who
introduce others, Reports → Brokers)."""

import re
import uuid
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.core.errors import Forbidden, NotFound
from app.modules.attribution import api as attribution
from app.modules.auth.api import CurrentUser, require, require_any
from app.modules.employees import api as employees
from app.modules.parties import api as parties
from app.modules.payments import api as payments
from app.modules.projects import api as projects
from app.modules.rbac.api import Scope
from app.modules.reporting import findings
from app.modules.reporting.periods import ZERO, PeriodCol, bucketer, pct, recent_periods
from app.modules.reporting.watchlist import INACTIVE_DAYS, HistoryOut, _floor, analyse, windows
from app.modules.salary import api as salary
from app.modules.settings import api as settings

router = APIRouter(tags=["reports"])
Report = Depends(require("reports.financial"))
MONTHS = 12
HISTORY_DAYS = 730


def _change(now: Decimal, before: Decimal) -> Decimal | None:
    return ((now - before) * 100 / before).quantize(Decimal(1)) if before else None


# ---- one employee ---------------------------------------------------------------------------------


class EmployeeMonth(BaseModel):
    label: str
    start_date: date
    end_date: date
    in_progress: bool
    revenue: Decimal  # credited to them
    expenses: Decimal  # tagged to them, plus their share of split expenses
    net: Decimal
    salary: Decimal  # earned, paid or not
    contribution: Decimal  # net - salary
    salary_pct: Decimal | None


class EmployeeProject(BaseModel):
    project_id: uuid.UUID | None
    project: str
    customer_id: uuid.UUID | None
    customer: str | None
    customer_status: str | None  # their payment pattern (Watchlist → Customers), when they pay us
    lapsed: bool = False  # an active project with no income for 3 months
    last_90: Decimal  # credited to the employee in the last 90 days
    previous_90: Decimal
    change_pct: Decimal | None
    share_pct: Decimal | None  # of the employee's last 90 days


class EmployeeAnalysisOut(BaseModel):
    employee_id: uuid.UUID
    name: str
    status: str
    base_currency: str
    months: list[EmployeeMonth]
    revenue_12: Decimal
    salary_12: Decimal
    contribution_12: Decimal
    last_90: Decimal
    previous_90: Decimal
    change_pct: Decimal | None
    projects: list[EmployeeProject]
    findings: list[HistoryOut]  # current and past Watchlist findings about them


async def _months(session: AsyncSession, employee_id: uuid.UUID, today: date) -> list[EmployeeMonth]:
    cols, _today = await recent_periods(session, MONTHS)
    bal = (await salary.balances(session, [employee_id], until=today)).get(employee_id)
    lines = {line.period.id: line for line in (bal.lines if bal else [])}
    months = []
    for c in cols:
        line = lines.get(c.id)
        gross = line.gross_revenue if line else ZERO
        # Tagged to them and their share of split expenses, with those in "not in salary" categories (office, base
        # fees): they leave the company too, though the salary line leaves them out.
        outside = (
            await salary.expenses_not_in_salary(
                session, date_from=c.start_date, date_to=c.end_date, employee_ids=[employee_id]
            )
        ).get(employee_id) or ZERO
        spent = (line.expenses if line else ZERO) + outside
        net = gross - spent
        earned = line.calculated if line else ZERO
        months.append(
            EmployeeMonth(
                label=c.label,
                start_date=c.start_date,
                end_date=c.end_date,
                in_progress=c.in_progress,
                revenue=gross,
                expenses=spent,
                net=net,
                salary=earned,
                contribution=net - earned,
                salary_pct=pct(earned, net) if net > 0 else None,
            )
        )
    return months


async def _projects(
    session: AsyncSession, employee_id: uuid.UUID, today: date, base: str
) -> tuple[list[EmployeeProject], Decimal, Decimal]:
    """What their revenue of the last 90 days came from, by project, against the 90 days before."""
    recent, earlier = (today - timedelta(days=89), today), (today - timedelta(days=179), today - timedelta(days=90))
    by_project: dict[uuid.UUID | None, list[Decimal]] = {}
    for i, (start, end) in enumerate((recent, earlier)):
        rows = await attribution.employee_project_totals(
            session, date_from=start, date_to=end, employee_ids=[employee_id]
        )
        for _emp, project_id, revenue, _n in rows:
            by_project.setdefault(project_id, [ZERO, ZERO])[i] += revenue or ZERO
    project_rows = {pid: await projects.get(session, pid) for pid in by_project if pid}
    customer_ids = {p.customer_party_id for p in project_rows.values() if p.customer_party_id}
    names = await lookup.resolve(session, "party", list(customer_ids))
    status = await _customer_statuses(session, customer_ids, today, base)
    lapsed = await projects.lapsed_ids(session, list(project_rows.values()))
    last_90 = sum((v[0] for v in by_project.values()), ZERO)
    previous_90 = sum((v[1] for v in by_project.values()), ZERO)
    shares = []
    for pid, (now, before) in by_project.items():
        proj = project_rows.get(pid) if pid else None
        cid = proj.customer_party_id if proj else None
        shares.append(
            EmployeeProject(
                project_id=pid,
                project=proj.name if proj else "No project",
                customer_id=cid,
                customer=names.get(cid) if cid else None,
                customer_status=status.get(cid) if cid else None,
                lapsed=pid in lapsed,
                last_90=now,
                previous_90=before,
                change_pct=_change(now, before),
                share_pct=pct(now, last_90) if last_90 else None,
            )
        )
    shares.sort(key=lambda r: (-r.last_90, -r.previous_90))
    return shares, last_90, previous_90


@router.get("/reports/employees/{employee_id}/analysis", response_model=EmployeeAnalysisOut)
async def employee_analysis(
    employee_id: uuid.UUID,
    user: CurrentUser = Depends(require_any("reports.financial", "salary.read")),
    session: AsyncSession = Depends(get_session),
) -> EmployeeAnalysisOut:
    """One employee in depth: their months, what their revenue depends on, and what the Watchlist said about them.
    For finance, and for a department manager about their members (docs/department-managers-plan.md)."""
    if not user.can("reports.financial"):
        if user.scope_for("salary.read") != Scope.DEPARTMENT:
            raise Forbidden("Requires permission reports.financial")
        if employee_id not in await employees.team_ids_for_user(session, user.id):
            raise NotFound("Employee not found")
    person = await employees.get(session, employee_id)
    base = (await settings.base_currency(session)).code
    today = await settings.today(session)
    months = await _months(session, employee_id, today)
    shares, last_90, previous_90 = await _projects(session, employee_id, today, base)
    history = await findings.history(session, subject_id=employee_id)
    await session.commit()
    return EmployeeAnalysisOut(
        employee_id=employee_id,
        name=person.full_name,
        status=person.status,
        base_currency=base,
        months=months,
        revenue_12=sum((m.revenue for m in months), ZERO),
        salary_12=sum((m.salary for m in months), ZERO),
        contribution_12=sum((m.contribution for m in months), ZERO),
        last_90=last_90,
        previous_90=previous_90,
        change_pct=_change(last_90, previous_90),
        projects=shares,
        findings=[HistoryOut.model_validate(r) for r in history],
    )


# ---- my performance: an employee's own view -------------------------------------------------------

# The Watchlist findings an employee is shown about themselves: their own money and their weekly reports.
# Not "below_team" (it reveals the team's figures), and never finance's notes or what they did about it.
OWN_FINDINGS = {
    "no_revenue",
    "stopped",
    "dropped",
    "surged",
    "expenses_surged",
    "expenses_heavy",
    "report_missing",
    "blocked_weeks",
    "plans_slipping",
    "low_rating",
}
SALARY_FINDINGS = {"salary_without_revenue", "salary_heavy"}

# A customer's payment pattern, said without their amounts (those are the whole company's).
CUSTOMER_SIGNALS = {
    "gone": ("high", "{c} hasn't paid for over 3 months"),
    "late": ("medium", "{c} is later than usual to pay"),
    "dropping": ("medium", "{c} is paying much less than before"),
    "slowing": ("low", "{c} is paying less often than before"),
    "smaller": ("low", "{c}'s payments are smaller than usual"),
}
SEVERITY_RANK = {"high": 0, "medium": 1, "low": 2}


class Signal(BaseModel):
    severity: str  # high, medium, low
    kind: str  # you, customer, project, incident
    title: str
    detail: str | None = None
    since: date | None = None


class OwnFinding(BaseModel):
    """A Watchlist finding about yourself, as you see it: what it said and when, not what finance did about it."""

    code: str
    severity: str
    title: str
    detail: str
    first_seen: date
    last_seen: date
    resolved_on: date | None


class MyPerformanceOut(BaseModel):
    employee_id: uuid.UUID
    name: str
    base_currency: str
    shows_salary: bool  # with salary.read; otherwise salary and contribution are left out
    months: list[EmployeeMonth]
    revenue_12: Decimal
    expenses_12: Decimal
    salary_12: Decimal | None
    contribution_12: Decimal | None
    last_90: Decimal
    previous_90: Decimal
    change_pct: Decimal | None
    projects: list[EmployeeProject]
    customers: int
    signals: list[Signal]
    history: list[OwnFinding]  # everything the Watchlist has found about you, newest first


_PAID_ON = re.compile(r"[?&]from=(\d{4}-\d{2}-\d{2})")


async def _own_incidents(session: AsyncSession, user: CurrentUser, person: employees.Employee) -> list[Signal]:
    """The Watchlist's incidents that concern this employee: an unusually large payment from one of their customers
    (that it happened, not the company's amounts), or to them (their own money, in full). Company cost jumps and
    payments involving anyone else stay with finance."""
    mine = await projects.customer_ids_for(session, await projects.visible_project_ids(session, user))
    out = []
    for f in await findings.current(session, code="unusual_payment"):
        paid = _PAID_ON.search(f.href)
        on = date.fromisoformat(paid.group(1)) if paid else f.first_seen
        if f.subject_id == person.party_id:
            out.append(
                Signal(
                    severity=f.severity,
                    kind="incident",
                    title="Unusually large payment to you",
                    detail=f.detail,
                    since=on,
                )
            )
        elif f.subject_id in mine and "direction=receive" in f.href:
            out.append(
                Signal(
                    severity=f.severity,
                    kind="incident",
                    title=f"Unusually large payment from {f.subject}",
                    detail=f"Much larger than they usually pay, on {on.isoformat()}.",
                    since=on,
                )
            )
    return out


@router.get("/reports/me/performance", response_model=MyPerformanceOut)
async def my_performance(
    user: CurrentUser = Depends(require("reports.my_performance")), session: AsyncSession = Depends(get_session)
) -> MyPerformanceOut:
    """Your own performance: your months, the projects and customers your revenue comes from, and what to watch.
    Only your own money; customers and projects are described by their state, never the company's totals."""
    out = await performance(session, user)
    await session.commit()
    return out


async def performance(session: AsyncSession, user: CurrentUser) -> MyPerformanceOut:
    """My Performance for this user (also Ask the ERP's my_performance lookup)."""
    person = await employees.for_user(session, user.id)
    if person is None or person.is_hired_manager:
        raise NotFound("Your sign-in isn't linked to an employee record with revenue")
    base = (await settings.base_currency(session)).code
    today = await settings.today(session)
    shows_salary = user.can("salary.read")
    months = await _months(session, person.id, today)
    if not shows_salary:
        months = [m.model_copy(update={"salary": ZERO, "contribution": ZERO, "salary_pct": None}) for m in months]
    shares, last_90, previous_90 = await _projects(session, person.id, today, base)

    allowed = OWN_FINDINGS | (SALARY_FINDINGS if shows_salary else set())
    own = [
        f for f in await findings.history(session, subject_id=person.id) if f.kind == "employee" and f.code in allowed
    ]
    signals = [
        Signal(severity=f.severity, kind="you", title=f.title, detail=f.detail, since=f.first_seen)
        for f in own
        if f.resolved_on is None
    ]
    told: set[uuid.UUID] = set()
    for p in shares:
        if p.customer_id and p.customer_id not in told and p.customer_status in CUSTOMER_SIGNALS:
            told.add(p.customer_id)
            severity, text = CUSTOMER_SIGNALS[p.customer_status]
            signals.append(Signal(severity=severity, kind="customer", title=text.format(c=p.customer)))
        if p.lapsed:
            signals.append(Signal(severity="high", kind="project", title=f"{p.project} has had no income for 3 months"))
    signals.extend(await _own_incidents(session, user, person))
    signals.sort(key=lambda s: SEVERITY_RANK.get(s.severity, 3))
    return MyPerformanceOut(
        employee_id=person.id,
        name=person.full_name,
        base_currency=base,
        shows_salary=shows_salary,
        months=months,
        revenue_12=sum((m.revenue for m in months), ZERO),
        expenses_12=sum((m.expenses for m in months), ZERO),
        salary_12=sum((m.salary for m in months), ZERO) if shows_salary else None,
        contribution_12=sum((m.contribution for m in months), ZERO) if shows_salary else None,
        last_90=last_90,
        previous_90=previous_90,
        change_pct=_change(last_90, previous_90),
        projects=shares,
        customers=len({p.customer_id for p in shares if p.customer_id}),
        signals=signals,
        history=[
            OwnFinding(
                code=f.code,
                severity=f.severity,
                title=f.title,
                detail=f.detail,
                first_seen=f.first_seen,
                last_seen=f.last_seen,
                resolved_on=f.resolved_on,
            )
            for f in own
        ],
    )


async def _customer_statuses(
    session: AsyncSession, customer_ids: set[uuid.UUID], today: date, base: str
) -> dict[uuid.UUID, str]:
    """Each customer's payment pattern status, as on the Watchlist's Customers tab."""
    if not customer_ids:
        return {}
    floor = await _floor(session, windows(today)[1])
    paid: dict[uuid.UUID, list[tuple[date, Decimal]]] = {}
    for party, day, _n, total in await payments.party_daily_totals(
        session, direction="receive", date_from=today - timedelta(days=HISTORY_DAYS), date_to=today
    ):
        if party in customer_ids:
            paid.setdefault(party, []).append((day, total))
    out = {}
    for party, rows in paid.items():
        quiet = (today - max(d for d, _ in rows)).days > INACTIVE_DAYS
        out[party] = "gone" if quiet else analyse(rows, today, floor=floor, base=base, who="").status
    return out


# ---- brokers --------------------------------------------------------------------------------------


class IntroducedOut(BaseModel):
    party_id: uuid.UUID
    name: str
    depth: int  # 1: introduced by the broker; 2: by someone they introduced; ...
    introduced_by: str
    is_active: bool
    total: Decimal  # all time
    last_90: Decimal
    first_payment: date | None
    last_payment: date | None
    paying: bool  # paid in the last INACTIVE_DAYS


class BrokerOut(BaseModel):
    party_id: uuid.UUID
    name: str
    is_active: bool
    direct: int  # introduced by them
    introduced: int  # by them and those they introduced, at any depth
    paying: int  # of those, paid in the last INACTIVE_DAYS
    own_total: Decimal
    network_total: Decimal  # the broker and everyone beneath them, all time
    network_last_90: Decimal
    network_previous_90: Decimal
    change_pct: Decimal | None
    share_pct: Decimal | None  # of all money received in the last 90 days
    by_period: list[Decimal]  # the network, per salary period
    customers: list[IntroducedOut]


class BrokersOut(BaseModel):
    base_currency: str
    periods: list[PeriodCol]
    brokers: list[BrokerOut]
    received_last_90: Decimal  # from everyone, for the shares


@router.get("/reports/brokers", response_model=BrokersOut)
async def brokers(_: CurrentUser = Report, session: AsyncSession = Depends(get_session)) -> BrokersOut:
    """Customers who introduced others: their network, what it paid month by month, and how much is still paying."""
    base = (await settings.base_currency(session)).code
    today = await settings.today(session)
    cols, _today = await recent_periods(session, MONTHS)
    everyone = await parties.introductions(session)
    by_id = {p.id: p for p in everyone}
    children: dict[uuid.UUID, list[uuid.UUID]] = {}
    for p in everyone:
        if p.introduced_by_party_id and p.introduced_by_party_id in by_id:
            children.setdefault(p.introduced_by_party_id, []).append(p.id)

    totals: dict[uuid.UUID, Decimal] = {}
    recent: dict[uuid.UUID, Decimal] = {}
    earlier: dict[uuid.UUID, Decimal] = {}
    first: dict[uuid.UUID, date] = {}
    last: dict[uuid.UUID, date] = {}
    monthly: dict[uuid.UUID, list[Decimal]] = {}
    at = bucketer(cols)
    received_90 = ZERO
    # Owner capital is left out: a broker's share is of what customers paid, not of money the owners put in.
    for party, day, _n, total in await payments.party_daily_totals(
        session, direction="receive", date_from=date(2000, 1, 1), date_to=today, exclude_owner=True
    ):
        age = (today - day).days
        if age < 90:
            received_90 += total
        if party is None:
            continue
        totals[party] = totals.get(party, ZERO) + total
        if age < 90:
            recent[party] = recent.get(party, ZERO) + total
        elif age < 180:
            earlier[party] = earlier.get(party, ZERO) + total
        first[party] = min(first.get(party, day), day)
        last[party] = max(last.get(party, day), day)
        i = at(day)
        if i is not None:
            monthly.setdefault(party, [ZERO] * len(cols))[i] += total

    def beneath(pid: uuid.UUID, depth: int, seen: set[uuid.UUID]) -> list[tuple[uuid.UUID, int]]:
        out: list[tuple[uuid.UUID, int]] = []
        for child in children.get(pid, []):
            if child not in seen:  # the API refuses loops; this guards the report anyway
                seen.add(child)
                out += [(child, depth), *beneath(child, depth + 1, seen)]
        return out

    result = []
    for pid in children:
        broker = by_id[pid]
        network = beneath(pid, 1, {pid})
        members = [pid, *(c for c, _ in network)]

        def total_of(source: dict[uuid.UUID, Decimal], ids: list[uuid.UUID] = members) -> Decimal:
            return sum((source.get(i, ZERO) for i in ids), ZERO)

        net_recent, net_earlier = total_of(recent), total_of(earlier)
        customers = [
            IntroducedOut(
                party_id=c,
                name=by_id[c].name,
                depth=depth,
                introduced_by=by_id[by_id[c].introduced_by_party_id].name,  # type: ignore[index]
                is_active=by_id[c].is_active,
                total=totals.get(c, ZERO),
                last_90=recent.get(c, ZERO),
                first_payment=first.get(c),
                last_payment=last.get(c),
                paying=c in last and (today - last[c]).days <= INACTIVE_DAYS,
            )
            for c, depth in network
        ]
        customers.sort(key=lambda x: (x.depth, -x.total))
        result.append(
            BrokerOut(
                party_id=pid,
                name=broker.name,
                is_active=broker.is_active,
                direct=len(children[pid]),
                introduced=len(network),
                paying=sum(1 for c in customers if c.paying),
                own_total=totals.get(pid, ZERO),
                network_total=total_of(totals),
                network_last_90=net_recent,
                network_previous_90=net_earlier,
                change_pct=_change(net_recent, net_earlier),
                share_pct=pct(net_recent, received_90) if received_90 else None,
                by_period=[
                    sum((monthly.get(i, [ZERO] * len(cols))[k] for i in members), ZERO) for k in range(len(cols))
                ],
                customers=customers,
            )
        )
    result.sort(key=lambda b: (-b.network_last_90, -b.network_total))
    await session.commit()
    return BrokersOut(base_currency=base, periods=cols, brokers=result, received_last_90=received_90)
