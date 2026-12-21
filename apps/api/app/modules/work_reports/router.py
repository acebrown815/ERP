import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import Forbidden, ValidationFailed, field_error
from app.modules.ai import api as ai
from app.modules.auth import api as auth
from app.modules.auth.api import CurrentUser, current_user
from app.modules.employees import api as employees
from app.modules.projects import api as projects
from app.modules.rbac.api import Scope
from app.modules.settings import api as settings
from app.modules.tasks import api as tasks
from app.modules.work_reports import company, insights, mentions, service
from app.modules.work_reports.models import CompanyInsight, WorkReport

router = APIRouter(tags=["work-reports"])

ProjectStatus = Literal["on_track", "at_risk", "blocked"]
Outcome = Literal["done", "partly", "not_done"]
Rating = Annotated[int, Field(ge=1, le=5)]


# ---- schemas ---------------------------------------------------------------------------------------


class Ref(BaseModel):
    id: uuid.UUID
    name: str


class ProjectLineIn(BaseModel):
    project_id: uuid.UUID
    status: ProjectStatus = "on_track"
    share: int | None = Field(default=None, ge=0, le=100)
    note: str | None = Field(default=None, max_length=500)
    task_ids: list[uuid.UUID] = Field(default=[], max_length=100)  # the project's tasks worked on (optional)


class PlanLineIn(BaseModel):
    id: uuid.UUID | None = None
    text: str = Field(max_length=4000)  # inline HTML from the editor; cleaned and kept within 2000


class OutcomeIn(BaseModel):
    plan_id: uuid.UUID
    outcome: Outcome | None


class ReportIn(BaseModel):
    version: int | None = None  # the version you edited; empty for a new report
    projects: list[ProjectLineIn] = Field(default=[], max_length=30)
    done: str = Field(default="", max_length=30000)  # HTML from the editor; cleaned before it is stored
    # No limit on how many plan lines; the cap only stops runaway requests.
    plans: list[PlanLineIn] = Field(default=[], max_length=500)
    plan_html: str = Field(default="", max_length=500_000)  # the plan as written, so it reopens as it was
    blockers: str = Field(default="", max_length=5000)
    need_help: bool = False
    week_rating: Rating | None = None
    previous_outcomes: list[OutcomeIn] = Field(default=[], max_length=500)  # one per line of last week's plan
    submit: bool = False


class TaskPick(BaseModel):
    id: uuid.UUID
    number: str
    title: str
    status: str
    mine: bool = False  # assigned to you


class ProjectLineOut(BaseModel):
    project_id: uuid.UUID
    project_name: str
    status: str
    share: int | None
    note: str | None
    tasks: list[TaskPick] = []


def _task_pick(t: tasks.TaskRef) -> TaskPick:
    return TaskPick(id=t.id, number=t.number, title=t.title, status=t.status, mine=t.mine)


class PlanOut(BaseModel):
    id: uuid.UUID
    text: str
    outcome: str | None


class ReportOut(BaseModel):
    id: uuid.UUID
    employee_id: uuid.UUID
    employee_name: str
    week_start: date
    due_at: datetime
    status: str
    done: str
    plan_html: str  # the plan as written; "" for reports saved before it was kept
    blockers: str
    need_help: bool
    help_resolved_at: datetime | None = None  # they marked their blockers / help request resolved
    help_resolved_by_name: str | None = None
    week_rating: int | None
    submitted_at: datetime | None
    late: bool
    manager_rating: int | None
    reviewed_by_name: str | None
    reviewed_at: datetime | None
    version: int
    projects: list[ProjectLineOut]
    plans: list[PlanOut]
    previous_plans: list[PlanOut]  # last week's plan, marked in this report
    previous_plan_html: str = ""  # last week's plan as written, shown above its marked items
    completion: Decimal | None  # of previous_plans


class DailyNoteOut(BaseModel):
    day: date
    text: str


class WeeklyCommentOut(BaseModel):
    id: uuid.UUID
    author_id: uuid.UUID
    author_name: str
    body: str
    created_at: datetime


class MyWeekOut(BaseModel):
    employee_id: uuid.UUID
    week_start: date
    this_week: date
    due_at: datetime
    due_text: str  # "Friday 18:00 (Europe/London)": the deadline in company time
    report: ReportOut | None
    previous_plans: list[PlanOut]  # to mark, even before this week's report exists
    previous_plan_html: str = ""  # last week's plan as written, the items marked in place
    previous_help: ReportOut | None = None  # last week's report, when it raised a blocker still open
    daily_notes: list[DailyNoteOut]
    project_options: list[Ref]
    can_edit: bool
    reviews_others: bool  # they review someone's reports: show the Team link
    in_group: bool = False  # they're in a group (a department) or manage one: show the Group link


class HistoryRow(BaseModel):
    id: uuid.UUID
    week_start: date
    status: str
    late: bool
    week_rating: int | None
    manager_rating: int | None
    need_help: bool
    blockers: bool = False  # wrote something under "Blockers / help needed"
    help_resolved: bool = False
    completion: Decimal | None
    comments: int


