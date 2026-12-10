"""Weekly work reports (docs: the module's models.py).

Who reports: staff with a sign-in who are active that week and whose role gives them work_reports.submit ("Write a
weekly report every week": the Project Manager role by default, not the Employee role); hired managers, contractors
and freelancers don't. The employee record can make an exception for one person: Weekly report "Required" (whatever
their role) or "Not required".
Who reviews: the employee's manager ("Reports to" on their employee record); without one, everyone holding
work_reports.review (administrators). Reviewers see submitted reports, rate them and comment.
"""

import hashlib
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rich_text
from app.core.errors import Conflict, Forbidden, NotFound, PreconditionFailed, ValidationFailed, field_error
from app.modules.ai import api as ai
from app.modules.auth.api import CurrentUser
from app.modules.calendar import api as calendar
from app.modules.employees import api as employees
from app.modules.projects import api as projects
from app.modules.rbac import api as rbac
from app.modules.rbac.api import Scope
from app.modules.settings import api as settings
from app.modules.tasks import api as tasks
from app.modules.work_reports.models import (
    DailyNote,
    WorkReport,
    WorkReportComment,
    WorkReportPlan,
    WorkReportProject,
    WorkReportTask,
)

log = structlog.get_logger()

DUE_WEEKDAY = 4  # Friday
DUE_HOUR = 18  # "Friday evening", company time
REMIND_HOUR = 14  # the reminder to anyone who hasn't submitted yet, the afternoon it is due
MISSED_HOUR = 9  # Monday morning: last week's missing reports are reported to their reviewers
PLAN_TEXT_LIMIT = 2000  # a plan line's stored HTML (models.py)
COMPLETION = {"done": Decimal(1), "partly": Decimal("0.5"), "not_done": Decimal(0)}


def week_of(day: date) -> date:
    """The Monday of `day`'s week."""
    return day - timedelta(days=day.weekday())


