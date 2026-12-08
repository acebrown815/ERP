"""One project's history (Projects → a project → Overview): when it was created and started, its status changes,
every customer payment, milestones and the deadline, and when the next payment can be expected.

The next payment is the project's own rhythm (watchlist.analyse): the last payment plus the usual gap between
payments, for about the usual amount. Two payments give a rough guess; three or more a steady one. Restricted access
(hired managers) sees the work, never the money: no payments and no forecast."""

import uuid
from datetime import UTC, date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.modules.audit import api as audit
from app.modules.auth.api import CurrentUser, require
from app.modules.payments import api as payments
from app.modules.projects import api as projects
from app.modules.rbac.api import Scope
from app.modules.reporting.periods import ZERO
from app.modules.reporting.watchlist import MIN_ACTIVE, analyse
from app.modules.settings import api as settings
from app.modules.tasks import api as tasks

router = APIRouter(tags=["projects"])

Kind = Literal["created", "started", "status", "payment", "milestone", "deadline", "expected_payment"]
Tone = Literal["default", "success", "warning", "danger", "muted"]
STATUS_LABEL = {
    "planned": "Planned",
    "active": "Active",
    "on_hold": "On hold",
    "completed": "Completed",
    "cancelled": "Cancelled",
}
TONES: dict[str, Tone] = {"completed": "success", "cancelled": "danger", "on_hold": "warning"}
FLOOR = Decimal(100)  # smallest change in amounts worth calling out


class HistoryEvent(BaseModel):
    date: date
    kind: Kind
    title: str
    detail: str | None = None
    upcoming: bool = False
    amount: Decimal | None = None  # payments: as received
    currency: str | None = None
    base_amount: Decimal | None = None  # payments and the forecast: in the base currency
    href: str | None = None
    tone: Tone = "default"


class PaymentForecast(BaseModel):
    payments: int  # days with a payment
    total_base: Decimal
    first_payment: date
    last_payment: date
    usual_gap_days: int | None  # median days between payments
    typical_amount: Decimal | None  # median of the recent payments (base currency)
    next_expected: date | None
    days_late: int
    confidence: Literal["rough", "steady"] | None  # rough: two payments only
    status: str  # watchlist status: steady, new, late, slowing, dropping, smaller, larger, faster, ...


class ProjectHistoryOut(BaseModel):
    base_currency: str
    today: date
    money_visible: bool
    # Upcoming first (soonest last, nearest today), then the past, newest first.
    events: list[HistoryEvent]
    forecast: PaymentForecast | None
    forecast_note: str | None  # why there is no next date, when there isn't one


def _money(v: Decimal, cur: str) -> str:
    return f"{v:,.2f} {cur}"


