"""Project Effectiveness (Reports): the time people spend on each project, from their weekly reports, against the money
the project brings in, over weeks or months. Which projects pay for the time they take, and which don't.

Time is in person-weeks: one person's whole week is 1. A report gives each project a share of the week; projects left
without one split what the others leave (work_reports.split_week). Hours are an estimate at HOURS_PER_WEEK a week.

Each project with enough time is judged by its income per person-week against the middle (median) of the projects
that earn: strong at 1.5 times it or more, weak under half of it; no income when it took time and brought nothing in.
Projects without a customer are internal and not judged; income with no time reported is shown as such.
"""

import statistics
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.core.errors import Forbidden
from app.core.exports import Format, export_response
from app.modules.attribution import api as attribution
from app.modules.auth.api import CurrentUser, require_any
from app.modules.employees import api as employees
from app.modules.payments import api as payments
from app.modules.projects import api as projects
from app.modules.settings import api as settings
from app.modules.tasks import api as tasks
from app.modules.work_reports import api as work_reports

router = APIRouter(tags=["reports"])

ZERO = Decimal(0)
HOURS_PER_WEEK = 40
MIN_WEEKS = Decimal(1)  # less time than this isn't judged: too little to say
STRONG = Decimal("1.5")
WEAK = Decimal("0.5")
DEFAULT_MONTHS = 6

Verdict = Literal["strong", "fair", "weak", "no_income", "internal", "too_little", "untracked"]
FromDate = Annotated[date | None, Query(alias="from")]
ToDate = Annotated[date | None, Query(alias="to")]


class PersonTime(BaseModel):
    employee_id: uuid.UUID
    name: str
    person_weeks: Decimal


class MonthPoint(BaseModel):
    month: date  # its first day
    person_weeks: Decimal
    income: Decimal


class ProjectRow(BaseModel):
    project_id: uuid.UUID
    number: str
    name: str
    customer_name: str | None
    status: str
    person_weeks: Decimal
    hours_estimate: Decimal  # person-weeks times HOURS_PER_WEEK
    logged_hours: Decimal  # on its tasks, in the range (for comparison)
    reports: int  # weekly reports that named it
    income: Decimal
    income_per_week: Decimal | None  # per person-week
    time_pct: Decimal  # of all the time reported
    income_pct: Decimal  # of all the income
    verdict: Verdict
    people: list[PersonTime]
    months: list[MonthPoint]


class EffectivenessOut(BaseModel):
    # company: every project, everyone's time, all income. own: an employee's projects, their own time, and the
    # revenue credited to them.
    scope: Literal["company", "own"]
    base_currency: str
    date_from: date
    date_to: date
    hours_per_week: int
    person_weeks: Decimal
    income: Decimal
    income_per_week: Decimal | None  # all income over all time reported
    median_per_week: Decimal | None  # the middle project's, the yardstick for the verdicts
    reports: int
    rows: list[ProjectRow]


def verdict(
    *, customer: bool, person_weeks: Decimal, income: Decimal, per_week: Decimal | None, median: Decimal | None
) -> Verdict:
    if not customer:
        return "internal"
    if person_weeks == 0:
        return "untracked"
    if person_weeks < MIN_WEEKS:
        return "too_little"
    if income <= 0:
        return "no_income"
    if median is None or per_week is None:
        return "fair"
    if per_week >= median * STRONG:
        return "strong"
    if per_week < median * WEAK:
        return "weak"
    return "fair"


def _month(d: date) -> date:
    return d.replace(day=1)


async def _viewer(session: AsyncSession, user: CurrentUser) -> uuid.UUID | None:
    """None for the company view. Otherwise the employee whose own projects this user sees."""
    if user.can("projects.read_financials"):
        return None
    me = await employees.for_user(session, user.id)
    if me is None:
        raise Forbidden("Your sign-in isn't linked to an employee record")
    return me.id


async def _credited(
    session: AsyncSession, employee_id: uuid.UUID, date_from: date, date_to: date
) -> list[tuple[uuid.UUID, date, Decimal]]:
    """(project, first day of the month, revenue credited to them) per month: their own share of each project's
    income, as My Performance counts it."""
    out = []
    start = date_from
    while start <= date_to:
        end = min(_month(start + timedelta(days=32)) - timedelta(days=1), date_to)
        for _emp, pid, amount, _n in await attribution.employee_project_totals(
            session, date_from=start, date_to=end, employee_ids=[employee_id]
        ):
            if pid is not None and amount:
                out.append((pid, _month(start), amount))
        start = end + timedelta(days=1)
    return out


def _pct(part: Decimal, whole: Decimal) -> Decimal:
    return (part * 100 / whole).quantize(Decimal("0.1")) if whole > 0 else ZERO


