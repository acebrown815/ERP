"""Analysis pages: one employee in depth (Employees → an employee → Analysis), and the brokers report (customers who
introduce others, Reports → Brokers)."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.modules.attribution import api as attribution
from app.modules.auth.api import CurrentUser, require
from app.modules.employees import api as employees
from app.modules.parties import api as parties
from app.modules.payments import api as payments
from app.modules.projects import api as projects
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
    expenses: Decimal  # tagged to them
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


@router.get("/reports/employees/{employee_id}/analysis", response_model=EmployeeAnalysisOut)
async def employee_analysis(
    employee_id: uuid.UUID, _: CurrentUser = Report, session: AsyncSession = Depends(get_session)
) -> EmployeeAnalysisOut:
    """One employee in depth: their months, what their revenue depends on, and what the Watchlist said about them."""
    person = await employees.get(session, employee_id)
    base = (await settings.base_currency(session)).code
    today = await settings.today(session)
    cols, _today = await recent_periods(session, MONTHS)
    bal = (await salary.balances(session, [employee_id], until=today)).get(employee_id)
    lines = {line.period.id: line for line in (bal.lines if bal else [])}
    months = []
    for c in cols:
        line = lines.get(c.id)
        gross = line.gross_revenue if line else ZERO
        spent = line.expenses if line else ZERO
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
                last_90=now,
                previous_90=before,
                change_pct=_change(now, before),
                share_pct=pct(now, last_90) if last_90 else None,
            )
        )
    shares.sort(key=lambda r: (-r.last_90, -r.previous_90))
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
    for party, day, _n, total in await payments.party_daily_totals(
        session, direction="receive", date_from=date(2000, 1, 1), date_to=today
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
