"""The company's progress from everyone's weekly reports, for those who review everyone's (work_reports.review: all).

Two parts. The figures are counted here, for the period chosen (4, 8 or 12 weeks, this one included) against the same
number of weeks before: who reported and on time, how much of the plans got done, ratings, help requests, projects
marked at risk or blocked, where the time went, tasks carried over from week to week (carryover.py), week by week.
For viewers who see the company's finances (reports.financial or projects.read_financials, over everyone), money too:
income and expenses, each project's income against the time it took (as Project Effectiveness counts it), and the
revenue credited to each person.

The AI analysis reads all of that, and each person's weeks of the period as they reported them (submitted reports
only: drafts stay private), and says whether the company is moving forward, what moved, what stalled, which projects
are at risk, what keeps blocking people and who needs attention. People are sent under a label ("Person 3"), never
their name; the names are put back into the answer here. It is made in the background and kept until the figures or
the reports change, one per period, department and money / no money.
"""

import hashlib
import re
import uuid
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rich_text
from app.modules.ai import api as ai
from app.modules.attribution import api as attribution
from app.modules.employees import api as employees
from app.modules.payments import api as payments
from app.modules.projects import api as projects
from app.modules.settings import api as settings
from app.modules.work_reports import carryover, service
from app.modules.work_reports.models import CompanyInsight, WorkReport

log = structlog.get_logger()

PERIODS = (4, 8, 12)  # weeks
RUN_LIMIT = timedelta(minutes=20)  # a run still "running" after this stopped (the API restarted)
BLOCKER_LIMIT = 300
NOTE_LIMIT = 160
DID_BUDGET = 3600  # characters of "What I did" per person over the period, shared between its weeks
CARRIED_LIMIT = 8  # per person
PROJECT_LIMIT = 40
MIN_WEEKS = Decimal("0.5")  # a project's time, at least, to judge its income per person-week
STRONG, WEAK = Decimal("1.5"), Decimal("0.5")  # times the middle project's income per person-week
ZERO = Decimal(0)

# Raise when SYSTEM, SCHEMA or the facts change, so ratings in Settings → AI can be compared by version.
PROMPT_VERSION = "3"

SYSTEM = """You help the owner of a company see whether the company is moving forward, from its staff's weekly \
reports. Be concrete, fair and brief: you describe the work, you don't grade people.

You get, for a period and the same number of weeks before it: the company's figures, the same figures week by week, \
the projects people worked on (time spent, how often each was marked on track, at risk or blocked; with money, its \
income and income per person-week against the middle project), and for each person: their figures, their weeks as \
they reported them (what they did, projects, plan done, blockers, help), and tasks they planned several weeks \
running (counted from the plans, not guessed). People appear only as "Person N": refer to them only that way. \
Money is in the company's currency; when there's no money in the figures, don't discuss money.

Write:
- headline: one sentence: is the company moving forward this period?
- summary: 3-5 sentences on the period: what moved forward, what didn't, and how it compares with the period before.
- moving_forward: up to 6 areas (a project, a client or a kind of work) that made clear progress, each with a short \
note on what moved.
- stalled: up to 6 areas that stalled or keep slipping (tasks carried for weeks, projects stuck), each with a short \
note on why, from the reports.
- projects_at_risk: up to 6 projects, each with why (who is blocked, for how long, on what). Include every project \
marked at risk or blocked in the figures, and every project the reports show stuck even when nobody marked it: work \
paused or failed, or waiting two weeks or more on a review, a payment, access or a client's answer. Judge each project \
on its own facts, the same way every time; an empty list only when no project meets either test.
- recurring_blockers: up to 5 blockers or needs that come back across people or weeks (access, specs, client \
answers, reviews...) and are still open. A blocker marked "resolved since" is settled: leave it out, unless the same \
thing is raised again in a later week and not resolved. An empty list if there are none.
- time: 2-4 sentences on where the time goes: which projects take most of it, whether that fits what is at risk, \
and (with money) whether it goes to the projects that bring the income.
- attention: up to 8 people who need their manager's attention (falling plan completion, tasks carried for weeks, \
repeated help requests, missing or late reports, blocked for weeks), each with why, from the figures and reports. \
An empty list if none.
- trend: 2-3 sentences on the direction: the week-by-week figures within the period, and against the period before: \
better, worse, or about the same, and in what. Don't read too much into the current week: it is still in progress.
- recommendations: up to 5 concrete steps for management, most important first, each tied to something in the \
figures or reports.

Use only what the figures and reports say; don't invent projects, tasks, dates or numbers. Keep their names for \
projects, clients and tasks. Plain text, no markdown. Write in the reports' language."""