@router.get("/projects/{project_id}/history", response_model=ProjectHistoryOut)
async def project_history(
    project_id: uuid.UUID,
    user: CurrentUser = Depends(require("projects.read", Scope.PROJECT)),
    session: AsyncSession = Depends(get_session),
) -> ProjectHistoryOut:
    project = await projects.get(session, project_id)
    await projects.ensure_visible(session, user, "projects.read", project)
    today = await settings.today(session)
    base = (await settings.base_currency(session)).code
    money = not user.restricted
    events: list[HistoryEvent] = []

    # Created, and every status change, from the audit trail.
    rows = await audit.entity_history(
        session, entity_type="project", entity_id=project.id, actions=("project.created", "project.updated")
    )
    actors = await lookup.resolve(session, "user", (r.actor_user_id for r in rows))
    created = next((r for r in rows if r.action == "project.created"), None)
    by = f"by {actors[created.actor_user_id]}" if created and created.actor_user_id in actors else None
    events.append(
        HistoryEvent(
            date=created.at.astimezone(UTC).date() if created else project.created_at.date(),
            kind="created",
            title="Added to the ERP",
            detail=by,
            tone="muted",
        )
    )
    for r in rows:
        after, before = r.after or {}, r.before or {}
        if r.action != "project.updated" or "status" not in after:
            continue
        new, old = after["status"], before.get("status")
        who = actors.get(r.actor_user_id) if r.actor_user_id else None
        tone: Tone = TONES.get(new, "default")
        events.append(
            HistoryEvent(
                date=r.at.astimezone(UTC).date(),
                kind="status",
                title=f"{STATUS_LABEL.get(new, new)}",
                detail=" · ".join(
                    x for x in (f"was {STATUS_LABEL.get(old, old)}" if old else None, f"by {who}" if who else None) if x
                )
                or None,
                tone=tone,
            )
        )

    if project.start_date:
        upcoming = project.start_date > today
        events.append(
            HistoryEvent(
                date=project.start_date,
                kind="started",
                title="Starts" if upcoming else "Work started",
                upcoming=upcoming,
            )
        )
    if project.deadline:
        open_ = project.status not in ("completed", "cancelled")
        upcoming = project.deadline >= today and open_
        missed = project.deadline < today and open_
        events.append(
            HistoryEvent(
                date=project.deadline,
                kind="deadline",
                title="Deadline" + (" passed" if missed else ""),
                upcoming=upcoming,
                tone="danger" if missed else "default",
            )
        )
    for m in await projects.milestones(session, project.id):
        if not m.due_date or m.status == "cancelled":
            continue
        done = m.status == "done"
        upcoming = not done and m.due_date >= today
        overdue = not done and m.due_date < today
        events.append(
            HistoryEvent(
                date=m.due_date,
                kind="milestone",
                title=m.name,
                detail="Done" if done else "Overdue" if overdue else m.status.replace("_", " ").capitalize(),
                upcoming=upcoming,
                tone="success" if done else "danger" if overdue else "default",
            )
        )

    forecast: PaymentForecast | None = None
    note: str | None = None
    if money:
        receipts = await payments.project_receipts(session, project.id)
        payers = await lookup.resolve(session, "party", (pe.party_id for pe in receipts))
        task_refs = await tasks.refs(session, {pe.task_id for pe in receipts if pe.task_id})
        link = user.can("projects.read_financials", Scope.ALL)
        by_day: dict[date, Decimal] = {}
        for pe in receipts:
            by_day[pe.posting_date] = by_day.get(pe.posting_date, ZERO) + (pe.base_amount or ZERO)
            in_base = pe.currency == base
            task = task_refs.get(pe.task_id) if pe.task_id else None
            detail = [
                payers.get(pe.party_id) if pe.party_id else None,
                f"for {task.number} {task.title}" if task else None,
                pe.number,
            ]
            if not in_base and pe.base_amount is not None:
                detail.insert(1, _money(pe.base_amount, base))
            events.append(
                HistoryEvent(
                    date=pe.posting_date,
                    kind="payment",
                    title=f"Payment received: {_money(pe.amount, pe.currency)}",
                    detail=" · ".join(x for x in detail if x) or None,
                    amount=pe.amount,
                    currency=pe.currency,
                    base_amount=pe.base_amount,
                    href=f"/accounting/payment-entries/{pe.id}" if link else None,
                    tone="success",
                )
            )
        forecast, note = _forecast(sorted(by_day.items()), today, base, project.name, project.status)
        if forecast and forecast.next_expected:
            late = forecast.days_late > 0
            amount = f"about {_money(forecast.typical_amount, base)}" if forecast.typical_amount else None
            rhythm = f"usually every {forecast.usual_gap_days} days" if forecast.usual_gap_days else None
            events.append(
                HistoryEvent(
                    date=forecast.next_expected,
                    kind="expected_payment",
                    title=f"Next payment expected{f' ({forecast.days_late} days late)' if late else ''}",
                    detail=" · ".join(
                        x for x in (amount, rhythm, "rough guess" if forecast.confidence == "rough" else None) if x
                    ),
                    base_amount=forecast.typical_amount,
                    currency=base,
                    upcoming=True,
                    tone="warning" if late else "default",
                )
            )

    # Events were added oldest first within each kind; the position breaks same-day ties the same way.
    keyed = [(e.date, _ORDER[e.kind], i, e) for i, e in enumerate(events)]
    # A late payment's expected date is in the past, but it is still what comes next: keep it on top.
    next_up = [e for *_, e in sorted((k for k in keyed if k[3].upcoming), key=lambda k: k[:3], reverse=True)]
    past = [e for *_, e in sorted((k for k in keyed if not k[3].upcoming), key=lambda k: k[:3], reverse=True)]
    await session.commit()
    return ProjectHistoryOut(
        base_currency=base,
        today=today,
        money_visible=money,
        events=next_up + past,
        forecast=forecast,
        forecast_note=note,
    )


# Same day: created before started before anything else; reversed in the newest-first list.
_ORDER = {
    "created": 0,
    "started": 1,
    "status": 2,
    "milestone": 3,
    "payment": 4,
    "deadline": 5,
    "expected_payment": 6,
}


def _forecast(
    paid: list[tuple[date, Decimal]], today: date, base: str, name: str, status: str
) -> tuple[PaymentForecast | None, str | None]:
    """The payment rhythm and the next expected payment. `paid`: (day, base total) per day, oldest first."""
    if not paid:
        return None, "No payments yet." if status in ("planned", "active") else None
    pat = analyse(paid, today, floor=FLOOR, base=base, who=name)
    next_expected = pat.next_expected
    confidence: Literal["rough", "steady"] | None = "steady" if next_expected else None
    if next_expected is None and pat.usual_gap:  # two payments: one gap, a rough guess
        next_expected, confidence = pat.last + timedelta(days=pat.usual_gap), "rough"
    note = None
    if status != "active":
        next_expected = confidence = None
        note = f"The project is {STATUS_LABEL.get(status, status).lower()}: no next payment is expected."
    elif next_expected is None:
        note = "One payment so far: the next date can be estimated after the second."
    typical = pat.recent_amount if pat.recent_amount is not None else pat.usual_amount
    return (
        PaymentForecast(
            payments=pat.payments,
            total_base=sum((a for _, a in paid), ZERO),
            first_payment=pat.first,
            last_payment=pat.last,
            usual_gap_days=pat.usual_gap,
            typical_amount=typical.quantize(Decimal("0.01")) if typical is not None else None,
            next_expected=next_expected,
            days_late=max(0, (today - next_expected).days) if next_expected else 0,
            confidence=confidence,
            status=pat.status if pat.payments >= MIN_ACTIVE else "new",
        ),
        note,
    )
