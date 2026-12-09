"""The AI's reading of one Watchlist finding (Reports → Watchlist → Explain): what is probably behind it and what to
do next, from what the ERP knows around it.

What the AI reads: the finding (its figures, evidence, note and how often it came back), the other findings about the
same subject, and around the subject:
- a project: its status, customer, dates, contract value and budget, milestones, payments, and what weekly reports
  said about it in the last weeks;
- a customer: their payments, their projects, and what weekly reports said about them or their projects;
- an employee: their last months (revenue credited, salary earned) and the projects their weekly reports name.
People are sent as "Person N", never by name; names are put back in the answer. Kept on the finding until asked again.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.core.errors import NotFound, ValidationFailed, field_error
from app.modules.ai import api as ai
from app.modules.auth.api import CurrentUser, require
from app.modules.employees import api as employees
from app.modules.payments import api as payments
from app.modules.projects import api as projects
from app.modules.reporting import findings
from app.modules.reporting.aitext import Masker, clip
from app.modules.reporting.findings import Explanation, stored
from app.modules.reporting.models import WatchlistFinding
from app.modules.reporting.people import _months
from app.modules.settings import api as settings
from app.modules.work_reports import api as work_reports

router = APIRouter(tags=["reports"])
Report = Depends(require("reports.financial"))

REPORT_WEEKS = 8  # weekly reports read around the subject
PAYMENTS_SHOWN = 12
QUOTES_SHOWN = 16

# Raise when SYSTEM, SCHEMA or the facts change, so ratings in Settings → AI can be compared by version.
PROMPT_VERSION = "2"

SYSTEM = """You help a company's management look into one finding of their Watchlist: something about an employee, \
a customer or a project that left its usual pattern. You get the finding with its figures, and what the company's \
records say around it: payments, projects, milestones, and lines from staff's weekly reports.

Say what is most probably behind it, and what to do about it:
- summary: one or two sentences: what is happening, in plain words.
- likely_causes: up to 3, most likely first. Each: the cause, the evidence for it from what you were given (quote \
dates, amounts, report lines), and how likely it is ("likely" or "possible"). An innocent reason (a client who pays \
at the end of a milestone, a holiday, a project on hold) counts as much as a worrying one.
- next_steps: up to 3 concrete steps, most useful first, each naming who should do what: a person as they appear \
in what you were given (e.g. "Person 2"), or else a role ("Finance", "the project manager", "the account owner"). \
Never put a "Person N" label on someone the records don't show.
- questions: up to 3 questions to ask, and whom, that would settle what is going on.
- urgency: "act_now" (money or a client at real risk), "this_week", or "watch" (probably fine; check again later).

Use only what you were given; never invent payments, dates, people or projects. When the records don't explain it, \
say so and make finding out the first step. People appear only as "Person N": refer to them only that way. Plain \
text, no markdown. Write in English unless the reports are in another language."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "likely_causes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "cause": {"type": "string"},
                    "evidence": {"type": "string"},
                    "likelihood": {"type": "string", "enum": ["likely", "possible"]},
                },
                "required": ["cause", "evidence", "likelihood"],
                "additionalProperties": False,
            },
        },
        "next_steps": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "string"}},
        "urgency": {"type": "string", "enum": ["act_now", "this_week", "watch"]},
    },
    "required": ["summary", "likely_causes", "next_steps", "questions", "urgency"],
    "additionalProperties": False,
}


def content_of(answer: Any, masker: Masker) -> dict[str, Any]:
    """The answer checked and trimmed, with people's names put back."""
    if not isinstance(answer, dict) or not isinstance(answer.get("summary"), str):
        raise ai.AiUnavailable("The AI service's answer wasn't an explanation")
    causes = [
        {
            "cause": clip(c.get("cause"), 300),
            "evidence": clip(c.get("evidence"), 600),
            "likelihood": c.get("likelihood") if c.get("likelihood") in ("likely", "possible") else "possible",
        }
        for c in (answer.get("likely_causes") or [])[:3]
        if isinstance(c, dict) and c.get("cause")
    ]
    urgency = answer.get("urgency")
    return masker.unmask_all(
        {
            "summary": clip(answer["summary"], 600),
            "likely_causes": causes,
            "next_steps": [clip(x, 400) for x in (answer.get("next_steps") or [])[:3] if str(x).strip()],
            "questions": [clip(x, 400) for x in (answer.get("questions") or [])[:3] if str(x).strip()],
            "urgency": urgency if urgency in ("act_now", "this_week", "watch") else "this_week",
        }
    )


