"""A department manager's group in one salary period, against its target: what the dashboard, the Watchlist, the
Group Brief and the monthly group report (group_month.py) read.

The group is the manager and everyone under the departments they manage (today's members, as the salary board
counts them). A target is set per department (Settings → Departments) from a salary period on; a manager's target
is the sum of their topmost departments' targets in force on the period's last day. Revenue is what is credited to
the group; expenses are those tagged to its people plus their shares of split expenses; contribution is its net
revenue less salary. Split expenses never change salary."""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.attribution import api as attribution
from app.modules.employees import api as employees
from app.modules.reporting.periods import ZERO
from app.modules.salary import api as salary

BEHIND = Decimal("0.8")  # under 80% of the pace the target needs: behind
FAR_BEHIND = Decimal("0.5")
EARLIEST = Decimal("0.33")  # judge pace only once a third of the period has gone


@dataclass
class Member:
    employee_id: uuid.UUID
    gross: Decimal
    expenses: Decimal
    net: Decimal
    salary: Decimal


@dataclass
class GroupMonth:
    manager_id: uuid.UUID
    departments: list[str]
    period_id: uuid.UUID
    label: str
    start: date
    end: date
    closed: bool
    members: dict[uuid.UUID, Member]
    target_revenue: Decimal | None
    target_contribution: Decimal | None
    elapsed: Decimal  # share of the period gone by today (1 once it is over)

    @property
    def revenue(self) -> Decimal:
        return sum((m.gross for m in self.members.values()), ZERO)

    @property
    def expenses(self) -> Decimal:
        return sum((m.expenses for m in self.members.values()), ZERO)

    @property
    def net(self) -> Decimal:
        return sum((m.net for m in self.members.values()), ZERO)

    @property
    def salary(self) -> Decimal:
        return sum((m.salary for m in self.members.values()), ZERO)

    @property
    def contribution(self) -> Decimal:
        return self.net - self.salary

    def pace(self, done: Decimal, target: Decimal | None) -> Decimal | None:
        """How far along the target is against how far along the period is (1 = on track)."""
        if not target or target <= 0 or self.elapsed <= 0:
            return None
        return (done / target / self.elapsed).quantize(Decimal("0.01"))


async def group_month(session: AsyncSession, manager_id: uuid.UUID, p: salary.SalaryPeriod, today: date) -> GroupMonth:
    """The group of this manager (employee id) in this salary period."""
    tree = await employees.department_tree(session)
    managed = tree.topmost_managed(manager_id)
    people = [manager_id, *sorted(await employees.team_ids(session, manager_id))]
    lines = await salary.lines_for(session, p, people)
    # Expenses split between employees (office costs, base fees, ...) leave the company too, though they never
    # touch salary: counted in expenses and net here, the salary stays the salary line's.
    shared = await attribution.expense_totals(session, date_from=p.start_date, date_to=p.end_date, employee_ids=people)
    members = {}
    for e in [*lines, *(e for e in shared if e not in lines)]:
        x, s = lines.get(e), shared.get(e) or ZERO
        members[e] = (
            Member(e, x.gross_revenue, x.expenses + s, x.revenue - s, x.calculated)
            if x
            else Member(e, ZERO, s, -s, ZERO)
        )
    targets = await employees.targets_on(session, p.end_date)
    mine = [targets[d.id] for d in managed if d.id in targets]
    revenue = [t.revenue for t in mine if t.revenue is not None]
    contribution = [t.contribution for t in mine if t.contribution is not None]
    start, end = p.start_date, p.end_date
    days = (end - start).days + 1
    gone = min(max((today - start).days + 1, 0), days)
    return GroupMonth(
        manager_id=manager_id,
        departments=[d.name for d in managed],
        period_id=p.id,
        label=p.label,
        start=start,
        end=end,
        closed=p.status == "closed",
        members=members,
        target_revenue=sum(revenue, ZERO) if revenue else None,
        target_contribution=sum(contribution, ZERO) if contribution else None,
        elapsed=(Decimal(gone) / Decimal(days)).quantize(Decimal("0.0001")),
    )


async def previous_period(session: AsyncSession, period: salary.SalaryPeriod) -> salary.SalaryPeriod:
    return await salary.period_for(session, period.start_date - timedelta(days=1))