_AREA = {
    "type": "object",
    "properties": {"area": {"type": "string"}, "note": {"type": "string"}},
    "required": ["area", "note"],
    "additionalProperties": False,
}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "moving_forward": {"type": "array", "items": _AREA},
        "stalled": {"type": "array", "items": _AREA},
        "projects_at_risk": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"project": {"type": "string"}, "why": {"type": "string"}},
                "required": ["project", "why"],
                "additionalProperties": False,
            },
        },
        "recurring_blockers": {"type": "array", "items": {"type": "string"}},
        "time": {"type": "string"},
        "attention": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"person": {"type": "string"}, "why": {"type": "string"}},
                "required": ["person", "why"],
                "additionalProperties": False,
            },
        },
        "trend": {"type": "string"},
        "recommendations": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "headline",
        "summary",
        "moving_forward",
        "stalled",
        "projects_at_risk",
        "recurring_blockers",
        "time",
        "attention",
        "trend",
        "recommendations",
    ],
    "additionalProperties": False,
}


# ---- the figures -----------------------------------------------------------------------------------


@dataclass
class Totals:
    owed: int = 0  # weeks a report was due (over, and from when reports started)
    submitted: int = 0  # of those, submitted
    on_time: int = 0
    completion: list[Decimal] = field(default_factory=list)  # plan done, per marked week
    week_ratings: list[int] = field(default_factory=list)
    manager_ratings: list[int] = field(default_factory=list)
    help: int = 0  # weeks someone asked for help
    blocked: int = 0  # project-weeks marked blocked
    at_risk: int = 0
    reports: int = 0  # submitted reports, the current week's included
    person_weeks: Decimal = ZERO  # time on projects, from the shares of the week (service.split_week)
    people: set[uuid.UUID] = field(default_factory=set)  # with a report owed or written

    @property
    def missing(self) -> int:
        return self.owed - self.submitted

    def add(self, other: "Totals") -> None:
        self.owed += other.owed
        self.submitted += other.submitted
        self.on_time += other.on_time
        self.completion += other.completion
        self.week_ratings += other.week_ratings
        self.manager_ratings += other.manager_ratings
        self.help += other.help
        self.blocked += other.blocked
        self.at_risk += other.at_risk
        self.reports += other.reports
        self.person_weeks += other.person_weeks
        self.people |= other.people


def rate(part: int, whole: int) -> Decimal | None:
    return (Decimal(part) / whole).quantize(Decimal("0.01")) if whole else None


def avg(values: list[int] | list[Decimal]) -> Decimal | None:
    return (sum((Decimal(v) for v in values), ZERO) / len(values)).quantize(Decimal("0.01")) if values else None


def _line(text: str) -> str:
    """On one line: what people write can't start a new section of the text the AI reads."""
    return " / ".join(x.strip() for x in text.strip().splitlines() if x.strip())


@dataclass
class Line:
    project_id: uuid.UUID
    status: str
    part: Decimal  # of the week
    note: str | None


@dataclass
class PersonWeek:
    week: date
    state: str  # submitted, late, missing, draft, not_due
    report: WorkReport | None  # submitted only
    completion: Decimal | None
    lines: list[Line]


@dataclass
class Person:
    employee: employees.Employee
    label: str  # "Person 3": how the AI knows them
    current: Totals
    previous: Totals
    weeks: list[PersonWeek]  # this period, oldest first
    carried: list[carryover.Carried]  # planned two weeks or more, in this period
    revenue: Decimal | None = None  # credited to them (with money)
    revenue_before: Decimal | None = None

    @property
    def carried_open(self) -> int:
        return sum(1 for c in self.carried if c.state == "open")


@dataclass
class ProjectTime:
    project_id: uuid.UUID
    name: str
    customer: bool = False  # internal projects aren't judged on income
    people: set[uuid.UUID] = field(default_factory=set)
    person_weeks: Decimal = ZERO
    on_track: int = 0
    at_risk: int = 0
    blocked: int = 0
    notes: list[str] = field(default_factory=list)  # newest first
    income: Decimal | None = None  # with money: received for it in the period (or credited to the department)
    verdict: str | None = None  # strong, fair, weak, no_income: income per person-week against the middle

    @property
    def per_week(self) -> Decimal | None:
        if self.income is None or self.person_weeks <= 0:
            return None
        return (self.income / self.person_weeks).quantize(Decimal("0.01"))


