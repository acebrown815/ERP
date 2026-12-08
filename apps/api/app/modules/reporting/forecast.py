"""Cash forecast (Reports → Forecast): money expected in and out over the next 30 to 180 days, and the cash left.

Money in is each customer's own payment rhythm (watchlist.analyse, the same one the Watchlist and a project's next
payment use): the last payment plus the usual gap between payments, again and again, for about the recent amount.

- steady: three payments or more, a rhythm that isn't slowing or shrinking, and (if the customer has projects) an
  active project;
- rough: two payments only, a rhythm that is slowing or shrinking, or no active project left;
- overdue: one expected payment that hasn't come yet; counted as coming now, but not in the low case. A customer two
  or more payments behind is left out: the Watchlist flags them, and the forecast doesn't count on them.

Money out is the usual: expenses and salary paid per day over the last finished salary periods. Salary owed now is
shown beside it, since paying it all at once would take that much more.

Three cases: low (steady payments only), expected (all of them), high (also open bids at interview or offer on the
platforms, at the share of such bids hired over the last year, spread from the third week on). The detectors are plain
functions over numbers, tested on their own (tests/test_forecast.py).
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.core.money import quantize
from app.modules.accounting import api as accounting
from app.modules.auth.api import CurrentUser, require
from app.modules.payments import api as payments
from app.modules.platform_bids import api as platform_bids
from app.modules.projects import api as projects
from app.modules.reporting.periods import ZERO, completed, recent_periods
from app.modules.reporting.watchlist import MIN_ACTIVE, analyse
from app.modules.salary import api as salary
from app.modules.settings import api as settings

router = APIRouter(tags=["reports"])
Report = Depends(require("reports.financial"))

HISTORY_DAYS = 730
MIN_GAP_DAYS = 7  # payments closer than a week are one payment split up: a week at least
BASIS_PERIODS = 3  # finished salary periods the usual money out is taken from
PIPELINE_FROM_WEEK = 2  # won bids take time to pay: their money is spread from the third week on
SHRINKING = ("slowing", "dropping", "smaller")
HORIZONS = (30, 60, 90, 180)

Confidence = Literal["steady", "rough", "overdue"]


@dataclass(frozen=True)
class Payment:
    day: date
    amount: Decimal
    confidence: Confidence


@dataclass(frozen=True)
class Projection:
    payments: list[Payment]
    confidence: Literal["steady", "rough"] | None  # None: not counted on
    gap_days: int | None
    typical: Decimal | None
    next_expected: date | None
    missed: int  # expected payments that haven't come
    note: str | None


def project_payments(
    paid: list[tuple[date, Decimal]], today: date, until: date, *, has_active_project: bool | None
) -> Projection:
    """A customer's expected payments from today to `until` (both included). `paid`: (day, total) per day.
    `has_active_project`: None when the customer has no projects at all."""
    if len(paid) < 2:
        return Projection([], None, None, None, None, 0, "One payment so far: no rhythm yet.")
    pat = analyse(paid, today, floor=ZERO, base="", who="")
    gap = max(pat.usual_gap or 0, MIN_GAP_DAYS)
    typical = pat.recent_amount if pat.recent_amount is not None else pat.usual_amount
    if typical is None or typical <= 0:
        return Projection([], None, gap, None, None, 0, None)
    typical = typical.quantize(Decimal("0.01"))
    day = pat.last + timedelta(days=gap)
    missed = 0
    while day < today:
        missed += 1
        day += timedelta(days=gap)
    if missed >= 2:
        return Projection(
            [], None, gap, typical, None, missed, f"{missed} payments behind its usual rhythm: not counted on."
        )
    notes = []
    steady = pat.payments >= MIN_ACTIVE and pat.status not in SHRINKING
    if pat.payments < MIN_ACTIVE:
        notes.append("Two payments only: a rough rhythm.")
    elif pat.status in SHRINKING:
        notes.append("Paying less or less often lately.")
    if has_active_project is False:
        steady = False
        notes.append("No active project left.")
    level: Literal["steady", "rough"] = "steady" if steady else "rough"
    out: list[Payment] = []
    if missed:
        out.append(Payment(today, typical, "overdue"))
        notes.append("Its last expected payment hasn't come yet.")
    first = day
    while day <= until:
        out.append(Payment(day, typical, level))
        day += timedelta(days=gap)
    return Projection(out, level, gap, typical, today if missed else first, missed, " ".join(notes) if notes else None)


def weekly(
    today: date, weeks: int, incoming: list[Payment], out_per_day: Decimal, pipeline_total: Decimal, cash_now: Decimal
) -> list["ForecastWeek"]:
    """Week by week from today: money in for each case, money out, and the cash left at the end of each week."""
    rows: list[ForecastWeek] = []
    cash_low = cash_expected = cash_high = cash_now
    spread_weeks = max(weeks - PIPELINE_FROM_WEEK, 1)
    for i in range(weeks):
        start = today + timedelta(days=7 * i)
        end = start + timedelta(days=6)
        week = [p for p in incoming if start <= p.day <= end]
        low = sum((p.amount for p in week if p.confidence == "steady"), ZERO)
        expected = sum((p.amount for p in week), ZERO)
        high = expected + (pipeline_total / spread_weeks if i >= PIPELINE_FROM_WEEK else ZERO)
        out = out_per_day * 7
        cash_low += low - out
        cash_expected += expected - out
        cash_high += high - out
        rows.append(
            ForecastWeek(
                start=start,
                end=end,
                in_low=_q(low),
                in_expected=_q(expected),
                in_high=_q(high),
                out=_q(out),
                cash_low=_q(cash_low),
                cash_expected=_q(cash_expected),
                cash_high=_q(cash_high),
            )
        )
    return rows


def _q(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"))


# ---- the report -----------------------------------------------------------------------------------


class ForecastWeek(BaseModel):
    start: date
    end: date
    in_low: Decimal
    in_expected: Decimal
    in_high: Decimal
    out: Decimal
    cash_low: Decimal  # at the end of the week
    cash_expected: Decimal
    cash_high: Decimal


class ForecastHorizon(BaseModel):
    days: int
    in_low: Decimal
    in_expected: Decimal
    in_high: Decimal
    out: Decimal
    cash_low: Decimal
    cash_expected: Decimal
    cash_high: Decimal


class ForecastCustomer(BaseModel):
    party_id: uuid.UUID
    name: str
    confidence: Literal["steady", "rough"] | None  # None: not counted on
    payments_so_far: int
    last_payment: date
    gap_days: int | None
    typical_amount: Decimal | None
    next_expected: date | None
    missed: int
    expected_in_horizon: Decimal
    payments_in_horizon: int
    note: str | None
    href: str


class ForecastBid(BaseModel):
    id: uuid.UUID
    platform: str
    title: str
    client: str | None
    status: str
    rate_type: str
    amount: Decimal | None
    currency: str
    hire_rate: Decimal | None
    weighted: Decimal | None  # None: not valued (hourly, another currency or no amount)


class ForecastOut(BaseModel):
    base_currency: str
    as_of: date
    days: int
    cash_now: Decimal
    salary_owed: Decimal
    out_per_day: Decimal
    out_basis: str  # what the usual money out rests on
    weeks: list[ForecastWeek]
    horizons: list[ForecastHorizon]
    customers: list[ForecastCustomer]
    pipeline: list[ForecastBid]
    pipeline_total: Decimal
    pipeline_basis: str
    first_negative_week: date | None  # the expected case's first week ending below zero
    first_negative_week_low: date | None


@router.get("/reports/forecast", response_model=ForecastOut)
async def forecast(
    days: Annotated[int, Query(ge=30, le=180)] = 90,
    _: CurrentUser = Report,
    session: AsyncSession = Depends(get_session),
) -> ForecastOut:
    """Money expected in and out over the next `days`, in three cases, and the cash left week by week."""
    out = await compute(session, days)
    await session.commit()  # salary balances may have added the current salary period
    return out


async def compute(session: AsyncSession, days: int = 90) -> ForecastOut:
    today = await settings.today(session)
    base = await settings.base_currency(session)
    weeks = -(-days // 7)
    until = today + timedelta(days=weeks * 7 - 1)

    # Money in: each customer's rhythm.
    rows = await payments.party_daily_totals(
        session,
        direction="receive",
        date_from=today - timedelta(days=HISTORY_DAYS),
        date_to=today,
        exclude_owner=True,
    )
    paid: dict[uuid.UUID, list[tuple[date, Decimal]]] = {}
    for party, day, _n, total in rows:
        if party is not None and total > 0:
            paid.setdefault(party, []).append((day, total))
    all_projects = list(
        (await session.execute(projects.list_stmt(q=None, status=None, customer_party_id=None, only_ids=None)))
        .scalars()
        .all()
    )
    has_projects = {p.customer_party_id for p in all_projects if p.customer_party_id}
    has_active = {p.customer_party_id for p in all_projects if p.customer_party_id and p.status == "active"}
    names = await lookup.resolve(session, "party", list(paid))
    incoming: list[Payment] = []
    customers: list[ForecastCustomer] = []
    for party, history in paid.items():
        last = max(d for d, _ in history)
        if (today - last).days > HISTORY_DAYS // 2 and party not in has_active:
            continue  # gone a year: not a customer to forecast
        active = (party in has_active) if party in has_projects else None
        proj = project_payments(history, today, until, has_active_project=active)
        incoming += proj.payments
        customers.append(
            ForecastCustomer(
                party_id=party,
                name=names.get(party, "?"),
                confidence=proj.confidence,
                payments_so_far=len(history),
                last_payment=last,
                gap_days=proj.gap_days,
                typical_amount=proj.typical,
                next_expected=proj.next_expected,
                missed=proj.missed,
                expected_in_horizon=_q(sum((p.amount for p in proj.payments), ZERO)),
                payments_in_horizon=len(proj.payments),
                note=proj.note,
                href=f"/parties/{party}",
            )
        )
    customers.sort(key=lambda c: (c.confidence is None, -c.expected_in_horizon, c.name.lower()))

    # Money out: the usual of the last finished salary periods.
    cols, _ = await recent_periods(session, BASIS_PERIODS + 1)
    basis = [cols[i] for i in completed(cols)][-BASIS_PERIODS:]
    out_per_day = ZERO
    out_basis = "No finished salary period yet: money out isn't forecast."
    if basis:
        spent = ZERO
        for _day, parts in await accounting.cash_flows(session, basis[0].start_date, basis[-1].end_date):
            spent -= parts["expense"] + parts["salary"]
        span = (basis[-1].end_date - basis[0].start_date).days + 1
        out_per_day = quantize(max(spent, ZERO) / span, base.precision)
        labels = ", ".join(p.label for p in basis)
        out_basis = f"Expenses and salary paid per day over {labels} ({span} days)."

    # The pipeline: open bids at interview or offer.
    pipe = await platform_bids.pipeline(session, today)
    bids: list[ForecastBid] = []
    pipeline_total = ZERO
    for b in pipe.bids:
        rate = pipe.hire_rate.get(b.status)
        weighted = None
        if b.rate_type == "fixed" and b.amount and b.currency == base.code and rate is not None:
            weighted = _q(b.amount * rate)
            pipeline_total += weighted
        bids.append(
            ForecastBid(
                id=b.id,
                platform=b.platform,
                title=b.title,
                client=b.client,
                status=b.status,
                rate_type=b.rate_type,
                amount=b.amount,
                currency=b.currency,
                hire_rate=rate,
                weighted=weighted,
            )
        )
    bids.sort(key=lambda x: (x.weighted is None, -(x.weighted or ZERO)))
    rates = "; ".join(
        f"{stage}: {round(r * 100)}% of {pipe.basis[stage]}" if r is not None else f"{stage}: no history"
        for stage, r in pipe.hire_rate.items()
    )
    pipeline_basis = (
        f"Fixed-price bids in {base.code} at interview or offer (moved there in the last 60 days), times the share of "
        f"bids hired after reaching that stage over the last year ({rates})."
    )

    cash_now = sum(
        (
            h.market_value if h.market_value is not None else h.book_value
            for h in await accounting.holdings(session, today)
        ),
        ZERO,
    )
    owed = sum((max(b.balance, ZERO) for b in (await salary.balances(session, None, until=today)).values()), ZERO)
    week_rows = weekly(today, weeks, incoming, out_per_day, pipeline_total, cash_now)

    horizons = []
    for h in HORIZONS:
        n = -(-h // 7)
        if n > len(week_rows):
            continue
        part = week_rows[:n]
        horizons.append(
            ForecastHorizon(
                days=h,
                in_low=sum((w.in_low for w in part), ZERO),
                in_expected=sum((w.in_expected for w in part), ZERO),
                in_high=sum((w.in_high for w in part), ZERO),
                out=sum((w.out for w in part), ZERO),
                cash_low=part[-1].cash_low,
                cash_expected=part[-1].cash_expected,
                cash_high=part[-1].cash_high,
            )
        )
    return ForecastOut(
        base_currency=base.code,
        as_of=today,
        days=days,
        cash_now=_q(cash_now),
        salary_owed=_q(owed),
        out_per_day=out_per_day,
        out_basis=out_basis,
        weeks=week_rows,
        horizons=horizons,
        customers=customers,
        pipeline=bids,
        pipeline_total=_q(pipeline_total),
        pipeline_basis=pipeline_basis,
        first_negative_week=next((w.start for w in week_rows if w.cash_expected < 0), None),
        first_negative_week_low=next((w.start for w in week_rows if w.cash_low < 0), None),
    )