class TeamRow(BaseModel):
    employee_id: uuid.UUID
    employee_name: str
    state: str  # submitted, late, draft, missing, not_due
    report_id: uuid.UUID | None
    submitted_at: datetime | None
    need_help: bool  # asked for help this week (a draft counts: the reviewer is notified on save)
    help_note: str | None = None  # "Blockers / help needed": submitted, or a draft that asked for help
    help_resolved: bool = False  # they marked it resolved
    blocked: int
    week_rating: int | None
    manager_rating: int | None
    comments: int
    projects: list[str]
    headline: str | None = None  # the latest AI summary's one line (insights.py), if one was made


class TeamOut(BaseModel):
    week_start: date
    this_week: date
    due_at: datetime
    due_text: str
    deadline_passed: bool
    rows: list[TeamRow]


class DetailOut(BaseModel):
    report: ReportOut
    comments: list[WeeklyCommentOut]
    daily_notes: list[DailyNoteOut]
    can_review: bool
    is_author: bool


class ReviewIn(BaseModel):
    rating: Rating


class WeeklyCommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class DailyNoteIn(BaseModel):
    text: str = Field(default="", max_length=1000)


class TimeShare(BaseModel):
    project_id: uuid.UUID
    project_name: str
    share: Decimal  # average percent of the weeks with shares given


class TrendWeek(BaseModel):
    week_start: date
    state: str  # submitted, late, missing, draft, not_due; before: from before weekly reports were used
    report_id: uuid.UUID | None
    week_rating: int | None
    manager_rating: int | None
    completion: Decimal | None
    need_help: bool
    blockers: bool = False  # wrote something under "Blockers / help needed" (submitted)
    help_resolved: bool = False  # they marked it resolved
    blocked: list[str]
    shares: list[ProjectLineOut]


class TrendOut(BaseModel):
    employee_id: uuid.UUID
    employee_name: str
    weeks: list[TrendWeek]
    on_time_rate: Decimal | None  # of the weeks owed
    submitted_rate: Decimal | None
    completion_recent: Decimal | None  # the last four marked weeks
    completion_before: Decimal | None  # the four before
    week_rating_avg: Decimal | None
    manager_rating_avg: Decimal | None
    time_shares: list[TimeShare]


# ---- helpers ---------------------------------------------------------------------------------------


def _plan_out(plans: list) -> list[PlanOut]:
    return [PlanOut(id=p.id, text=p.text, outcome=p.outcome) for p in plans]


async def _report_out(session: AsyncSession, report: WorkReport) -> ReportOut:
    tz = await service.zone(session)
    employee = await employees.get(session, report.employee_id)
    previous = await service.find(session, report.employee_id, report.week_start - timedelta(days=7))
    ids = [report.id, *([previous.id] if previous else [])]
    plans, lines = await service.plans_of(session, ids), await service.projects_of(session, [report.id])
    picked = await service.tasks_of(session, [report.id])
    names = await projects.names(session, [x.project_id for x in lines.get(report.id, [])])
    prev_plans = plans.get(previous.id, []) if previous else []
    reviewer = (await auth.get_user(session, report.reviewed_by)).full_name if report.reviewed_by else None
    resolver = (await auth.get_user(session, report.help_resolved_by)).full_name if report.help_resolved_by else None
    return ReportOut(
        id=report.id,
        employee_id=report.employee_id,
        employee_name=employee.full_name,
        week_start=report.week_start,
        due_at=service.due_at(report.week_start, tz),
        status=report.status,
        done=report.done,
        plan_html=report.plan_html,
        blockers=report.blockers,
        need_help=report.need_help,
        help_resolved_at=report.help_resolved_at,
        help_resolved_by_name=resolver,
        week_rating=report.week_rating,
        submitted_at=report.submitted_at,
        late=report.late,
        manager_rating=report.manager_rating,
        reviewed_by_name=reviewer,
        reviewed_at=report.reviewed_at,
        version=report.version,
        projects=[
            ProjectLineOut(
                project_id=x.project_id,
                project_name=names.get(x.project_id, "?"),
                status=x.status,
                share=x.share,
                note=x.note,
                tasks=[_task_pick(t) for t in picked.get((report.id, x.project_id), [])],
            )
            for x in sorted(lines.get(report.id, []), key=lambda x: -(x.share or 0))
        ],
        plans=_plan_out(plans.get(report.id, [])),
        previous_plans=_plan_out(prev_plans),
        previous_plan_html=previous.plan_html if previous and prev_plans else "",
        completion=service.completion(prev_plans),
    )


async def _project_options(session: AsyncSession, user: CurrentUser) -> list[Ref]:
    ids = await projects.visible_project_ids(session, user)
    if not ids:
        return []
    rows = await session.execute(
        select(projects.Project.id, projects.Project.name)
        .where(projects.Project.id.in_(ids), projects.Project.status == "active")
        .order_by(projects.Project.name)
    )
    return [Ref(id=i, name=n) for i, n in rows.all()]


def _due_text(due: datetime) -> str:
    return f"{due.strftime('%A %H:%M')} ({due.tzinfo})"


def _parse_week(week: date | None, today: date) -> date:
    return service.week_of(week or today)


def _state(report: WorkReport | None, owed: bool) -> str:
    if report is not None and report.status == "submitted":
        return "late" if report.late else "submitted"
    if not owed:
        return "draft" if report is not None else "not_due"
    return "missing"


# ---- my report -------------------------------------------------------------------------------------