@dataclass
class SeriesWeek:
    week: date
    current: bool  # in the period (else: the period before)
    in_progress: bool  # this week
    totals: Totals = field(default_factory=Totals)
    income: Decimal | None = None
    expenses: Decimal | None = None


@dataclass
class Money:
    currency: str
    whole_company: bool  # income and expenses are the company's; else revenue credited to the department's people
    income: Decimal
    income_before: Decimal
    expenses: Decimal | None
    expenses_before: Decimal | None
    middle_per_week: Decimal | None  # the middle customer project's income per person-week
    unreported: list[tuple[str, Decimal]]  # projects with income and no time reported in the period


@dataclass
class Overview:
    weeks: int
    first_week: date
    last_week: date  # this week
    department: str | None  # its name, when only one department is looked at
    current: Totals
    previous: Totals
    people: list[Person]
    projects: list[ProjectTime]
    series: list[SeriesWeek]  # both periods, oldest first
    money: Money | None


def _week_state(p: service.WeekPoint) -> str:
    r = p.report
    if r is not None and r.status == "submitted":
        return "late" if r.late else "submitted"
    if not p.owed:
        return "draft" if r is not None else "not_due"
    return "missing"


async def overview(
    session: AsyncSession,
    weeks: int,
    department_id: uuid.UUID | None,
    *,
    money: bool = False,
    today: date | None = None,
    without: Collection[uuid.UUID] = (),
    expenses: bool = True,
) -> Overview:
    """The figures for the last `weeks` weeks (this one included) and the `weeks` before them, leaving out the people
    `without` (their reports, their time on projects and the income credited to them)."""
    today = today or await settings.today(session)
    this_week = service.week_of(today)
    first = this_week - timedelta(weeks=weeks - 1)
    since = first - timedelta(weeks=weeks)
    # Who: whoever owes reports now, and whoever wrote one in either period (left since, or changed role).
    wrote = set(
        (
            await session.execute(select(WorkReport.employee_id).where(WorkReport.week_start >= since).distinct())
        ).scalars()
    )
    found = {e.id: e for e in await service.reporters(session, this_week)}
    found.update({e.id: e for e in await employees.by_ids(session, [i for i in wrote if i not in found])})
    # A department counts its sub-departments too, as a department manager's group does.
    department, within = None, None
    if department_id is not None:
        tree = await employees.department_tree(session)
        within = tree.subtree(department_id)
        department = tree.by_id[department_id].name if department_id in tree.by_id else None
    staff = sorted(
        (e for e in found.values() if (within is None or e.department_id in within) and e.id not in without),
        key=lambda e: e.full_name.lower(),
    )

    series = {
        since + timedelta(weeks=k): SeriesWeek(
            since + timedelta(weeks=k), current=k >= weeks, in_progress=k == 2 * weeks - 1
        )
        for k in range(2 * weeks)
    }
    points: dict[uuid.UUID, list[service.WeekPoint]] = {
        e.id: await service.trend(session, e, today, weeks * 2) for e in staff
    }
    submitted = [p.report for v in points.values() for p in v if p.report and p.report.status == "submitted"]
    ids = [r.id for r in submitted]
    lines, plans = await service.projects_of(session, ids), await service.plans_of(session, ids)
    names = await projects.names(session, list({x.project_id for v in lines.values() for x in v}))
    times: dict[uuid.UUID, ProjectTime] = {}

    people: list[Person] = []
    for e in staff:
        halves = (Totals(), Totals())
        mine: list[PersonWeek] = []
        items: list[carryover.Item] = []
        for p in points[e.id]:
            now = p.week >= first
            r = p.report if p.report is not None and p.report.status == "submitted" else None
            rows = lines.get(r.id, []) if r else []
            parts = service.split_week([x.share for x in rows])
            week_lines = [Line(x.project_id, x.status, part, x.note) for x, part in zip(rows, parts, strict=True)]
            for t in (halves[0] if now else halves[1], series[p.week].totals):
                if p.owed:
                    t.owed += 1
                    t.people.add(e.id)
                    if r is not None:
                        t.submitted += 1
                        t.on_time += 0 if r.late else 1
                if r is None:
                    continue
                t.people.add(e.id)
                t.reports += 1
                if p.completion is not None:
                    t.completion.append(p.completion)
                if r.week_rating:
                    t.week_ratings.append(r.week_rating)
                if r.manager_rating:
                    t.manager_ratings.append(r.manager_rating)
                t.help += 1 if r.need_help else 0
                for x in week_lines:
                    t.blocked += x.status == "blocked"
                    t.at_risk += x.status == "at_risk"
                    t.person_weeks += x.part
            if not now:
                continue
            mine.append(PersonWeek(p.week, _week_state(p), r, p.completion if r else None, week_lines))
            if r is None:
                continue
            items += [carryover.Item(r.week_start, x.text, x.outcome) for x in plans.get(r.id, [])]
            for x in week_lines:
                pt = times.setdefault(x.project_id, ProjectTime(x.project_id, names.get(x.project_id, "?")))
                pt.people.add(e.id)
                pt.person_weeks += x.part
                setattr(pt, x.status, getattr(pt, x.status) + 1)
        # Notes newest first, per project.
        for w in reversed(mine):
            for x in w.lines:
                pt = times[x.project_id]
                if x.note and len(pt.notes) < 3:
                    pt.notes.append(_line(x.note)[:NOTE_LIMIT])
        last = max((w.week for w in mine if w.report), default=None)
        people.append(
            Person(e, "", halves[0], halves[1], mine, carryover.carried(items, last)[:CARRIED_LIMIT] if last else [])
        )
    people = [p for p in people if p.current.people or p.previous.people]
    for n, person in enumerate(people, start=1):
        person.label = f"Person {n}"

    current, previous = Totals(), Totals()
    for person in people:
        current.add(person.current)
        previous.add(person.previous)
    o = Overview(
        weeks=weeks,
        first_week=first,
        last_week=this_week,
        department=department,
        current=current,
        previous=previous,
        people=people,
        projects=[],
        series=list(series.values()),
        money=None,
    )
    if money:
        await _add_money(session, o, times, department_id is None, expenses)
    o.projects = sorted(times.values(), key=lambda t: (-t.person_weeks, -len(t.people), t.name.lower()))
    return o