# ---- what the AI reads ----------------------------------------------------------------------------


def _money(v: Any, base: str) -> str:
    return "—" if v is None else f"{v:,.2f} {base}"


async def facts(session: AsyncSession, row: WatchlistFinding, today: date) -> tuple[str, Masker]:
    base = (await settings.base_currency(session)).code
    staff = await employees.active_in(session)
    people = [(e.id, e.full_name) for e in staff]
    subject = row.subject_id
    kind = row.kind
    project_name = (await projects.names(session, [subject])).get(subject) if subject else None
    party_name = (await lookup.resolve(session, "party", [subject])).get(subject) if subject else None
    employee_name = (await employees.names(session, [subject])).get(subject) if subject else None
    if employee_name and subject not in {p for p, _ in people}:
        people.append((subject, employee_name))  # type: ignore[arg-type]
    masker = Masker(people)

    out = [
        f"Today: {today.isoformat()}. Money is in {base}.",
        "",
        "The finding:",
        f"- about: {kind} · {row.subject}",
        f"- {row.title}. {row.detail}",
        f"- severity: {row.severity}; flagged since {row.first_seen.isoformat()}, last seen "
        f"{row.last_seen.isoformat()}",
    ]
    if row.usual is not None or row.now is not None:
        out.append(
            f"- usual: {row.usual if row.usual is not None else '—'}; now: {row.now if row.now is not None else '—'}"
        )
    if row.note:
        out.append(f"- note from management: {row.note}")
    history = [h for h in await findings.history(session, subject_id=subject) if h.id != row.id] if subject else []
    if history:
        out += ["", "Other findings about the same subject (newest first):"]
        out += [
            f"- {h.title} ({h.severity}): {h.detail} Flagged {h.first_seen.isoformat()} to "
            f"{h.resolved_on.isoformat() if h.resolved_on else 'now'}" + (f"; note: {h.note}" if h.note else "")
            for h in history[:10]
        ]

    since = today - timedelta(weeks=REPORT_WEEKS)
    if project_name:
        out += ["", *await _project(session, subject, base, today)]  # type: ignore[arg-type]
        out += await _reports(session, since, masker, project_ids={subject})  # type: ignore[arg-type]
    elif party_name:
        out += ["", *await _customer(session, subject, party_name, base, today)]  # type: ignore[arg-type]
        own = {
            p.id
            for p in (
                await session.execute(projects.list_stmt(q=None, status=None, customer_party_id=subject, only_ids=None))
            ).scalars()
        }
        out += await _reports(session, since, masker, project_ids=own, customer_ids={subject})  # type: ignore[arg-type]
    elif employee_name:
        months = await _months(session, subject, today)  # type: ignore[arg-type]
        out += ["", "Their months (salary periods, oldest first; * still in progress):"]
        out += [
            f"- {m.label}{'*' if m.in_progress else ''}: revenue credited {_money(m.revenue, base)}, expenses tagged "
            f"{_money(m.expenses, base)}, salary earned {_money(m.salary, base)}"
            for m in months
        ]
        out += await _reports(session, since, masker, employee_id=subject)
    return masker.mask("\n".join(out)), masker


async def _project(session: AsyncSession, project_id: uuid.UUID, base: str, today: date) -> list[str]:
    p = await projects.get(session, project_id)
    customer = (
        (await lookup.resolve(session, "party", [p.customer_party_id])).get(p.customer_party_id)
        if p.customer_party_id
        else None
    )
    out = [
        f"The project {p.name}: status {p.status}, priority {p.priority}"
        + (f", customer {customer}" if customer else ", internal (no customer)")
        + (f", started {p.start_date.isoformat()}" if p.start_date else "")
        + (f", deadline {p.deadline.isoformat()}" if p.deadline else "")
        + (f", contract value {p.contract_value:,.2f} {p.currency}" if p.contract_value else "")
        + (f", budget {p.budget:,.2f} {p.currency}" if p.budget else "")
        + "."
    ]
    stones = await projects.milestones(session, project_id)
    if stones:
        out.append("Milestones:")
        out += [
            f"- {m.name}: {m.status}" + (f", due {m.due_date.isoformat()}" if m.due_date else "") for m in stones[:12]
        ]
    paid = sorted(
        (day, total)
        for pid, day, total in await payments.project_daily_income(
            session, date_from=today - timedelta(days=730), date_to=today
        )
        if pid == project_id
    )
    out.append(
        f"Payments received for it (last {PAYMENTS_SHOWN}, oldest first):" if paid else "No payments received for it."
    )
    out += [f"- {d.isoformat()}: {_money(a, base)}" for d, a in paid[-PAYMENTS_SHOWN:]]
    return out