@router.get("/reports/project-effectiveness", response_model=EffectivenessOut)
async def project_effectiveness(
    date_from: FromDate = None,
    date_to: ToDate = None,
    format: Format = "json",
    user: CurrentUser = Depends(require_any("projects.read_financials", "reports.my_performance")),
    session: AsyncSession = Depends(get_session),
) -> Any:
    """Per project: time from weekly reports against income, in the range (weeks starting in it; default: the last
    six months). With project financials (finance): every project, everyone's time, all its income. Otherwise
    (reports.my_performance, an employee): the projects they worked on or earned from, their own time, and the
    revenue credited to them, as in their other reports; the verdicts compare their own projects."""
    today = await settings.today(session)
    date_to = date_to or today
    date_from = date_from or _month(date_to - timedelta(days=30 * (DEFAULT_MONTHS - 1)))
    base = (await settings.base_currency(session)).code
    me = await _viewer(session, user)

    time = await work_reports.time_by_project(session, date_from, date_to)
    hours = await tasks.hours_by_employee_project(session, date_from=date_from, date_to=date_to)
    if me is None:
        income_days = await payments.project_daily_income(session, date_from=date_from, date_to=date_to)
    else:
        time = [t for t in time if t.employee_id == me]
        hours = [h for h in hours if h[0] == me]
        income_days = await _credited(session, me, date_from, date_to)

    weeks: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    by_person: dict[uuid.UUID, dict[uuid.UUID, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    month_weeks: dict[uuid.UUID, dict[date, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    reports: dict[uuid.UUID, int] = defaultdict(int)
    for t in time:
        weeks[t.project_id] += t.weeks
        by_person[t.project_id][t.employee_id] += t.weeks
        month_weeks[t.project_id][_month(t.week_start)] += t.weeks
        reports[t.project_id] += 1
    income: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    month_income: dict[uuid.UUID, dict[date, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    for pid, day, total in income_days:
        income[pid] += total
        month_income[pid][_month(day)] += total
    logged: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for _emp, pid, _week, h in hours:
        logged[pid] += h

    ids = set(weeks) | {p for p, v in income.items() if v}
    rows_ = (
        list(
            (
                await session.execute(projects.list_stmt(q=None, status=None, customer_party_id=None, only_ids=ids))
            ).scalars()
        )
        if ids
        else []
    )
    customers = await lookup.resolve(session, "party", [p.customer_party_id for p in rows_ if p.customer_party_id])
    people = await employees.names(session, list({e for v in by_person.values() for e in v}))

    def per_week(pid: uuid.UUID) -> Decimal | None:
        return (income[pid] / weeks[pid]).quantize(Decimal("0.01")) if weeks[pid] > 0 else None

    judged = [
        income[p.id] / weeks[p.id]
        for p in rows_
        if p.customer_party_id and weeks[p.id] >= MIN_WEEKS and income[p.id] > 0
    ]
    median = Decimal(statistics.median(judged)).quantize(Decimal("0.01")) if judged else None
    total_weeks = sum(weeks.values(), ZERO)
    total_income = sum((income[p.id] for p in rows_), ZERO)
    months = []
    m = _month(date_from)
    while m <= date_to:
        months.append(m)
        m = _month(m + timedelta(days=32))

    out = []
    for p in rows_:
        pw = per_week(p.id)
        out.append(
            ProjectRow(
                project_id=p.id,
                number=p.number,
                name=p.name,
                customer_name=customers.get(p.customer_party_id) if p.customer_party_id else None,
                status=p.status,
                person_weeks=weeks[p.id].quantize(Decimal("0.01")),
                hours_estimate=(weeks[p.id] * HOURS_PER_WEEK).quantize(Decimal(1)),
                logged_hours=logged[p.id],
                reports=reports[p.id],
                income=income[p.id],
                income_per_week=pw,
                time_pct=_pct(weeks[p.id], total_weeks),
                income_pct=_pct(income[p.id], total_income),
                verdict=verdict(
                    customer=p.customer_party_id is not None,
                    person_weeks=weeks[p.id],
                    income=income[p.id],
                    per_week=pw,
                    median=median,
                ),
                people=sorted(
                    (
                        PersonTime(employee_id=e, name=people.get(e, "?"), person_weeks=w.quantize(Decimal("0.01")))
                        for e, w in by_person[p.id].items()
                    ),
                    key=lambda x: -x.person_weeks,
                ),
                months=[
                    MonthPoint(
                        month=mo,
                        person_weeks=month_weeks[p.id][mo].quantize(Decimal("0.01")),
                        income=month_income[p.id][mo],
                    )
                    for mo in months
                ],
            )
        )
    out.sort(key=lambda r: (-r.person_weeks, -r.income))
    await session.commit()
    if format != "json":
        fields = ["number", "name", "customer_name", "status", "verdict", "person_weeks", "hours_estimate",
                  "logged_hours", "reports", "income", "income_per_week", "time_pct", "income_pct"]  # fmt: skip
        return export_response(format, "project-effectiveness", fields, ([getattr(r, f) for f in fields] for r in out))
    return EffectivenessOut(
        scope="company" if me is None else "own",
        base_currency=base,
        date_from=date_from,
        date_to=date_to,
        hours_per_week=HOURS_PER_WEEK,
        person_weeks=total_weeks.quantize(Decimal("0.01")),
        income=total_income,
        income_per_week=(total_income / total_weeks).quantize(Decimal("0.01")) if total_weeks > 0 else None,
        median_per_week=median,
        reports=len({(t.employee_id, t.week_start) for t in time}),
        rows=out,
    )