@router.get("/work-reports/mine", response_model=MyWeekOut)
async def my_week(
    week: date | None = None, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> MyWeekOut:
    employee = await service.own_employee(session, user)
    tz = await service.zone(session)
    this_week = service.week_of(datetime.now(tz).date())
    start = _parse_week(week, this_week)
    if start > this_week:
        raise ValidationFailed("That week hasn't started", errors=[field_error("week", "In the future")])
    report = await service.find(session, employee.id, start)
    previous = await service.find(session, employee.id, start - timedelta(days=7))
    # Last week's plan, about to be marked: read by AI now if it wasn't yet (saved before AI was set up).
    if await service.ensure_plan_read(session, previous):
        await session.commit()
    prev_plans = (await service.plans_of(session, [previous.id])).get(previous.id, []) if previous else []
    scope = await service.reviewed_ids(session, user)
    return MyWeekOut(
        employee_id=employee.id,
        week_start=start,
        this_week=this_week,
        due_at=service.due_at(start, tz),
        due_text=_due_text(service.due_at(start, tz)),
        report=await _report_out(session, report) if report else None,
        previous_plans=_plan_out(prev_plans),
        previous_plan_html=previous.plan_html if previous and prev_plans else "",
        previous_help=(
            await _report_out(session, previous)
            if previous and service.raised_help(previous) and previous.help_resolved_at is None
            else None
        ),
        daily_notes=[
            DailyNoteOut(day=n.day, text=n.text) for n in await service.daily_notes(session, employee.id, start)
        ],
        project_options=await _project_options(session, user),
        can_edit=report is None or report.manager_rating is None,
        reviews_others=scope is None or bool(scope),
        in_group=bool(await _groups_of(session, employee)),
    )


@router.put("/work-reports/mine/{week_start}", response_model=ReportOut)
async def save_my_report(
    week_start: date,
    body: ReportIn,
    background: BackgroundTasks,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ReportOut:
    """Save a draft, or submit (`submit: true`). A submitted report can still be edited until it is reviewed."""
    employee = await service.own_employee(session, user)
    draft = service.Draft(
        projects=[service.ProjectLine(p.project_id, p.status, p.share, p.note, p.task_ids) for p in body.projects],
        done=body.done,
        plans=[service.PlanLine(p.id, p.text) for p in body.plans],
        plan_html=body.plan_html,
        blockers=body.blockers,
        need_help=body.need_help,
        week_rating=body.week_rating,
        previous_outcomes={o.plan_id: o.outcome for o in body.previous_outcomes},
    )
    allowed = {r.id for r in await _project_options(session, user)}
    report = await service.save(
        session,
        user=user,
        employee=employee,
        week=week_start,
        version=body.version,
        draft=draft,
        submit=body.submit,
        allowed_projects=allowed,
    )
    await session.commit()
    if report.status == "submitted":
        # Who the work was for, for the Watchlist (mentions.py): read now, after the response, not at night.
        background.add_task(mentions.read_report, report.id)
    return await _report_out(session, report)


@router.get("/work-reports/mine/tasks", response_model=list[TaskPick])
async def task_choices(
    project_id: uuid.UUID,
    week_start: date | None = None,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[TaskPick]:
    """A project's tasks to pick on your weekly report: open ones, and those done since the week before; yours
    first."""
    employee = await service.own_employee(session, user)
    if project_id not in {r.id for r in await _project_options(session, user)}:
        raise Forbidden("Not one of your projects")
    tz = await service.zone(session)
    week = _parse_week(week_start, datetime.now(tz).date())
    since = datetime.combine(week - timedelta(days=7), datetime.min.time(), tz)
    rows = await tasks.pick_list(session, project_id, employee_id=employee.id, done_since=since)
    return [_task_pick(t) for t in rows]


@router.get("/work-reports/mine/history", response_model=list[HistoryRow])
async def my_history(
    user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> list[HistoryRow]:
    employee = await service.own_employee(session, user)
    rows = list(
        (
            await session.execute(
                select(WorkReport)
                .where(WorkReport.employee_id == employee.id)
                .order_by(WorkReport.week_start.desc())
                .limit(52)
            )
        ).scalars()
    )
    by_week = {r.week_start: r for r in rows}
    plans = await service.plans_of(session, [r.id for r in rows])
    counts = await service.comment_counts(session, [r.id for r in rows])
    out = []
    for r in rows:
        previous = by_week.get(r.week_start - timedelta(days=7))
        out.append(
            HistoryRow(
                id=r.id,
                week_start=r.week_start,
                status=r.status,
                late=r.late,
                week_rating=r.week_rating,
                manager_rating=r.manager_rating,
                need_help=r.need_help,
                blockers=bool(r.blockers.strip()),
                help_resolved=r.help_resolved_at is not None,
                completion=service.completion(plans.get(previous.id, [])) if previous else None,
                comments=counts.get(r.id, 0),
            )
        )
    return out


@router.put("/work-reports/daily/{day}", response_model=list[DailyNoteOut])
async def set_daily_note(
    day: date,
    body: DailyNoteIn,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[DailyNoteOut]:
    """Today's note (or an earlier day's); empty text removes it. Returns that week's notes."""
    employee = await service.own_employee(session, user)
    await service.set_daily_note(session, employee=employee, day=day, text=body.text)
    await session.commit()
    notes = await service.daily_notes(session, employee.id, service.week_of(day))
    return [DailyNoteOut(day=n.day, text=n.text) for n in notes]


# ---- reviewing -------------------------------------------------------------------------------------


@router.get("/work-reports/team", response_model=TeamOut)
async def team_week(
    week: date | None = None, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> TeamOut:
    """Everyone whose reports you review, for one week: who submitted, who is late or missing."""
    scope = await service.reviewed_ids(session, user)
    if scope is not None and not scope:
        raise Forbidden("No one reports to you")
    tz = await service.zone(session)
    this_week = service.week_of(datetime.now(tz).date())
    start = _parse_week(week, this_week)
    due = service.due_at(start, tz)
    started = await service.first_week(session)
    # Weeks before reports started being used are never "missing".
    passed = datetime.now(UTC) > due and started is not None and start >= started
    people = [
        e for e in await service.reporters(session, start) if (scope is None or e.id in scope) and e.user_id != user.id
    ]
    found = {r.employee_id: r for r in await service.reports_for(session, [e.id for e in people], [start])}
    ids = [r.id for r in found.values()]
    lines, counts = await service.projects_of(session, ids), await service.comment_counts(session, ids)
    names = await projects.names(session, list({x.project_id for v in lines.values() for x in v}))
    headlines = await insights.headlines(session, [e.id for e in people])
    rows = []
    for e in sorted(people, key=lambda e: e.full_name.lower()):
        r = found.get(e.id)
        submitted = r is not None and r.status == "submitted"
        mine = lines.get(r.id, []) if r else []
        rows.append(
            TeamRow(
                employee_id=e.id,
                employee_name=e.full_name,
                state=_state(r, passed),
                report_id=r.id if submitted and r else None,
                submitted_at=r.submitted_at if r else None,
                need_help=bool(r and r.need_help),
                # Their "Blockers / help needed" text: from a submitted report, or from a draft once they ticked
                # "I need help" (it was sent to the reviewer then). Other drafts stay private.
                help_note=(r.blockers.strip() or None) if r and (submitted or r.need_help) else None,
                help_resolved=bool(r and r.help_resolved_at),
                blocked=sum(1 for x in mine if x.status == "blocked") if submitted else 0,
                week_rating=r.week_rating if submitted and r else None,
                manager_rating=r.manager_rating if r else None,
                comments=counts.get(r.id, 0) if r else 0,
                projects=[names.get(x.project_id, "?") for x in mine] if submitted else [],
                headline=headlines.get(e.id),
            )
        )
    return TeamOut(
        week_start=start, this_week=this_week, due_at=due, due_text=_due_text(due), deadline_passed=passed, rows=rows
    )


# ---- the company's progress (company.py) -----------------------------------------------------------


class ProgressFigures(BaseModel):
    people: int  # with a report owed or written in the period
    owed: int
    submitted: int
    on_time: int
    missing: int
    submitted_rate: Decimal | None
    on_time_rate: Decimal | None
    completion: Decimal | None  # plan done, average of the marked weeks
    week_rating_avg: Decimal | None
    manager_rating_avg: Decimal | None
    help: int  # weeks someone asked for help
    at_risk: int  # project-weeks marked at risk
    blocked: int
    person_weeks: Decimal  # time on projects


class ProgressWeek(ProgressFigures):
    week_start: date
    current: bool  # in the period; else the period before
    in_progress: bool  # this week
    income: Decimal | None  # with money
    expenses: Decimal | None  # with money, for the whole company


class ProgressProject(BaseModel):
    project_id: uuid.UUID
    project_name: str
    people: int
    person_weeks: Decimal
    on_track: int
    at_risk: int
    blocked: int
    customer: bool
    income: Decimal | None  # with money
    income_per_week: Decimal | None
    verdict: str | None  # strong, fair, weak, no_income: against the middle customer project


class ProgressCarried(BaseModel):
    text: str
    first_week: date
    weeks: int
    state: str  # open, done, dropped


class ProgressPerson(BaseModel):
    employee_id: uuid.UUID
    name: str
    owed: int
    submitted: int
    on_time: int
    missing: int
    completion: Decimal | None
    completion_before: Decimal | None
    help: int
    blocked: int
    carried: list[ProgressCarried]  # tasks planned two weeks or more in the period
    revenue: Decimal | None  # credited to them, with money
    revenue_before: Decimal | None
    headline: str | None  # their own AI summary's line


class ProgressUnreported(BaseModel):
    project_name: str
    income: Decimal


class ProgressMoney(BaseModel):
    currency: str
    whole_company: bool  # income and expenses are the company's; else revenue credited to the department's people
    income: Decimal
    income_before: Decimal
    expenses: Decimal | None
    expenses_before: Decimal | None
    middle_per_week: Decimal | None
    unreported: list[ProgressUnreported]  # income from projects nobody reported time on


class ProgressArea(BaseModel):
    area: str
    note: str


class ProgressRisk(BaseModel):
    project: str
    why: str


class ProgressAttention(BaseModel):
    employee_id: uuid.UUID | None
    name: str
    why: str


class ProgressAnalysis(BaseModel):
    headline: str
    summary: str
    moving_forward: list[ProgressArea]
    stalled: list[ProgressArea]
    projects_at_risk: list[ProgressRisk]
    recurring_blockers: list[str]
    time: str
    attention: list[ProgressAttention]
    trend: str
    recommendations: list[str]
    model: str
    generated_at: datetime


class ProgressGroup(BaseModel):
    id: uuid.UUID
    name: str


class CompanyProgressOut(BaseModel):
    weeks: int
    department_id: uuid.UUID | None
    first_week: date
    last_week: date
    current: ProgressFigures
    previous: ProgressFigures
    series: list[ProgressWeek]  # both periods, oldest first
    projects: list[ProgressProject]  # this period, most time first
    people: list[ProgressPerson]
    money: ProgressMoney | None  # for those who see the company's finances
    available: bool  # AI is set up
    running: bool  # the analysis is being made
    stale: bool  # the reports changed since it was made (or there's none yet)
    error: str | None  # why the last attempt failed
    analysis: ProgressAnalysis | None
    # An employee's view: their group, without its group managers: its
    # income and its projects' but no expenses, no people table or ratings, and the analysis made for employees.
    staff: bool = False
    groups: list[ProgressGroup] = []  # in the employee's view: the groups they may pick from


def _everyone(user: CurrentUser) -> bool:
    """Whether they may see the company's progress; raises when not. Returns whether they see its money too."""
    if not user.can("work_reports.review", Scope.ALL):
        raise Forbidden("Only those who review everyone's reports see the company's progress")
    return user.can("reports.financial", Scope.ALL) or user.can("projects.read_financials", Scope.ALL)


async def _staff_groups(session: AsyncSession, user: CurrentUser) -> list[ProgressGroup] | None:
    """None for those who review everyone's reports (the full view). For every other employee, the groups whose
    progress they read (`_groups_of`). Raises when they may not read any: no employee record, left, or in no group.
    Contractors, freelancers and hired managers (restricted sign-ins) can't call it in the first place."""
    if user.can("work_reports.review", Scope.ALL):
        return None
    me = await employees.for_user(session, user.id)
    if me is None or me.status == "terminated":
        raise Forbidden("The company's progress is for the company's employees")
    groups = await _groups_of(session, me)
    if not groups:
        raise Forbidden("You aren't in a group, so there's no group progress for you")
    return groups


async def _groups_of(session: AsyncSession, me: employees.Employee) -> list[ProgressGroup]:
    """The groups whose progress an employee reads: the departments they manage, and their own department, each with
    its sub-departments. None when they're in no group and manage none."""
    tree = await employees.department_tree(session)
    managed = tree.topmost_managed(me.id) if await employees.is_department_manager(session, me) else []
    groups = [ProgressGroup(id=d.id, name=d.name) for d in managed]
    own = me.department_id
    if own is not None and own in tree.by_id and not any(own in tree.subtree(g.id) for g in groups):
        groups.append(ProgressGroup(id=own, name=tree.by_id[own].name))
    return groups


def _period(weeks: int) -> int:
    if weeks not in company.PERIODS:
        raise ValidationFailed("Pick 4, 8 or 12 weeks", errors=[field_error("weeks", "4, 8 or 12")])
    return weeks


def _figures(t: company.Totals) -> dict[str, Any]:
    return {
        "people": len(t.people),
        "owed": t.owed,
        "submitted": t.submitted,
        "on_time": t.on_time,
        "missing": t.missing,
        "submitted_rate": company.rate(t.submitted, t.owed),
        "on_time_rate": company.rate(t.on_time, t.owed),
        "completion": company.avg(t.completion),
        "week_rating_avg": company.avg(t.week_ratings),
        "manager_rating_avg": company.avg(t.manager_ratings),
        "help": t.help,
        "at_risk": t.at_risk,
        "blocked": t.blocked,
        "person_weeks": t.person_weeks.quantize(Decimal("0.1")),
    }


def _money(v: Decimal | None) -> Decimal | None:
    return None if v is None else v.quantize(Decimal("0.01"))


async def _company_out(
    session: AsyncSession, weeks: int, department_id: uuid.UUID | None, money: bool
) -> CompanyProgressOut:
    o = await company.overview(session, weeks, department_id, money=money)
    # A group's analysis is its people's, one for everyone who reads the group: made from what they may see (no group
    # manager), so it reads the same for administrators, the group's manager and its employees.
    row = await company.stored(session, weeks, department_id, money, staff=department_id is not None)
    read = o
    if department_id is not None:
        managers = await company.manager_ids(session)
        read = await company.overview(session, weeks, department_id, money=True, without=managers, expenses=False)
    heads = await insights.headlines(session, [p.employee.id for p in o.people])
    running = company.running(row, datetime.now(UTC))
    error = row.error if row and row.status == "failed" else None
    if row and row.status == "running" and not running:
        error = "The last analysis stopped before it finished: make it again"
    out = _progress_out(o, department_id, row, heads, running, error, await ai.config(session) is not None)
    return out.model_copy(update={"stale": company.is_stale(row, read)}) if read is not o else out


async def _staff_out(
    session: AsyncSession,
    user: CurrentUser,
    weeks: int,
    department_id: uuid.UUID | None,
    groups: list[ProgressGroup],
) -> CompanyProgressOut:
    """The employee's view: their group's figures with the income credited to its people, and the group's analysis
    (no group manager in it).
    Group managers are left out of the figures too, their own included, so a group's manager reads what its
    people read; only those who review a manager (the manager above, and administrators) see them."""
    hidden = await company.manager_ids(session) - (await service.reviewed_ids(session, user) or set())
    o = await company.overview(session, weeks, department_id, money=True, without=hidden)
    row = await company.stored(session, weeks, department_id, False, staff=True)
    out = _progress_out(o, department_id, row, {}, company.running(row, datetime.now(UTC)), None, False)
    blank = {"week_rating_avg": None, "manager_rating_avg": None}
    analysis = out.analysis
    return out.model_copy(
        update={
            "staff": True,
            "groups": groups,
            "stale": False,
            "people": [],
            "current": out.current.model_copy(update=blank),
            "previous": out.previous.model_copy(update=blank),
            "series": [w.model_copy(update={**blank, "expenses": None}) for w in out.series],
            "projects": [p.model_copy(update={"verdict": None}) for p in out.projects],
            "money": out.money.model_copy(update={"expenses": None, "expenses_before": None, "middle_per_week": None})
            if out.money
            else None,
            "analysis": ProgressAnalysis(
                **company.for_staff(
                    analysis.model_dump(exclude={"model", "generated_at"}),
                    o,
                    [e.full_name for e in await employees.by_ids(session, list(hidden))],
                ),
                model=analysis.model,
                generated_at=analysis.generated_at,
            )
            if analysis
            else None,
        }
    )


def _progress_out(
    o: company.Overview,
    department_id: uuid.UUID | None,
    row: CompanyInsight | None,
    heads: dict[uuid.UUID, str],
    running: bool,
    error: str | None,
    available: bool,
) -> CompanyProgressOut:
    m = o.money
    return CompanyProgressOut(
        weeks=o.weeks,
        department_id=department_id,
        first_week=o.first_week,
        last_week=o.last_week,
        current=ProgressFigures(**_figures(o.current)),
        previous=ProgressFigures(**_figures(o.previous)),
        series=[
            ProgressWeek(
                **_figures(w.totals),
                week_start=w.week,
                current=w.current,
                in_progress=w.in_progress,
                income=_money(w.income),
                expenses=_money(w.expenses),
            )
            for w in o.series
        ],
        projects=[
            ProgressProject(
                project_id=t.project_id,
                project_name=t.name,
                people=len(t.people),
                person_weeks=t.person_weeks.quantize(Decimal("0.1")),
                on_track=t.on_track,
                at_risk=t.at_risk,
                blocked=t.blocked,
                customer=t.customer,
                income=_money(t.income),
                income_per_week=t.per_week,
                verdict=t.verdict,
            )
            for t in o.projects
        ],
        people=[
            ProgressPerson(
                employee_id=p.employee.id,
                name=p.employee.full_name,
                owed=p.current.owed,
                submitted=p.current.submitted,
                on_time=p.current.on_time,
                missing=p.current.missing,
                completion=company.avg(p.current.completion),
                completion_before=company.avg(p.previous.completion),
                help=p.current.help,
                blocked=p.current.blocked,
                carried=[
                    ProgressCarried(text=c.text, first_week=c.first_week, weeks=c.weeks, state=c.state)
                    for c in p.carried
                ],
                revenue=_money(p.revenue),
                revenue_before=_money(p.revenue_before),
                headline=heads.get(p.employee.id),
            )
            for p in o.people
        ],
        money=(
            ProgressMoney(
                currency=m.currency,
                whole_company=m.whole_company,
                income=m.income.quantize(Decimal("0.01")),
                income_before=m.income_before.quantize(Decimal("0.01")),
                expenses=_money(m.expenses),
                expenses_before=_money(m.expenses_before),
                middle_per_week=_money(m.middle_per_week),
                unreported=[
                    ProgressUnreported(project_name=n, income=v.quantize(Decimal("0.01"))) for n, v in m.unreported
                ],
            )
            if m
            else None
        ),
        available=available,
        running=running,
        stale=company.is_stale(row, o),
        error=error,
        analysis=(
            ProgressAnalysis(**row.content, model=row.model, generated_at=row.generated_at)
            if row and row.content and row.generated_at
            else None
        ),
    )


@router.get("/work-reports/company", response_model=CompanyProgressOut)
async def company_progress(
    weeks: int = 8,
    department_id: uuid.UUID | None = None,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> CompanyProgressOut:
    """Everyone's weekly reports for a period, counted (with money for those who see the company's finances), and the
    AI analysis of them as last made. Every other employee gets the employee's view (`staff`) of their group."""
    groups = await _staff_groups(session, user)
    if groups is not None:
        picked = next((g.id for g in groups if g.id == department_id), groups[0].id)
        return await _staff_out(session, user, _period(weeks), picked, groups)
    return await _company_out(session, _period(weeks), department_id, _everyone(user))


@router.post("/work-reports/company/analysis", response_model=CompanyProgressOut)
async def make_company_analysis(
    background: BackgroundTasks,
    weeks: int = 8,
    department_id: uuid.UUID | None = None,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> CompanyProgressOut:
    """Makes the AI analysis again, in the background (`running` until it is done). A group's is one analysis that
    administrators, the group's manager and its employees all read (no group manager in it)."""
    money = _everyone(user)
    weeks = _period(weeks)
    if await ai.config(session) is None:
        raise ValidationFailed(
            "AI isn't set up", errors=[field_error("ai", "An administrator sets it up under Settings → AI")]
        )
    # A group's is its one analysis, for everyone who reads the group.
    staff = department_id is not None
    if await company.start(session, weeks, department_id, money and not staff, staff):
        await session.commit()
        background.add_task(company.run, weeks, department_id, money and not staff, staff)
    return await _company_out(session, weeks, department_id, money)


class BrowseWeek(BaseModel):
    report_id: uuid.UUID
    week_start: date
    status: str


class BrowseOut(BaseModel):
    employee_id: uuid.UUID
    people: list[Ref]  # whose reports you can open: you, then those you review with a submitted report
    weeks: list[BrowseWeek]  # the reports of `employee_id` you can open, newest first


@router.get("/work-reports/browse", response_model=BrowseOut)
async def browse(
    employee_id: uuid.UUID, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> BrowseOut:
    """For switching the report shown: the people you can open reports of, and the weeks of one of them."""
    await _person(session, user, employee_id)  # themselves, or someone whose reports they review
    me = await employees.for_user(session, user.id)
    scope = await service.reviewed_ids(session, user)
    others = select(WorkReport.employee_id).where(WorkReport.status == "submitted").distinct()
    if scope is not None:
        others = others.where(WorkReport.employee_id.in_(scope))
    # The one shown is listed even before their first submitted report.
    ids = {*(await session.execute(others)).scalars(), employee_id} - ({me.id} if me else set())
    names = await employees.names(session, list(ids))
    people = [Ref(id=i, name=n) for i, n in sorted(names.items(), key=lambda x: x[1].lower())]
    if me:
        people.insert(0, Ref(id=me.id, name=me.full_name))
    weeks = select(WorkReport).where(WorkReport.employee_id == employee_id).order_by(WorkReport.week_start.desc())
    if not me or employee_id != me.id:
        weeks = weeks.where(WorkReport.status == "submitted")
    return BrowseOut(
        employee_id=employee_id,
        people=people,
        weeks=[
            BrowseWeek(report_id=r.id, week_start=r.week_start, status=r.status)
            for r in (await session.execute(weeks)).scalars()
        ],
    )


@router.get("/work-reports/{report_id}", response_model=DetailOut)
async def report_detail(
    report_id: uuid.UUID, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> DetailOut:
    report, reviewer = await service.readable(session, user, report_id)
    comments = await service.comments(session, report.id)
    authors = {u: (await auth.get_user(session, u)).full_name for u in {c.author_id for c in comments}}
    return DetailOut(
        report=await _report_out(session, report),
        comments=[
            WeeklyCommentOut(
                id=c.id, author_id=c.author_id, author_name=authors[c.author_id], body=c.body, created_at=c.created_at
            )
            for c in comments
        ],
        daily_notes=[
            DailyNoteOut(day=n.day, text=n.text)
            for n in await service.daily_notes(session, report.employee_id, report.week_start)
        ],
        can_review=reviewer,
        is_author=not reviewer,
    )


@router.post("/work-reports/{report_id}/review", response_model=ReportOut)
async def review_report(
    report_id: uuid.UUID,
    body: ReviewIn,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ReportOut:
    report, reviewer = await service.readable(session, user, report_id)
    if not reviewer:
        raise Forbidden("Only their manager reviews a report")
    await service.review(session, user=user, report=report, rating=body.rating)
    await session.commit()
    return await _report_out(session, report)


class HelpResolvedIn(BaseModel):
    resolved: bool


@router.post("/work-reports/{report_id}/help", response_model=ReportOut)
async def resolve_help(
    report_id: uuid.UUID,
    body: HelpResolvedIn,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> ReportOut:
    """The author marks their blockers / help request resolved, or open again; their reviewer is told."""
    report, reviewer = await service.readable(session, user, report_id)
    if reviewer:
        raise Forbidden("Only they can mark their own blocker resolved")
    await service.resolve_help(session, user=user, report=report, resolved=body.resolved)
    await session.commit()
    return await _report_out(session, report)


@router.post("/work-reports/{report_id}/comments", response_model=WeeklyCommentOut, status_code=201)
async def comment_on_report(
    report_id: uuid.UUID,
    body: WeeklyCommentIn,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> WeeklyCommentOut:
    report, reviewer = await service.readable(session, user, report_id)
    if report.status != "submitted":
        raise ValidationFailed("Submit the report first", errors=[field_error("body", "The report is a draft")])
    comment = await service.add_comment(session, user=user, report=report, body=body.body, by_reviewer=reviewer)
    await session.commit()
    return WeeklyCommentOut(
        id=comment.id, author_id=user.id, author_name=user.full_name, body=comment.body, created_at=comment.created_at
    )


class InsightFocus(BaseModel):
    task: str
    why: str


class InsightOpen(BaseModel):
    task: str
    first_planned: str
    weeks_planned: int


class InsightOut(BaseModel):
    headline: str
    summary: str
    still_open: list[InsightOpen]
    suggested_focus: list[InsightFocus]
    prioritisation: str
    risks: list[str]
    model: str
    generated_at: datetime


class InsightState(BaseModel):
    available: bool  # AI is set up (Settings → AI)
    has_reports: bool  # there's something to summarise
    stale: bool  # their reports changed since the summary was made (or there's none yet)
    insight: InsightOut | None


async def _person(session: AsyncSession, user: CurrentUser, employee_id: uuid.UUID) -> Any:
    employee = await employees.get(session, employee_id)
    if employee.user_id != user.id and not await service.reviews(session, user, employee):
        raise Forbidden("Not someone whose reports you review")
    return employee


async def _insight_state(session: AsyncSession, employee_id: uuid.UUID) -> InsightState:
    today = await settings.today(session)
    found = await insights.current(session, employee_id)
    has_reports = bool(await insights.history(session, employee_id, today))
    return InsightState(
        available=await ai.config(session) is not None,
        has_reports=has_reports,
        stale=await insights.is_stale(session, found, employee_id, today),
        insight=InsightOut(**found.content, model=found.model, generated_at=found.generated_at) if found else None,
    )


@router.get("/work-reports/people/{employee_id}/insight", response_model=InsightState)
async def employee_insight(
    employee_id: uuid.UUID, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> InsightState:
    """The AI summary of their recent reports, as last made; `stale` says whether to make it again."""
    await _person(session, user, employee_id)
    return await _insight_state(session, employee_id)


@router.post("/work-reports/people/{employee_id}/insight", response_model=InsightState)
async def refresh_employee_insight(
    employee_id: uuid.UUID, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> InsightState:
    """Makes the AI summary again from their last weeks of reports (takes a few seconds)."""
    employee = await _person(session, user, employee_id)
    cfg = await ai.config(session)
    if cfg is None:
        raise ValidationFailed(
            "AI isn't set up", errors=[field_error("ai", "An administrator sets it up under Settings → AI")]
        )
    try:
        await insights.generate(session, cfg, employee, await settings.today(session))
    except ai.AiUnavailable as e:
        raise ValidationFailed(str(e), errors=[field_error("ai", str(e))]) from e
    await session.commit()
    return await _insight_state(session, employee_id)


@router.get("/work-reports/people/{employee_id}/trend", response_model=TrendOut)
async def employee_trend(
    employee_id: uuid.UUID,
    weeks: Annotated[int, Query(ge=4, le=52)] = 12,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> TrendOut:
    """One person's weeks: on time or not, plan completion, ratings, where their time went. Their own, or
    someone whose reports you review."""
    employee = await employees.get(session, employee_id)
    if employee.user_id != user.id and not await service.reviews(session, user, employee):
        raise Forbidden("Not someone whose reports you review")
    today = await settings.today(session)
    points = await service.trend(session, employee, today, weeks)
    ids = [p.report.id for p in points if p.report]
    lines = await service.projects_of(session, ids)
    names = await projects.names(session, list({x.project_id for v in lines.values() for x in v}))
    out_weeks: list[TrendWeek] = []
    for p in points:
        r = p.report
        submitted = r is not None and r.status == "submitted"
        out_weeks.append(
            TrendWeek(
                week_start=p.week,
                state="before" if r is None and not p.owed and p.week < service.week_of(today) else _state(r, p.owed),
                report_id=r.id if r and (submitted or employee.user_id == user.id) else None,
                week_rating=r.week_rating if submitted and r else None,
                manager_rating=r.manager_rating if r else None,
                completion=p.completion if submitted else None,
                # Asked as soon as it's saved (the reviewer is notified then), so a draft's request counts too.
                need_help=bool(r and r.need_help),
                blockers=bool(submitted and r and r.blockers.strip()),
                help_resolved=bool(r and r.help_resolved_at),
                blocked=[names.get(b, "?") for b in p.blocked] if submitted else [],
                shares=[
                    ProjectLineOut(
                        project_id=x.project_id,
                        project_name=names.get(x.project_id, "?"),
                        status=x.status,
                        share=x.share,
                        note=None,
                    )
                    for x in (lines.get(r.id, []) if submitted and r else [])
                ],
            )
        )
    owed = [w for w in out_weeks if w.state in ("submitted", "late", "missing")]
    sent = [w for w in owed if w.state != "missing"]

    def rate(part: int, whole: int) -> Decimal | None:
        return (Decimal(part) / whole).quantize(Decimal("0.01")) if whole else None

    def avg(values: list[int] | list[Decimal]) -> Decimal | None:
        return (
            (sum((Decimal(v) for v in values), Decimal(0)) / len(values)).quantize(Decimal("0.01")) if values else None
        )

    marked = [w.completion for w in out_weeks if w.completion is not None]
    reported = [w for w in out_weeks if w.shares]
    totals: dict[uuid.UUID, Decimal] = {}
    for w in reported:
        for s in w.shares:
            totals[s.project_id] = totals.get(s.project_id, Decimal(0)) + Decimal(s.share or 0)
    return TrendOut(
        employee_id=employee.id,
        employee_name=employee.full_name,
        weeks=out_weeks,
        on_time_rate=rate(sum(1 for w in owed if w.state == "submitted"), len(owed)),
        submitted_rate=rate(len(sent), len(owed)),
        completion_recent=avg(marked[-4:]),
        completion_before=avg(marked[-8:-4]),
        week_rating_avg=avg([w.week_rating for w in out_weeks if w.week_rating]),
        manager_rating_avg=avg([w.manager_rating for w in out_weeks if w.manager_rating]),
        time_shares=sorted(
            (
                TimeShare(
                    project_id=k, project_name=names.get(k, "?"), share=(v / len(reported)).quantize(Decimal("0.1"))
                )
                for k, v in totals.items()
            ),
            key=lambda t: -t.share,
        ),
    )