async def _add_money(
    session: AsyncSession,
    o: Overview,
    times: dict[uuid.UUID, ProjectTime],
    whole_company: bool,
    with_expenses: bool = True,
) -> None:
    """Income and expenses by week (the company's; for a department, the revenue credited to its people), each
    project's income in the period against its time, and the revenue credited to each person."""
    since = o.series[0].week
    end = o.last_week + timedelta(days=6)
    first = o.first_week
    by_week = {w.week: w for w in o.series}
    ids = [p.employee.id for p in o.people]
    for w in o.series:
        w.income = ZERO
        w.expenses = ZERO if whole_company and with_expenses else None

    # Revenue credited to each person, by week (one query a week: attribution totals a range).
    credited: dict[uuid.UUID, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])  # (this period, before)
    project_credited: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for w in o.series:
        rows = (
            await attribution.employee_project_totals(
                session, date_from=w.week, date_to=w.week + timedelta(days=6), employee_ids=ids
            )
            if ids
            else []
        )
        for emp, pid, amount, _n in rows:
            credited[emp][0 if w.current else 1] += amount
            if w.current and pid is not None:
                project_credited[pid] += amount
            if not whole_company:
                w.income = (w.income or ZERO) + amount
    for p in o.people:
        p.revenue, p.revenue_before = credited[p.employee.id][0], credited[p.employee.id][1]

    if whole_company:
        for direction, attr in (("receive", "income"), ("pay", "expenses"))[: 2 if with_expenses else 1]:
            for _party, day, _count, total in await payments.party_daily_totals(
                session, direction=direction, date_from=since, date_to=end, exclude_owner=True
            ):
                bucket = by_week.get(service.week_of(day))
                if bucket is not None:
                    setattr(bucket, attr, (getattr(bucket, attr) or ZERO) + (total or ZERO))
        income: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
        for pid, _day, amount in await payments.project_daily_income(session, date_from=first, date_to=end):
            income[pid] += amount
    else:
        income = project_credited

    # Each project's income against its time; projects with income and no time reported.
    known = set(times) | {pid for pid, v in income.items() if v}
    rows_ = (
        list(
            (
                await session.execute(projects.list_stmt(q=None, status=None, customer_party_id=None, only_ids=known))
            ).scalars()
        )
        if known
        else []
    )
    customer = {p.id: p.customer_party_id is not None for p in rows_}
    named = {p.id: p.name for p in rows_}
    for pid, t in times.items():
        t.customer = customer.get(pid, False)
        t.income = income.get(pid, ZERO)
    judged = sorted(
        pw
        for t in times.values()
        if t.customer and t.person_weeks >= MIN_WEEKS and t.income and (pw := t.per_week) is not None
    )
    middle = judged[len(judged) // 2] if judged else None
    for t in times.values():
        if not t.customer or t.person_weeks < MIN_WEEKS:
            continue
        pw = t.per_week or ZERO
        if not t.income:
            t.verdict = "no_income"
        elif middle:
            t.verdict = "strong" if pw >= middle * STRONG else "weak" if pw < middle * WEAK else "fair"

    def summed(attr: str, current: bool) -> Decimal:
        return sum((getattr(w, attr) or ZERO for w in o.series if w.current == current), ZERO)

    o.money = Money(
        currency=(await settings.base_currency(session)).code,
        whole_company=whole_company,
        income=summed("income", True),
        income_before=summed("income", False),
        expenses=summed("expenses", True) if whole_company and with_expenses else None,
        expenses_before=summed("expenses", False) if whole_company and with_expenses else None,
        middle_per_week=middle,
        unreported=sorted(
            ((named.get(pid, "?"), v) for pid, v in income.items() if v and pid not in times), key=lambda x: -x[1]
        )[:10],
    )


# ---- what the AI reads -----------------------------------------------------------------------------


def _pct(v: Decimal | None) -> str:
    return "—" if v is None else f"{round(v * 100)}%"


def _num(v: Decimal | None) -> str:
    return "—" if v is None else f"{v:.1f}/5"


def _amount(v: Decimal | None) -> str:
    return "—" if v is None else f"{v:,.0f}"


def _figures(t: Totals) -> str:
    return (
        f"{len(t.people)} people; reports owed {t.owed}, submitted {t.submitted} ({_pct(rate(t.submitted, t.owed))}), "
        f"on time {t.on_time} ({_pct(rate(t.on_time, t.owed))}), missing {t.missing}; plan done "
        f"{_pct(avg(t.completion))}; their rating of the week {_num(avg(t.week_ratings))}, manager's "
        f"{_num(avg(t.manager_ratings))}; asked for help {t.help} times; project-weeks at risk {t.at_risk}, blocked "
        f"{t.blocked}; time on projects {t.person_weeks:.1f} person-weeks"
    )


STATE = {
    "submitted": "submitted on time",
    "late": "submitted late",
    "missing": "MISSING (no report)",
    "draft": "not submitted yet",
    "not_due": "not due",
}
STATUS = {"on_track": "on track", "at_risk": "AT RISK", "blocked": "BLOCKED"}


def _person_week(w: PersonWeek, names: dict[uuid.UUID, str], did_limit: int) -> str:
    out = [f"- week of {w.week.isoformat()}: {STATE.get(w.state, w.state)}"]
    r = w.report
    if r is None:
        return out[0]
    if w.completion is not None:
        out.append(f"plan done {_pct(w.completion)}")
    if r.week_rating:
        out.append(f"their rating {r.week_rating}/5")
    if r.manager_rating:
        out.append(f"manager {r.manager_rating}/5")
    if w.lines:
        out.append(
            "projects: "
            + ", ".join(
                f"{names.get(x.project_id, '?')} ({STATUS.get(x.status, x.status)}, {round(x.part * 100)}%"
                + (f': "{_line(x.note)[:NOTE_LIMIT]}"' if x.note else "")
                + ")"
                for x in w.lines
            )
        )
    if r.need_help:
        out.append("asked for help" + (" (resolved since)" if r.help_resolved_at else ""))
    if r.blockers.strip():
        settled = " (resolved since)" if r.help_resolved_at else ""
        out.append(f"blockers{settled}: {_line(r.blockers)[:BLOCKER_LIMIT]}")
    did = _line(rich_text.outline_of(r.done))
    if did:
        out.append(f"did: {did[:did_limit]}" + ("…" if len(did) > did_limit else ""))
    return "; ".join(out)


def text(o: Overview) -> str:
    """What the AI reads. Its hash tells whether anything changed since the analysis was made."""
    m = o.money
    names = {t.project_id: t.name for t in o.projects}
    out = [
        f"Period: the last {o.weeks} weeks, week of {o.first_week.isoformat()} to week of {o.last_week.isoformat()} "
        f"(this week included: it is still in progress). Compared with the {o.weeks} weeks before.",
        f"Looking at: {f'the department {o.department}' if o.department else 'the whole company'}.",
    ]
    if m:
        whose = "the company's (owner money left out)" if m.whole_company else "revenue credited to these people"
        what = "income and expenses are" if m.expenses is not None else "income is"
        out.append(
            f"Money in {m.currency}; {what} {whose}. Income counts when a payment is received: "
            "a client paying monthly or late leaves weeks, even a short period, without income for work done in them."
        )
    out += ["", f"This period: {_figures(o.current)}.", f"The period before: {_figures(o.previous)}."]
    if m:
        out.append(
            f"Income this period {_amount(m.income)} (before: {_amount(m.income_before)})"
            + (
                f"; expenses {_amount(m.expenses)} (before: {_amount(m.expenses_before)})"
                if m.expenses is not None
                else ""
            )
            + "."
        )

    out += ["", "Week by week, oldest first (* the current week, in progress; the first half is the period before):"]
    head = "week | people | owed | submitted | on time | plan done | help | at risk | blocked | person-weeks"
    spent = m is not None and m.expenses is not None
    out.append(head + (" | income" if m else "") + (" | expenses" if spent else ""))
    for w in o.series:
        wt = w.totals
        row = [
            f"{w.week.isoformat()}{'*' if w.in_progress else ''}{'' if w.current else ' (before)'}",
            str(len(wt.people)),
            str(wt.owed),
            str(wt.submitted),
            str(wt.on_time),
            _pct(avg(wt.completion)),
            str(wt.help),
            str(wt.at_risk),
            str(wt.blocked),
            f"{wt.person_weeks:.1f}",
        ]
        if m:
            row += [_amount(w.income)] + ([_amount(w.expenses)] if spent else [])
        out.append(" | ".join(row))

    out += ["", "Projects this period, most time first (person-weeks: one person's whole week is 1):"]
    total_weeks = o.current.person_weeks
    for t in o.projects[:PROJECT_LIMIT]:
        who = f"{len(t.people)} {'person' if len(t.people) == 1 else 'people'}"
        share = f" ({_pct(t.person_weeks / total_weeks)} of the time)" if total_weeks else ""
        line = (
            f"- {t.name}{'' if t.customer or not m else ' (internal)'}: {who}, {t.person_weeks:.1f} person-weeks"
            f"{share}; marked on track {t.on_track}, at risk {t.at_risk}, blocked {t.blocked} times"
        )
        if m and t.income is not None:
            line += f"; income {_amount(t.income)}"
            if t.per_week is not None:
                line += f", {_amount(t.per_week)} per person-week"
            if t.verdict:
                line += {
                    "strong": " (strong: well above the middle project)",
                    "fair": " (about the middle project)",
                    "weak": " (weak: well under the middle project)",
                    "no_income": " (no income for the time)",
                }[t.verdict]
        notes = "; ".join(f'"{x}"' for x in t.notes)
        out.append(line + (f". Latest notes: {notes}" if notes else ""))
    if not o.projects:
        out.append("- none reported")
    if m and m.middle_per_week:
        out.append(f"The middle customer project's income per person-week: {_amount(m.middle_per_week)}.")
    if m and m.unreported:
        out.append(
            "Income from projects nobody reported time on: "
            + "; ".join(f"{name} {_amount(v)}" for name, v in m.unreported)
        )

    did_limit = max(200, DID_BUDGET // o.weeks)
    for p in o.people:
        out += [
            "",
            f"## {p.label}",
            f"This period: {_figures(p.current)}.",
            f"The period before: {_figures(p.previous)}.",
        ]
        if m and p.revenue is not None:
            per = f", {_amount(p.revenue / p.current.person_weeks)} per person-week" if p.current.person_weeks else ""
            out.append(f"Revenue credited to them: {_amount(p.revenue)}{per} (before: {_amount(p.revenue_before)}).")
        out.append("Their weeks:")
        out += [_person_week(w, names, did_limit) for w in p.weeks]
        if p.carried:
            out.append("Tasks planned several weeks running (counted from the plans):")
            out += [f"- {carryover.describe(c)}" for c in p.carried]
    return "\n".join(out)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# ---- making it -------------------------------------------------------------------------------------


def scope_key(weeks: int, department_id: uuid.UUID | None, money: bool, staff: bool = False) -> str:
    """`staff`: the one employees read: no expenses, and no group manager in it (`manager_ids`)."""
    return f"{weeks}:{department_id or 'all'}:{'staff' if staff else 'money' if money else 'plain'}"


async def manager_ids(session: AsyncSession) -> set[uuid.UUID]:
    """The group managers: employees never see their reports, time or revenue, only those who review them do."""
    return {e.id for e in await employees.department_managers(session)}


async def stored(
    session: AsyncSession, weeks: int, department_id: uuid.UUID | None, money: bool, staff: bool = False
) -> CompanyInsight | None:
    key = scope_key(weeks, department_id, money, staff)
    return (await session.execute(select(CompanyInsight).where(CompanyInsight.scope_key == key))).scalars().first()


def running(row: CompanyInsight | None, now: datetime) -> bool:
    return row is not None and row.status == "running" and now - row.started_at < RUN_LIMIT


async def start(
    session: AsyncSession, weeks: int, department_id: uuid.UUID | None, money: bool, staff: bool = False
) -> bool:
    """Marks the analysis running; False when one already is. The caller commits, then runs `run`."""
    row = await stored(session, weeks, department_id, money, staff)
    now = datetime.now(UTC)
    if running(row, now):
        return False
    if row is None:
        row = CompanyInsight(scope_key=scope_key(weeks, department_id, money, staff), input_hash="", model="")
        session.add(row)
    row.status, row.error, row.started_at = "running", None, now
    await session.flush()
    return True


_LABEL = re.compile(r"\bPerson (\d+)\b")


def _named(value: str, names: dict[str, str]) -> str:
    return _LABEL.sub(lambda m: names.get(m.group(0), m.group(0)), value)


def _items(answer: dict[str, Any], key: str, fields: tuple[str, str], limit: int) -> list[dict[str, str]]:
    a, b = fields
    return [
        {a: str(x.get(a, ""))[:300], b: str(x.get(b, ""))[:600]}
        for x in (answer.get(key) or [])[:limit]
        if isinstance(x, dict) and x.get(a)
    ]


def content_of(answer: Any, o: Overview) -> dict[str, Any]:
    """The AI's answer checked and trimmed, with people's names in place of their labels."""
    if not isinstance(answer, dict) or not isinstance(answer.get("headline"), str):
        raise ai.AiUnavailable("The AI service's answer wasn't an analysis")
    names = {p.label: p.employee.full_name for p in o.people}
    ids = {p.label: str(p.employee.id) for p in o.people}
    attention = []
    for x in _items(answer, "attention", ("person", "why"), 8):
        label = _LABEL.search(x["person"])
        key = label.group(0) if label else ""
        attention.append(
            {"employee_id": ids.get(key), "name": names.get(key, x["person"]), "why": _named(x["why"], names)}
        )

    def plain(key: str, limit: int) -> str:
        return _named(str(answer.get(key, "")).strip()[:limit], names)

    def listed(key: str, limit: int) -> list[str]:
        return [_named(str(x)[:400], names) for x in (answer.get(key) or [])[:limit] if str(x).strip()]

    def areas(key: str) -> list[dict[str, str]]:
        return [
            {"area": _named(x["area"], names), "note": _named(x["note"], names)}
            for x in _items(answer, key, ("area", "note"), 6)
        ]

    return {
        "headline": plain("headline", 300),
        "summary": plain("summary", 2000),
        "moving_forward": areas("moving_forward"),
        "stalled": areas("stalled"),
        "projects_at_risk": [
            {"project": _named(x["project"], names), "why": _named(x["why"], names)}
            for x in _items(answer, "projects_at_risk", ("project", "why"), 6)
        ],
        "recurring_blockers": listed("recurring_blockers", 5),
        "time": plain("time", 1200),
        "attention": attention,
        "trend": plain("trend", 1000),
        "recommendations": listed("recommendations", 5),
    }


TEAMMATE = "a teammate"


def for_staff(content: dict[str, Any], o: Overview, hidden: Collection[str] = ()) -> dict[str, Any]:
    """An analysis as an employee reads it. The people of their group keep their names (the analysis was made
    without the group managers); those `hidden` from them (group managers they don't review) become "a teammate": their
    full name, and their first name unless someone shown has it too or it's part of a project's name (the reports
    the analysis read may mention them)."""
    projects = " ".join(p.name for p in o.projects).lower()
    shown = {p.employee.full_name.strip().split()[0].lower() for p in o.people if p.employee.full_name.strip()}
    names: set[str] = set()
    for full in hidden:
        full = full.strip()
        if full:
            names.add(full)
            first = full.split()[0]
            if len(first) >= 3 and first.lower() not in projects and first.lower() not in shown:
                names.add(first)
    pattern = re.compile(
        r"\b(" + "|".join([re.escape(n) for n in sorted(names, key=len, reverse=True)] + [r"Person \d+"]) + r")\b"
    )

    def scrub(value: Any) -> Any:
        if isinstance(value, str):
            return pattern.sub(TEAMMATE, value)
        if isinstance(value, list):
            return [scrub(x) for x in value]
        if isinstance(value, dict):
            return {k: scrub(v) for k, v in value.items()}
        return value

    return scrub(content)


async def run(weeks: int, department_id: uuid.UUID | None, money: bool, staff: bool = False) -> None:
    """The background part, after `start`: one request to the AI with everything in the period."""
    from app.core.db import SessionLocal

    async with SessionLocal() as session:
        try:
            cfg = await ai.config(session)
            if cfg is None:
                raise ai.AiUnavailable("AI isn't set up (Settings → AI)")
            today = await settings.today(session)
            without = await manager_ids(session) if staff else set()
            o = await overview(
                session, weeks, department_id, money=money or staff, today=today, without=without, expenses=not staff
            )
            facts = text(o)
            answer = await ai.complete_json(
                cfg,
                system=SYSTEM,
                user=f"Today: {today.isoformat()}\n\n{facts}",
                schema=SCHEMA,
                max_tokens=12000,
                effort="medium",
                feature="company_analysis",
                prompt_version=PROMPT_VERSION,
            )
            content = content_of(answer, o)
            row = await stored(session, weeks, department_id, money, staff)
            if row is None:
                return
            row.status, row.error, row.content, row.model = "ready", None, content, cfg.model
            row.input_hash, row.generated_at = _hash(facts), datetime.now(UTC)
            await session.commit()
            log.info("ai.company", weeks=weeks, people=len(o.people), chars=len(facts), model=cfg.model)
        except Exception as e:
            await session.rollback()
            message = str(e) if isinstance(e, ai.AiUnavailable) else "Something went wrong making the analysis"
            if not isinstance(e, ai.AiUnavailable):
                log.exception("ai.company.failed")
            row = await stored(session, weeks, department_id, money, staff)
            if row is not None:
                row.status, row.error = "failed", message[:500]
                await session.commit()


def is_stale(row: CompanyInsight | None, o: Overview) -> bool:
    return row is None or row.content is None or row.input_hash != _hash(text(o))


@dataclass
class Pulse:
    text: str
    analysis_weeks: int | None  # the period of the AI analysis it quotes (4, 8 or 12); None when there is none
    analysis_at: datetime | None  # when that analysis was made


async def pulse(session: AsyncSession, today: date) -> Pulse | None:
    """The weekly reports in a few lines, for the Company Brief (reporting/brief.py): the last 4 weeks' figures
    against the 4 before, and the latest AI analysis of the whole company, when there is one. None when nobody
    reports."""
    o = await overview(session, 4, None, money=False, today=today)
    if not o.people:
        return None
    weeks: int | None = None
    made: datetime | None = None
    out = [f"Last 4 weeks: {_figures(o.current)}.", f"The 4 weeks before: {_figures(o.previous)}."]
    rows = [await stored(session, weeks, None, money) for weeks in PERIODS for money in (True, False)]
    ready = [r for r in rows if r is not None and r.content and r.generated_at]
    if ready:
        latest = max(ready, key=lambda r: r.generated_at or datetime.min.replace(tzinfo=UTC))
        weeks, made = int(latest.scope_key.split(":")[0]), latest.generated_at
        c = latest.content or {}
        out.append(
            f"The latest AI analysis of everyone's weekly reports ({latest.scope_key.split(':')[0]} weeks, made "
            f"{(latest.generated_at or datetime.now(UTC)).date().isoformat()}): {c.get('headline', '')} "
            f"{c.get('summary', '')}"
        )
        for key, label in (("projects_at_risk", "Project at risk"), ("attention", "Needs attention")):
            for x in (c.get(key) or [])[:5]:
                who = x.get("project") or x.get("name") or ""
                out.append(f"- {label}: {who}: {x.get('why', '')}")
        out += [f"- Blocker that keeps coming back: {b}" for b in (c.get("recurring_blockers") or [])[:4]]
    return Pulse("\n".join(out), weeks, made)
