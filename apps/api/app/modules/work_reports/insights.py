"""AI summary of one person's recent weekly reports: where they stand, what is still open, what to focus on next, how
they prioritise, and risks. Shown on their progress page (to them and their reviewers) and, as one line, in the team
view. Made from the last WEEKS weeks; kept until those reports change, so looking at it again costs nothing.

What is sent to the AI: the reports' text (what they did, their plans and how each item went, projects and their
status, blockers, ratings). Not the person's name.
"""

import hashlib
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import rich_text
from app.modules.ai import api as ai
from app.modules.employees import api as employees
from app.modules.projects import api as projects
from app.modules.tasks import api as tasks
from app.modules.work_reports import carryover, service
from app.modules.work_reports.models import WorkReport, WorkReportInsight

log = structlog.get_logger()

WEEKS = 8
TEXT_LIMIT = 2500  # per "What I did", so one long week can't crowd out the others
CARRIED_LIMIT = 12
OUTCOME = {"done": "done", "partly": "partly done", "not_done": "not done"}
STATUS = {"on_track": "on track", "at_risk": "at risk", "blocked": "blocked"}
TASKS_LIMIT = 15  # tasks named per project per week
TASK_STATE = {"backlog": "backlog", "todo": "to do", "in_progress": "in progress", "review": "review", "done": "done"}

# Raise when SYSTEM, SCHEMA or the facts change, so ratings in Settings → AI can be compared by version.
PROMPT_VERSION = "1"