async def _customer(session: AsyncSession, party_id: uuid.UUID, name: str, base: str, today: date) -> list[str]:
    rows = await payments.party_daily_totals(
        session, direction="receive", date_from=today - timedelta(days=730), date_to=today, exclude_owner=True
    )
    paid = sorted((day, total) for party, day, _n, total in rows if party == party_id)
    out = [f"The customer {name}."]
    out.append(f"Their payments (last {PAYMENTS_SHOWN}, oldest first):" if paid else "No payments from them.")
    out += [f"- {d.isoformat()}: {_money(a, base)}" for d, a in paid[-PAYMENTS_SHOWN:]]
    own = list(
        (await session.execute(projects.list_stmt(q=None, status=None, customer_party_id=party_id, only_ids=None)))
        .scalars()
        .all()
    )
    if own:
        out.append("Their projects:")
        out += [
            f"- {p.name}: {p.status}" + (f", deadline {p.deadline.isoformat()}" if p.deadline else "") for p in own[:12]
        ]
    return out


async def _reports(
    session: AsyncSession,
    since: date,
    masker: Masker,
    *,
    project_ids: set[uuid.UUID] | None = None,
    customer_ids: set[uuid.UUID] | None = None,
    employee_id: uuid.UUID | None = None,
) -> list[str]:
    """What weekly reports since `since` said about the subject, newest first."""
    seen = await work_reports.work_seen(session, since)
    names = await projects.names(session, list({p for s in seen for p in s.project_ids}))
    lines: list[str] = []
    for s in sorted(seen, key=lambda x: x.week_start, reverse=True):
        who = masker.label(s.employee_id)
        if employee_id is not None:
            if s.employee_id != employee_id:
                continue
            worked = ", ".join(sorted(names.get(p, "?") for p in s.project_ids)) or "no project named"
            lines.append(f"- week of {s.week_start.isoformat()}: {worked}")
            continue
        hits = (s.project_ids & (project_ids or set())) | (s.customer_ids & (customer_ids or set()))
        for ref in hits:
            quote = s.quotes.get(ref, "")
            lines.append(f"- week of {s.week_start.isoformat()}, {who}" + (f': "{clip(quote, 300)}"' if quote else ""))
    if not lines:
        return ["", f"Weekly reports of the last {REPORT_WEEKS} weeks don't mention it."]
    return ["", f"From weekly reports of the last {REPORT_WEEKS} weeks (newest first):", *lines[:QUOTES_SHOWN]]


# ---- the endpoint ---------------------------------------------------------------------------------


async def explain_row(session: AsyncSession, cfg: ai.AiConfig, row: WatchlistFinding, today: date) -> Explanation:
    text, masker = await facts(session, row, today)
    answer = await ai.complete_json(
        cfg,
        system=SYSTEM,
        user=text,
        schema=SCHEMA,
        max_tokens=4000,
        effort="medium",
        feature="watchlist_explain",
        prompt_version=PROMPT_VERSION,
    )
    row.explanation = {**content_of(answer, masker), "prompt_version": PROMPT_VERSION}
    row.explained_at, row.explain_model = datetime.now(UTC), cfg.model
    await session.flush()
    out = stored(row)
    assert out is not None
    return out


@router.post("/reports/watchlist/findings/{finding_id}/explain", response_model=Explanation)
async def explain_finding(
    finding_id: uuid.UUID, _: CurrentUser = Report, session: AsyncSession = Depends(get_session)
) -> Explanation:
    """Ask the AI what is probably behind a finding and what to do next (takes a few seconds). Kept on the finding."""
    row = await session.get(WatchlistFinding, finding_id)
    if row is None:
        raise NotFound("Finding not found")
    cfg = await ai.config(session)
    if cfg is None:
        raise ValidationFailed(
            "AI isn't set up", errors=[field_error("ai", "An administrator sets it up under Settings → AI")]
        )
    try:
        out = await explain_row(session, cfg, row, await settings.today(session))
    except ai.AiUnavailable as e:
        raise ValidationFailed(str(e), errors=[field_error("ai", str(e))]) from e
    await session.commit()
    return out