def due_at(week: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(week + timedelta(days=DUE_WEEKDAY), time(DUE_HOUR), tzinfo=zone)


async def zone(session: AsyncSession) -> ZoneInfo:
    return ZoneInfo((await settings.get_company(session)).timezone)


# ---- who reports, who reviews -----------------------------------------------------------------------


SUBMIT = "work_reports.submit"


async def owes_reports(
    session: AsyncSession, employee: employees.Employee, reporting: set[uuid.UUID] | None = None
) -> bool:
    """Staff with a sign-in whose role has them write weekly reports, unless their record says otherwise.
    `reporting`: the users with that grant, when the caller checks many employees."""
    if employee.user_id is None or employee.status == "terminated" or employee.weekly_report == "exempt":
        return False
    if employee.weekly_report != "required":
        if reporting is None:
            reporting = await rbac.user_ids_granted(session, SUBMIT)
        if employee.user_id not in reporting:
            return False
    return not await employees.is_restricted(session, employee)


async def reporters(session: AsyncSession, week: date) -> list[employees.Employee]:
    """Who owes a report for `week`: staff who write them, working that week and not on leave."""
    reporting = await rbac.user_ids_granted(session, SUBMIT)
    out = []
    for e in await employees.active_in(session):
        employed = e.start_date <= week + timedelta(days=DUE_WEEKDAY) and (e.end_date is None or e.end_date >= week)
        if employed and e.status == "active" and await owes_reports(session, e, reporting):
            out.append(e)
    return out


async def reviewed_ids(session: AsyncSession, user: CurrentUser) -> set[uuid.UUID] | None:
    """The employees whose reports this user reviews; None means everyone. Those who report to them, and a department
    manager's whole group, nested departments included: they read and review it as an administrator does the
    company's. Notifications about a report still go only to its nearest reviewer (`reviewer_user_ids`)."""
    if user.can("work_reports.review", Scope.ALL):
        return None
    me = await employees.for_user(session, user.id)
    if me is None:
        return set()
    return await employees.direct_report_ids(session, me.id) | await employees.team_ids(session, me.id)


async def reviews(session: AsyncSession, user: CurrentUser, employee: employees.Employee) -> bool:
    if employee.user_id == user.id:
        return False
    scope = await reviewed_ids(session, user)
    return scope is None or employee.id in scope


async def reviewer_user_ids(session: AsyncSession, employee: employees.Employee) -> set[uuid.UUID]:
    if employee.reports_to_id:
        manager = await employees.get(session, employee.reports_to_id)
        if manager.user_id and manager.status != "terminated":
            return {manager.user_id}
    else:  # no "Reports to": their department's manager (docs/department-managers-plan.md, decision 5)
        dept_manager = await employees.department_manager_of(session, employee)
        if dept_manager is not None and dept_manager.user_id:
            return {dept_manager.user_id}
    return await rbac.user_ids_with(session, "work_reports.review") - {employee.user_id}


async def _notify(
    session: AsyncSession, users: set[uuid.UUID], *, kind: str, title: str, body: str | None, link: str, key: str
) -> None:
    for user_id in users:
        await calendar.notify(
            session,
            user_id=user_id,
            kind=kind,
            title=title,
            body=body[:2000] if body else None,
            link=link,
            dedupe_key=f"{key}:{user_id}",
        )


def _link(report: WorkReport) -> str:
    return f"/weekly-report/{report.id}"


def _week_label(week: date) -> str:
    return f"week of {week.strftime('%d %b %Y').lstrip('0')}"


# ---- reading ---------------------------------------------------------------------------------------


async def own_employee(session: AsyncSession, user: CurrentUser) -> employees.Employee:
    employee = await employees.for_user(session, user.id)
    if employee is None:
        raise NotFound("Your sign-in is not linked to an employee record")
    if not await owes_reports(session, employee):
        if employee.user_id is not None and not await employees.is_restricted(session, employee):
            scope = await reviewed_ids(session, user)
            if scope is None or scope:
                raise ReviewsOnly()
        raise Forbidden(
            "Weekly reports aren't required of you"
            if employee.weekly_report == "exempt"
            else "Your role doesn't include writing weekly reports"
        )
    return employee


class ReviewsOnly(Forbidden):
    """They don't write reports but review others': the page shows the team's reports instead."""

    code, title = "reviews_only", "You review weekly reports but don't write one"

    def __init__(self) -> None:
        super().__init__("Your role doesn't include writing weekly reports; you review your team's")


async def find(session: AsyncSession, employee_id: uuid.UUID, week: date) -> WorkReport | None:
    return (
        await session.execute(
            select(WorkReport).where(WorkReport.employee_id == employee_id, WorkReport.week_start == week)
        )
    ).scalar_one_or_none()


async def get(session: AsyncSession, report_id: uuid.UUID) -> WorkReport:
    report = await session.get(WorkReport, report_id)
    if report is None:
        raise NotFound("Report not found")
    return report


async def readable(session: AsyncSession, user: CurrentUser, report_id: uuid.UUID) -> tuple[WorkReport, bool]:
    """The report and whether `user` reviews it. Its author always sees it; reviewers once it is submitted."""
    report = await get(session, report_id)
    employee = await employees.get(session, report.employee_id)
    if employee.user_id == user.id:
        return report, False
    if report.status == "submitted" and await reviews(session, user, employee):
        return report, True
    raise NotFound("Report not found")


async def projects_of(session: AsyncSession, report_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[WorkReportProject]]:
    out: dict[uuid.UUID, list[WorkReportProject]] = defaultdict(list)
    if report_ids:
        rows = await session.execute(select(WorkReportProject).where(WorkReportProject.report_id.in_(report_ids)))
        for row in rows.scalars():
            out[row.report_id].append(row)
    return out


async def tasks_of(
    session: AsyncSession, report_ids: list[uuid.UUID]
) -> dict[tuple[uuid.UUID, uuid.UUID], list[tasks.TaskRef]]:
    """The tasks picked on these reports, by (report, project), in number order."""
    if not report_ids:
        return {}
    rows = (
        await session.execute(
            select(WorkReportTask.report_id, WorkReportTask.task_id).where(WorkReportTask.report_id.in_(report_ids))
        )
    ).all()
    refs = await tasks.refs(session, {t for _, t in rows})
    out: dict[tuple[uuid.UUID, uuid.UUID], list[tasks.TaskRef]] = defaultdict(list)
    for report_id, task_id in rows:
        if ref := refs.get(task_id):
            out[(report_id, ref.project_id)].append(ref)
    for v in out.values():
        v.sort(key=lambda r: r.number)
    return out


async def plans_of(session: AsyncSession, report_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[WorkReportPlan]]:
    out: dict[uuid.UUID, list[WorkReportPlan]] = defaultdict(list)
    if report_ids:
        rows = await session.execute(
            select(WorkReportPlan).where(WorkReportPlan.report_id.in_(report_ids)).order_by(WorkReportPlan.position)
        )
        for row in rows.scalars():
            out[row.report_id].append(row)
    return out


async def comments(session: AsyncSession, report_id: uuid.UUID) -> list[WorkReportComment]:
    rows = await session.execute(
        select(WorkReportComment).where(WorkReportComment.report_id == report_id).order_by(WorkReportComment.created_at)
    )
    return list(rows.scalars())


async def comment_counts(session: AsyncSession, report_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not report_ids:
        return {}
    rows = await session.execute(
        select(WorkReportComment.report_id, func.count())
        .where(WorkReportComment.report_id.in_(report_ids))
        .group_by(WorkReportComment.report_id)
    )
    return {r: n for r, n in rows.all()}


async def daily_notes(session: AsyncSession, employee_id: uuid.UUID, week: date) -> list[DailyNote]:
    rows = await session.execute(
        select(DailyNote)
        .where(DailyNote.employee_id == employee_id, DailyNote.day.between(week, week + timedelta(days=6)))
        .order_by(DailyNote.day)
    )
    return list(rows.scalars())


def completion(plans: list[WorkReportPlan]) -> Decimal | None:
    """Share of the planned lines done (partly counts half), over the lines marked so far."""
    marked = [COMPLETION[p.outcome] for p in plans if p.outcome]
    return (sum(marked, Decimal(0)) / len(marked)).quantize(Decimal("0.01")) if marked else None


# ---- writing ---------------------------------------------------------------------------------------


@dataclass
class ProjectLine:
    project_id: uuid.UUID
    status: str
    share: int | None
    note: str | None
    task_ids: list[uuid.UUID] = field(default_factory=list)  # tasks of the project worked on (optional)


@dataclass
class PlanLine:
    id: uuid.UUID | None
    text: str


@dataclass
class Draft:
    projects: list[ProjectLine]
    done: str
    plans: list[PlanLine]
    blockers: str
    need_help: bool
    week_rating: int | None
    previous_outcomes: dict[uuid.UUID, str | None]
    plan_html: str = ""  # the plan as written in the editor


def _validate(
    draft: Draft, allowed_projects: set[uuid.UUID], submit: bool, task_refs: dict[uuid.UUID, tasks.TaskRef]
) -> None:
    errors = []
    seen: set[uuid.UUID] = set()
    picked: set[uuid.UUID] = set()
    for i, line in enumerate(draft.projects):
        if line.project_id not in allowed_projects:
            errors.append(field_error(f"projects.{i}.project_id", "Not one of your projects"))
        if line.project_id in seen:
            errors.append(field_error(f"projects.{i}.project_id", "Listed twice"))
        seen.add(line.project_id)
        for t in line.task_ids:
            ref = task_refs.get(t)
            if ref is None or ref.project_id != line.project_id:
                errors.append(field_error(f"projects.{i}.task_ids", "A task that isn't on this project"))
            elif t in picked:
                errors.append(field_error(f"projects.{i}.task_ids", "A task listed twice"))
            picked.add(t)
    if sum(line.share or 0 for line in draft.projects) > 100:
        errors.append(field_error("projects", "The shares of time add up to more than 100%"))
    if submit and not rich_text.text_of(draft.done):
        errors.append(field_error("done", "Describe what you did this week", "required"))
    if errors:
        raise ValidationFailed("Please check the report", errors=errors)


async def save(
    session: AsyncSession,
    *,
    user: CurrentUser,
    employee: employees.Employee,
    week: date,
    version: int | None,
    draft: Draft,
    submit: bool,
    allowed_projects: set[uuid.UUID],
    now: datetime | None = None,
) -> WorkReport:
    now = now or datetime.now(UTC)
    tz = await zone(session)
    if week != week_of(week):
        raise ValidationFailed("A report week starts on a Monday", errors=[field_error("week_start", "Not a Monday")])
    if week > week_of(now.astimezone(tz).date()):
        raise ValidationFailed("That week hasn't started", errors=[field_error("week_start", "In the future")])
    report = await find(session, employee.id, week)
    if report is not None:
        if version is not None and report.version != version:
            raise PreconditionFailed()
        if report.manager_rating is not None:
            raise Conflict("This report has been reviewed and can no longer be changed")
    else:
        # Projects already on a report stay allowed, so a project that later closes doesn't block an edit.
        report = WorkReport(employee_id=employee.id, week_start=week, created_by=user.id)
        session.add(report)
    existing = (
        {p.project_id for p in (await projects_of(session, [report.id])).get(report.id, [])} if report.id else set()
    )
    task_refs = await tasks.refs(session, {t for p in draft.projects for t in p.task_ids})
    _validate(draft, allowed_projects | existing, submit or report.status == "submitted", task_refs)

    was_asking = report.need_help
    report.done = rich_text.clean(draft.done)  # rich text from the editor, cleaned (app/core/rich_text.py)
    # Kept only alongside items: with no plan lines it would reopen text that isn't part of the plan.
    report.plan_html = rich_text.clean(draft.plan_html) if any(rich_text.text_of(p.text) for p in draft.plans) else ""
    report.blockers = draft.blockers.strip()
    report.need_help = draft.need_help
    report.week_rating = draft.week_rating
    report.updated_by = user.id
    report.version = (report.version or 0) + 1
    newly_submitted = submit and report.status != "submitted"
    if newly_submitted:
        report.status = "submitted"
        report.submitted_at = now
        report.late = now > due_at(week, tz)
    await session.flush()

    await session.execute(delete(WorkReportProject).where(WorkReportProject.report_id == report.id))
    session.add_all(
        WorkReportProject(
            report_id=report.id,
            project_id=p.project_id,
            status=p.status,
            share=p.share,
            note=(p.note or "").strip() or None,
        )
        for p in draft.projects
    )
    await session.flush()  # the tasks point at their project line
    session.add_all(
        WorkReportTask(report_id=report.id, project_id=p.project_id, task_id=t)
        for p in draft.projects
        for t in p.task_ids
    )
    await _store_plan(session, report, draft.plans)
    await _save_previous_outcomes(session, employee, week, draft.previous_outcomes)
    await session.flush()

    if newly_submitted or (draft.need_help and not was_asking):
        reviewers = await reviewer_user_ids(session, employee)
        if newly_submitted:
            await _notify(
                session,
                reviewers,
                kind="work_report_submitted",
                title=f"{employee.full_name} submitted their weekly report" + (" (late)" if report.late else ""),
                body=_week_label(week).capitalize(),
                link=_link(report),
                key=f"work_report_submitted:{report.id}",
            )
        if draft.need_help and not was_asking:
            await _notify(
                session,
                reviewers,
                kind="work_report_help",
                title=f"{employee.full_name} needs help",
                body=report.blockers or "They switched on “need help” in their weekly report.",
                link=_link(report) if report.status == "submitted" else f"/employees/{employee.id}",
                key=f"work_report_help:{report.id}:{now.isoformat()}",
            )
    return report


# Raised when the AI is told to read plans differently: plans read before are read again the next time they're needed,
# unless an item is already marked (ensure_plan_read). 2: one item per line as written, no longer split into tasks.
PLAN_READING = "2"


def _plan_hash(plan_html: str) -> str:
    return hashlib.sha256(f"{PLAN_READING}\n{plan_html}".encode()).hexdigest()


async def _read_plan(session: AsyncSession, report: WorkReport) -> list[PlanLine] | None:
    """The plan's tasks as AI reads them, keeping the id (and any outcome) of an item it already had. None when AI
    isn't set up or couldn't read it: the plan's own lines are used then."""
    cfg = await ai.config(session)
    if cfg is None or not rich_text.text_of(report.plan_html):
        return None
    digest = _plan_hash(report.plan_html)
    try:
        items = await ai.extract_plan_items(cfg, report.plan_html)
    except ai.AiUnavailable as e:
        log.warning("work_reports.plan_ai_failed", report_id=str(report.id), error=str(e))
        report.plan_items_hash = f"x:{digest}"
        return None
    report.plan_items_hash = digest
    current = {p.text: p.id for p in (await plans_of(session, [report.id])).get(report.id, [])} if report.id else {}
    return [PlanLine(current.get(rich_text.clean_inline(t, PLAN_TEXT_LIMIT)), t) for t in items]


async def _store_plan(session: AsyncSession, report: WorkReport, lines: list[PlanLine]) -> None:
    """The plan's items: read by AI when it's set up (only when the plan changed since it was last read), otherwise
    the lines the person wrote, one item per line or bullet."""
    if not report.plan_html:
        report.plan_items_hash = None
        await _save_plans(session, report, lines)
        return
    if report.plan_items_hash == _plan_hash(report.plan_html):
        return  # read by AI already, and unchanged
    items = await _read_plan(session, report)
    if items is None:
        if not (report.plan_items_hash or "").startswith("x:"):
            report.plan_items_hash = None
        await _save_plans(session, report, lines)
    else:
        await _save_plans(session, report, items)


async def ensure_plan_read(session: AsyncSession, report: WorkReport | None) -> bool:
    """A plan saved before AI was set up (or before it could read it) is read now, the first time it's needed:
    when its items are about to be marked. Never once any item is marked. True when its items changed."""
    if report is None or not report.plan_html:
        return False
    digest = _plan_hash(report.plan_html)
    if report.plan_items_hash in (digest, f"x:{digest}"):
        return False
    plans = (await plans_of(session, [report.id])).get(report.id, [])
    if any(p.outcome for p in plans):
        return False
    items = await _read_plan(session, report)
    if items is None:
        return False
    await _save_plans(session, report, items)
    await session.flush()
    return True


async def _save_plans(session: AsyncSession, report: WorkReport, lines: list[PlanLine]) -> None:
    """Keep the lines that stay (and any outcome already given to them), add new ones, drop removed ones."""
    current = {p.id: p for p in (await plans_of(session, [report.id])).get(report.id, [])}
    keep: set[uuid.UUID] = set()
    position = 0
    for line in lines:
        text = rich_text.clean_inline(line.text, PLAN_TEXT_LIMIT)
        if not text:
            continue
        position += 1
        row = current.get(line.id) if line.id else None
        if row is None:
            session.add(WorkReportPlan(report_id=report.id, position=position, text=text))
        else:
            keep.add(row.id)
            row.position, row.text = position, text
    for plan_id, row in current.items():
        if plan_id not in keep:
            await session.delete(row)


async def _save_previous_outcomes(
    session: AsyncSession, employee: employees.Employee, week: date, outcomes: dict[uuid.UUID, str | None]
) -> None:
    """How last week's plan went, marked while writing this week's report."""
    if not outcomes:
        return
    previous = await find(session, employee.id, week - timedelta(days=7))
    plans = {p.id: p for p in (await plans_of(session, [previous.id])).get(previous.id, [])} if previous else {}
    for plan_id, outcome in outcomes.items():
        if plan_id not in plans:
            raise ValidationFailed(
                "Unknown plan line", errors=[field_error("previous_outcomes", "Not one of last week's plans")]
            )
        plans[plan_id].outcome = outcome


async def review(
    session: AsyncSession, *, user: CurrentUser, report: WorkReport, rating: int, now: datetime | None = None
) -> WorkReport:
    now = now or datetime.now(UTC)
    report.manager_rating = rating
    report.reviewed_by = user.id
    report.reviewed_at = now
    report.version += 1
    employee = await employees.get(session, report.employee_id)
    if employee.user_id:
        await _notify(
            session,
            {employee.user_id},
            kind="work_report_reviewed",
            title=f"{user.full_name} reviewed your weekly report: {rating}/5",
            body=_week_label(report.week_start).capitalize(),
            link=_link(report),
            key=f"work_report_reviewed:{report.id}:{now.isoformat()}",
        )
    await session.flush()
    return report


def raised_help(report: WorkReport) -> bool:
    """They wrote under "Blockers / help needed", or ticked "I need help"."""
    return report.need_help or bool(report.blockers.strip())


async def resolve_help(
    session: AsyncSession, *, user: CurrentUser, report: WorkReport, resolved: bool, now: datetime | None = None
) -> WorkReport:
    """The author marks their report's blockers / help request resolved (or open again). Their reviewers hear when
    it's resolved."""
    if not raised_help(report):
        raise ValidationFailed("This report raised no blockers or help request")
    if resolved == (report.help_resolved_at is not None):
        return report
    now = now or datetime.now(UTC)
    report.help_resolved_at = now if resolved else None
    report.help_resolved_by = user.id if resolved else None
    report.version += 1
    employee = await employees.get(session, report.employee_id)
    if resolved:
        await _notify(
            session,
            await reviewer_user_ids(session, employee),
            kind="work_report_help_resolved",
            title=f"{employee.full_name} marked their blockers / help request resolved",
            body=_week_label(report.week_start).capitalize(),
            link=_link(report),
            key=f"work_report_help_resolved:{report.id}:{now.isoformat()}",
        )
    await session.flush()
    return report


async def add_comment(
    session: AsyncSession, *, user: CurrentUser, report: WorkReport, body: str, by_reviewer: bool
) -> WorkReportComment:
    comment = WorkReportComment(report_id=report.id, author_id=user.id, body=body.strip())
    session.add(comment)
    await session.flush()
    employee = await employees.get(session, report.employee_id)
    if by_reviewer:
        recipients = {employee.user_id} if employee.user_id else set()
        title = f"{user.full_name} commented on your weekly report"
    else:
        # The employee's reply goes to their reviewers, and to anyone else who commented.
        others = {c.author_id for c in await comments(session, report.id)}
        recipients = (await reviewer_user_ids(session, employee) | others) - {user.id}
        title = f"{employee.full_name} replied on their weekly report"
    await _notify(
        session,
        recipients,
        kind="work_report_comment",
        title=title,
        body=comment.body,
        link=_link(report),
        key=f"work_report_comment:{comment.id}",
    )
    return comment


async def set_daily_note(session: AsyncSession, *, employee: employees.Employee, day: date, text: str) -> None:
    today = await settings.today(session)
    if day > today:
        raise ValidationFailed("That day hasn't come yet", errors=[field_error("day", "In the future")])
    note = (
        await session.execute(select(DailyNote).where(DailyNote.employee_id == employee.id, DailyNote.day == day))
    ).scalar_one_or_none()
    text = text.strip()
    if not text:
        if note is not None:
            await session.delete(note)
    elif note is None:
        session.add(DailyNote(employee_id=employee.id, day=day, text=text))
    else:
        note.text = text
    await session.flush()


# ---- the team's week, trends ------------------------------------------------------------------------


async def reports_for(session: AsyncSession, employee_ids: list[uuid.UUID], weeks: list[date]) -> list[WorkReport]:
    if not employee_ids or not weeks:
        return []
    rows = await session.execute(
        select(WorkReport).where(WorkReport.employee_id.in_(employee_ids), WorkReport.week_start.in_(weeks))
    )
    return list(rows.scalars())


@dataclass
class WeekPoint:
    week: date
    report: WorkReport | None
    owed: bool
    completion: Decimal | None  # of the plan for this week (made the week before)
    blocked: list[uuid.UUID]
    shares: dict[uuid.UUID, int]


async def trend(session: AsyncSession, employee: employees.Employee, today: date, weeks: int) -> list[WeekPoint]:
    """The last `weeks` weeks, newest last. A week is owed once it is over, from the week reports started."""
    this_week = week_of(today)
    start = await first_week(session)
    span = [this_week - timedelta(days=7 * k) for k in range(weeks - 1, -1, -1)]
    # One week more: the plans made the week before the first.
    found = {r.week_start: r for r in await reports_for(session, [employee.id], [span[0] - timedelta(days=7), *span])}
    ids = [r.id for r in found.values()]
    plans, projects = await plans_of(session, ids), await projects_of(session, ids)
    out = []
    for week in span:
        r = found.get(week)
        employed = employee.start_date <= week + timedelta(days=DUE_WEEKDAY) and (
            employee.end_date is None or employee.end_date >= week
        )
        lines = projects.get(r.id, []) if r else []
        before = found.get(week - timedelta(days=7))
        out.append(
            WeekPoint(
                week=week,
                report=r,
                owed=employed and start is not None and start <= week < this_week,
                # What was planned for this week (last week's plan lines), as marked in this week's report.
                completion=completion(plans.get(before.id, [])) if r and before else None,
                blocked=[p.project_id for p in lines if p.status == "blocked"],
                shares={p.project_id: p.share for p in lines if p.share},
            )
        )
    return out


# ---- worker jobs: the Friday reminder, Monday's missing reports --------------------------------------


@dataclass
class GroupReports:
    """A group's weekly reports at a glance (a department manager's dashboard and Group Brief)."""

    last_week: date  # the week whose reports are due by now
    missing: list[uuid.UUID]  # owed for last week and not submitted
    unreviewed: int  # submitted in the last REVIEW_WEEKS weeks, not reviewed yet
    help_open: int  # asked for help in the last REVIEW_WEEKS weeks, not marked resolved


REVIEW_WEEKS = 4


async def group_reports(session: AsyncSession, ids: set[uuid.UUID], today: date) -> GroupReports:
    """For these people (a manager's group, the manager left out by the caller): who missed last week's report,
    and the recent reports nobody reviewed or whose help request is still open."""
    last_week = week_of(today) - timedelta(weeks=1)
    started = await first_week(session)
    owed = [e.id for e in await reporters(session, last_week) if e.id in ids]
    submitted = set(
        (
            await session.execute(
                select(WorkReport.employee_id).where(
                    WorkReport.employee_id.in_(owed),
                    WorkReport.week_start == last_week,
                    WorkReport.status == "submitted",
                )
            )
        ).scalars()
    )
    missing = [i for i in owed if i not in submitted] if started is not None and last_week >= started else []
    recent = list(
        (
            await session.execute(
                select(WorkReport).where(
                    WorkReport.employee_id.in_(ids),
                    WorkReport.status == "submitted",
                    WorkReport.week_start >= week_of(today) - timedelta(weeks=REVIEW_WEEKS),
                )
            )
        ).scalars()
    )
    return GroupReports(
        last_week=last_week,
        missing=missing,
        unreviewed=sum(1 for r in recent if r.reviewed_at is None),
        help_open=sum(1 for r in recent if r.need_help and r.help_resolved_at is None),
    )


async def first_week(session: AsyncSession) -> date | None:
    """The week weekly reports started being used: the week the first one was written, company time. Weeks before
    it are never counted as missing, so the history doesn't fill with misses from before the feature existed."""
    first = (await session.execute(select(func.min(WorkReport.created_at)))).scalar_one_or_none()
    return week_of(first.astimezone(await zone(session)).date()) if first else None


async def unsubmitted(session: AsyncSession, week: date) -> list[employees.Employee]:
    people = await reporters(session, week)
    done = {
        r.employee_id for r in await reports_for(session, [e.id for e in people], [week]) if r.status == "submitted"
    }
    return [e for e in people if e.id not in done]


async def missing(session: AsyncSession, week: date) -> list[employees.Employee]:
    """Who owed a report for `week` and didn't submit one (none before reports started being used)."""
    start = await first_week(session)
    return await unsubmitted(session, week) if start is not None and week >= start else []


async def send_reminders(session: AsyncSession, now: datetime) -> int:
    """Every minute: on Friday afternoon, a reminder to anyone who hasn't submitted; from Monday morning, last
    week's missing reports go to the person and their reviewers. Each is sent once (dedupe keys)."""
    tz = await zone(session)
    local = now.astimezone(tz)
    week = week_of(local.date())
    sent = 0
    if local.weekday() == DUE_WEEKDAY and local.hour >= REMIND_HOUR and local < due_at(week, tz):
        for e in await unsubmitted(session, week):
            await _notify(
                session,
                {e.user_id} if e.user_id else set(),
                kind="work_report_due",
                title=f"Your weekly report is due today at {DUE_HOUR}:00",
                body="What you did, your projects, and your plan for next week.",
                link="/weekly-report",
                key=f"work_report_due:{week}:{e.id}",
            )
            sent += 1
    if local.weekday() in (0, 1) and local >= datetime.combine(week, time(MISSED_HOUR), tzinfo=tz):
        last = week - timedelta(days=7)
        for e in await missing(session, last):
            await _notify(
                session,
                await reviewer_user_ids(session, e),
                kind="work_report_missed",
                title=f"{e.full_name} didn't submit last week's report",
                body=_week_label(last).capitalize(),
                link="/weekly-report/team?week=" + last.isoformat(),
                key=f"work_report_missed:{last}:{e.id}",
            )
            await _notify(
                session,
                {e.user_id} if e.user_id else set(),
                kind="work_report_missed",
                title="Last week's report is missing",
                body="You can still submit it; it will be marked late.",
                link=f"/weekly-report?week={last.isoformat()}",
                key=f"work_report_missed_self:{last}:{e.id}",
            )
            sent += 1
    return sent


# ---- signals for the Watchlist ----------------------------------------------------------------------

WATCH_WEEKS = 8  # two runs of four weeks: recent against the four before
SLIP_POINTS = Decimal("0.25")  # plan completion fell by 25 percentage points or more
LOW_RATING = Decimal(2)


@dataclass
class Signal:
    employee_id: uuid.UUID
    name: str
    severity: str  # high, medium, low
    code: str
    title: str
    detail: str


def _avg(values: list[Decimal]) -> Decimal | None:
    return (sum(values, Decimal(0)) / len(values)).quantize(Decimal("0.01")) if values else None


async def watch_signals(session: AsyncSession, today: date) -> list[Signal]:
    """Weekly-report patterns worth a look: missed reports, a project blocked for weeks, plans slipping, and
    low ratings from the manager."""
    out: list[Signal] = []
    reporting = await rbac.user_ids_granted(session, SUBMIT)
    staff = [
        e
        for e in await employees.active_in(session)
        if e.status == "active" and await owes_reports(session, e, reporting)
    ]
    blocked_names: set[uuid.UUID] = set()
    per: list[tuple[employees.Employee, list[WeekPoint]]] = []
    for e in staff:
        points = [p for p in await trend(session, e, today, WATCH_WEEKS + 1) if p.owed]
        per.append((e, points))
        for p in points[-2:]:
            blocked_names.update(p.blocked)
    project_names = await projects.names(session, list(blocked_names))

    for e, points in per:
        if not points:
            continue
        last4 = points[-4:]
        missed = [p for p in last4 if p.report is None or p.report.status != "submitted"]
        if points[-1] in missed:
            many = len(missed) >= 2
            out.append(
                Signal(
                    e.id,
                    e.full_name,
                    "high" if many else "medium",
                    "report_missing",
                    f"Missed {len(missed)} of the last {len(last4)} weekly reports" if many else "No report last week",
                    f"{e.full_name} hasn't submitted the report for the {_week_label(points[-1].week)}.",
                )
            )
        if len(points) >= 2:
            a, b = points[-2], points[-1]
            for project_id in set(a.blocked) & set(b.blocked):
                out.append(
                    Signal(
                        e.id,
                        e.full_name,
                        "medium",
                        "blocked_weeks",
                        f"Blocked on {project_names.get(project_id, 'a project')} for 2 weeks",
                        f"{e.full_name} reported {project_names.get(project_id, 'a project')} as blocked in both of"
                        " their last two reports.",
                    )
                )
        marked = [p for p in points if p.completion is not None]
        recent, before = marked[-4:], marked[-8:-4]
        now_rate, usual_rate = (
            _avg([p.completion for p in recent if p.completion is not None]),
            _avg([p.completion for p in before if p.completion is not None]),
        )
        slipping = now_rate is not None and usual_rate is not None and usual_rate - now_rate >= SLIP_POINTS
        if len(recent) >= 3 and len(before) >= 3 and slipping:
            out.append(
                Signal(
                    e.id,
                    e.full_name,
                    "medium",
                    "plans_slipping",
                    "Completing fewer of their plans",
                    f"{e.full_name} completed {now_rate:.0%} of planned work over their last {len(recent)} reports,"
                    f" against {usual_rate:.0%} before.",
                )
            )
        ratings = [Decimal(p.report.manager_rating) for p in last4 if p.report and p.report.manager_rating]
        rating = _avg(ratings)
        if len(ratings) >= 2 and rating is not None and rating <= LOW_RATING:
            out.append(
                Signal(
                    e.id,
                    e.full_name,
                    "medium",
                    "low_rating",
                    "Low manager ratings",
                    f"{e.full_name}'s weekly reports averaged {rating:.1f}/5 from their manager over the last"
                    f" {len(ratings)} reviews.",
                )
            )
    return out


# ---- time per project, company-wide (Reports → Project Effectiveness) -------------------------------


@dataclass
class ProjectTime:
    """Part of one person's week spent on one project, from their submitted weekly report (1 = the whole week)."""

    employee_id: uuid.UUID
    project_id: uuid.UUID
    week_start: date
    weeks: Decimal


def split_week(shares: list[int | None]) -> list[Decimal]:
    """Each project's part of the week from the shares given in one report (percent). Projects without a share split
    what the others leave, evenly (the whole week when none has one); shares adding up to over 100 are scaled down."""
    given = sum(s for s in shares if s is not None)
    blanks = sum(1 for s in shares if s is None)
    rest = max(Decimal(100) - given, Decimal(0)) / blanks if blanks else Decimal(0)
    parts = [Decimal(s) if s is not None else rest for s in shares]
    total = sum(parts, Decimal(0))
    scale = Decimal(100) / total if total > 100 else Decimal(1)
    return [(p * scale / 100).quantize(Decimal("0.0001")) for p in parts]


async def time_by_project(session: AsyncSession, date_from: date, date_to: date) -> list[ProjectTime]:
    """Every submitted report's projects, for weeks starting in the range, with each one's part of the week."""
    reports = list(
        (
            await session.execute(
                select(WorkReport).where(
                    WorkReport.status == "submitted", WorkReport.week_start.between(date_from, date_to)
                )
            )
        ).scalars()
    )
    lines = await projects_of(session, [r.id for r in reports])
    out = []
    for r in reports:
        rows = lines.get(r.id, [])
        for row, part in zip(rows, split_week([x.share for x in rows]), strict=True):
            if part > 0:
                out.append(ProjectTime(r.employee_id, row.project_id, r.week_start, part))
    return out