SYSTEM = """You help a manager and an employee see where the employee's work stands, from the employee's own weekly \
reports. Be concrete, fair and brief: you summarise their reports, you don't grade the person.

The reports cover several weeks, oldest first. Each week has what they did, the projects they worked on, their plan \
for the following week, and how each plan item went (marked in the next week's report: done, partly done, not done, \
or not marked yet).

Write:
- headline: one sentence on where things stand this week.
- summary: 2-4 sentences on the last weeks: what moved forward, what didn't.
- still_open: tasks they planned that aren't done yet (not done, partly done, or carried from week to week), most \
important first, with the week they were first planned and how many weeks they appeared in a plan. Leave out tasks \
their later reports show as finished. At most 8. "Tasks planned several weeks running" is counted from the plans: \
for a task in it, take its first week and number of weeks from there, and include the ones still open.
- suggested_focus: up to 5 tasks for next week, most important first, each with a short reason taken from the \
reports (a deadline, a blocker, a task carried for weeks, a project at risk).
- prioritisation: 1-3 sentences on how they spend their time against what they plan: what gets done first, what \
keeps slipping.
- risks: up to 4 short points: repeated blockers, help they asked for, plans that keep slipping, projects at risk. \
An empty list if there are none.

Use only what the reports say; don't invent tasks, dates or numbers. Keep their names for projects, clients and \
tasks. Plain text, no markdown. Write in the reports' language."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "still_open": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "task": {"type": "string"},
                    "first_planned": {"type": "string"},
                    "weeks_planned": {"type": "integer"},
                },
                "required": ["task", "first_planned", "weeks_planned"],
                "additionalProperties": False,
            },
        },
        "suggested_focus": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"task": {"type": "string"}, "why": {"type": "string"}},
                "required": ["task", "why"],
                "additionalProperties": False,
            },
        },
        "prioritisation": {"type": "string"},
        "risks": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "summary", "still_open", "suggested_focus", "prioritisation", "risks"],
    "additionalProperties": False,
}


def _week_label(d: date) -> str:
    return f"week of {d.isoformat()}"


def _tasks_text(picked: list[tasks.TaskRef]) -> str:
    """The project's tasks they picked as worked on, with each task's state now."""
    if not picked:
        return ""
    shown = picked[:TASKS_LIMIT]
    more = f", and {len(picked) - len(shown)} more" if len(picked) > len(shown) else ""
    named = ", ".join(f"{t.title[:120]} ({TASK_STATE.get(t.status, t.status)})" for t in shown)
    return f" [tasks: {named}{more}]"


async def history(session: AsyncSession, employee_id: uuid.UUID, today: date) -> str:
    """Their last WEEKS weeks of reports as plain text, oldest first ("" when there are none)."""
    since = service.week_of(today) - timedelta(weeks=WEEKS - 1)
    reports = list(
        (
            await session.execute(
                select(WorkReport)
                .where(WorkReport.employee_id == employee_id, WorkReport.week_start >= since)
                .order_by(WorkReport.week_start)
            )
        ).scalars()
    )
    if not reports:
        return ""
    ids = [r.id for r in reports]
    plans, lines = await service.plans_of(session, ids), await service.projects_of(session, ids)
    picked = await service.tasks_of(session, ids)
    names = await projects.names(session, list({x.project_id for v in lines.values() for x in v}))
    out = [f"Today: {today.isoformat()} ({_week_label(service.week_of(today))})"]
    for r in reports:
        head = [r.status if r.status == "draft" else ("submitted late" if r.late else "submitted on time")]
        if r.week_rating:
            head.append(f"their rating of the week {r.week_rating}/5")
        if r.manager_rating:
            head.append(f"manager's rating {r.manager_rating}/5")
        out.append(f"\n## {_week_label(r.week_start).capitalize()} ({'; '.join(head)})")
        if lines.get(r.id):
            out.append(
                "Projects: "
                + "; ".join(
                    f"{names.get(x.project_id, '?')} ({STATUS.get(x.status, x.status)}"
                    + (f", {x.share}% of the week" if x.share is not None else "")
                    + (f": {x.note}" if x.note else "")
                    + ")"
                    + _tasks_text(picked.get((r.id, x.project_id), []))
                    for x in lines[r.id]
                )
            )
        done = rich_text.outline_of(r.done)  # its headings and sections kept
        if done:
            out.append(f"What they did:\n{done[:TEXT_LIMIT]}")
        items = plans.get(r.id, [])
        if items:
            out.append("Their plan for the following week, and how each item went:")
            out += [f"- [{OUTCOME.get(p.outcome or '', 'not marked yet')}] {rich_text.text_of(p.text)}" for p in items]
        if r.blockers.strip():
            out.append(f"Blockers: {r.blockers.strip()[:1000]}")
        if r.need_help:
            out.append("They asked their manager for help this week.")
        if (r.need_help or r.blockers.strip()) and r.help_resolved_at:
            out.append("They have since marked these blockers / this help request resolved.")
    found = carryover.carried(
        [carryover.Item(r.week_start, p.text, p.outcome) for r in reports for p in plans.get(r.id, [])],
        reports[-1].week_start,
    )
    if found:
        out.append("\n## Tasks planned several weeks running (counted from the plans above)")
        out += [f"- {carryover.describe(c)}" for c in found[:CARRIED_LIMIT]]
    return "\n".join(out)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def current(session: AsyncSession, employee_id: uuid.UUID) -> WorkReportInsight | None:
    return (
        (await session.execute(select(WorkReportInsight).where(WorkReportInsight.employee_id == employee_id)))
        .scalars()
        .first()
    )


async def is_stale(
    session: AsyncSession, insight: WorkReportInsight | None, employee_id: uuid.UUID, today: date
) -> bool:
    """True when their reports changed since the summary was made (or there's none)."""
    text = await history(session, employee_id, today)
    if not text:
        return False
    return insight is None or insight.input_hash != _hash(text)


async def generate(
    session: AsyncSession, cfg: ai.AiConfig, employee: employees.Employee, today: date
) -> WorkReportInsight | None:
    """Makes (or remakes) their summary. None when they have no reports yet. Raises ai.AiUnavailable."""
    text = await history(session, employee.id, today)
    if not text:
        return None
    answer = await ai.complete_json(
        cfg,
        system=SYSTEM,
        user=f"The weekly reports:\n{text}",
        schema=SCHEMA,
        max_tokens=8000,
        effort="medium",
        feature="weekly_summary",
        prompt_version=PROMPT_VERSION,
    )
    if not isinstance(answer, dict) or not isinstance(answer.get("headline"), str):
        raise ai.AiUnavailable("The AI service's answer wasn't a summary")
    content = {
        "headline": answer["headline"].strip()[:300],
        "summary": str(answer.get("summary", "")).strip()[:1500],
        "still_open": [
            {
                "task": str(x.get("task", ""))[:300],
                "first_planned": str(x.get("first_planned", ""))[:40],
                "weeks_planned": int(x.get("weeks_planned") or 1),
            }
            for x in (answer.get("still_open") or [])[:8]
            if isinstance(x, dict) and x.get("task")
        ],
        "suggested_focus": [
            {"task": str(x.get("task", ""))[:300], "why": str(x.get("why", ""))[:300]}
            for x in (answer.get("suggested_focus") or [])[:5]
            if isinstance(x, dict) and x.get("task")
        ],
        "prioritisation": str(answer.get("prioritisation", "")).strip()[:1000],
        "risks": [str(x)[:300] for x in (answer.get("risks") or [])[:4] if str(x).strip()],
    }
    insight = await current(session, employee.id)
    if insight is None:
        insight = WorkReportInsight(employee_id=employee.id, input_hash="", content={}, model="")
        session.add(insight)
    insight.input_hash, insight.content, insight.model = _hash(text), content, cfg.model
    insight.generated_at = datetime.now(UTC)
    await session.flush()
    log.info("ai.insight", employee_id=str(employee.id), model=cfg.model)
    return insight


async def headlines(session: AsyncSession, employee_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """The latest summary's headline per person, for the team view (as made, even if their reports changed since)."""
    if not employee_ids:
        return {}
    rows = await session.execute(
        select(WorkReportInsight.employee_id, WorkReportInsight.content).where(
            WorkReportInsight.employee_id.in_(employee_ids)
        )
    )
    return {e: str(c.get("headline", "")) for e, c in rows.all() if c.get("headline")}
