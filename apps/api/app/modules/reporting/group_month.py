"""The monthly group report (Finance Reports → Group Month): one page per department manager's group and salary
period, for the manager (their own group) and for finance and administrators (any group). The group's revenue,
expenses, net, salary and contribution against the period before and against its target, and each person's
figures. Plain figures, no AI: it can be printed or sent. When a salary period closes, each manager is told
(`notify_closed`)."""

import uuid
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.money import quantize
from app.modules.auth.api import CurrentUser, current_user
from app.modules.employees import api as employees
from app.modules.reporting import targets
from app.modules.reporting.brief import _manager as whose_group
from app.modules.reporting.periods import ZERO
from app.modules.salary import api as salary
from app.modules.settings import api as settings

router = APIRouter(tags=["reports"])

PERIODS_LISTED = 12


class GroupMonthFigures(BaseModel):
    label: str
    revenue: Decimal
    expenses: Decimal
    net: Decimal
    salary: Decimal
    contribution: Decimal


class GroupMonthMember(BaseModel):
    employee_id: uuid.UUID
    name: str
    department: str | None
    is_manager: bool
    revenue: Decimal
    expenses: Decimal
    net: Decimal
    salary: Decimal
    previous_net: Decimal | None
    previous_salary: Decimal | None


class GroupMonthPeriod(BaseModel):
    id: uuid.UUID
    label: str
    closed: bool


class GroupMonthOut(BaseModel):
    manager_id: uuid.UUID
    manager_name: str
    departments: list[str]
    base_currency: str
    period_id: uuid.UUID
    period_start: date
    period_end: date
    closed: bool  # figures frozen; an open period is still moving
    elapsed: Decimal  # share of the period gone by today
    current: GroupMonthFigures
    previous: GroupMonthFigures | None
    target_revenue: Decimal | None
    target_contribution: Decimal | None
    members: list[GroupMonthMember]
    periods: list[GroupMonthPeriod]  # to pick from, newest first


def _figures(m: targets.GroupMonth, precision: int) -> GroupMonthFigures:
    def q(x: Decimal) -> Decimal:
        return quantize(x, precision)

    return GroupMonthFigures(
        label=m.label,
        revenue=q(m.revenue),
        expenses=q(m.expenses),
        net=q(m.net),
        salary=q(m.salary),
        contribution=q(m.contribution),
    )


async def report(
    session: AsyncSession, manager: employees.Employee, period: salary.SalaryPeriod, today: date
) -> GroupMonthOut:
    now = await targets.group_month(session, manager.id, period, today)
    before_period = await targets.previous_period(session, period)
    before = await targets.group_month(session, manager.id, before_period, today)
    precision = (await settings.base_currency(session)).precision
    people = list({*now.members, *before.members})
    names = await employees.names(session, people)
    tree = await employees.department_tree(session)
    depts = {e.id: e.department_id for e in await employees.by_ids(session, people)}
    members = []
    for e in people:
        x, y = now.members.get(e), before.members.get(e)
        dept = depts.get(e)
        members.append(
            GroupMonthMember(
                employee_id=e,
                name=names.get(e, "?"),
                department=tree.by_id[dept].name if dept in tree.by_id else None,
                is_manager=e == manager.id,
                revenue=x.gross if x else ZERO,
                expenses=x.expenses if x else ZERO,
                net=x.net if x else ZERO,
                salary=x.salary if x else ZERO,
                previous_net=y.net if y else None,
                previous_salary=y.salary if y else None,
            )
        )
    members.sort(key=lambda m: (not m.is_manager, -m.net, m.name.lower()))
    started = [p for p in await salary.list_periods(session) if p.start_date <= today][:PERIODS_LISTED]
    return GroupMonthOut(
        manager_id=manager.id,
        manager_name=manager.full_name,
        departments=now.departments,
        base_currency=(await settings.base_currency(session)).code,
        period_id=period.id,
        period_start=period.start_date,
        period_end=period.end_date,
        closed=now.closed,
        elapsed=now.elapsed,
        current=_figures(now, precision),
        previous=_figures(before, precision) if before.members else None,
        target_revenue=now.target_revenue,
        target_contribution=now.target_contribution,
        members=members,
        periods=[GroupMonthPeriod(id=p.id, label=p.label, closed=p.status == "closed") for p in started],
    )


@router.get("/reports/group-month", response_model=GroupMonthOut)
async def group_month(
    period_id: uuid.UUID | None = None,
    manager_id: uuid.UUID | None = None,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> GroupMonthOut:
    """A group's month: the asking department manager's, or, for finance and administrators, the group of the
    manager named by `manager_id`. Default: the last closed salary period (the current one before any closed)."""
    manager = await whose_group(session, user, manager_id)
    today = await settings.today(session)
    if period_id is not None:
        period = await salary.get_period(session, period_id)
    else:
        closed = [p for p in await salary.list_periods(session) if p.status == "closed"]
        period = closed[0] if closed else await salary.period_for(session, today)
    out = await report(session, manager, period, today)
    await session.commit()
    return out


async def notify_closed(session: AsyncSession, period: salary.SalaryPeriod) -> int:
    """A salary period closed: each department manager with a sign-in is told their group's month is ready."""
    from app.modules.calendar import api as calendar

    today = await settings.today(session)
    base = (await settings.base_currency(session)).code
    told = 0
    for m in await employees.department_managers(session):
        if m.user_id is None:
            continue
        month = await targets.group_month(session, m.id, period, today)
        target = f" (target {month.target_revenue:,.0f})" if month.target_revenue is not None else ""
        await calendar.notify(
            session,
            user_id=m.user_id,
            kind="group_month",
            title=f"Your group's month: {period.label}",
            body=(f"Revenue {month.revenue:,.0f} {base}{target}, contribution {month.contribution:,.0f} {base}."),
            link=f"/reports/group-month?period_id={period.id}",
            dedupe_key=f"group_month:{period.id}:{m.user_id}",
        )
        told += 1
    return told
