"""Cash forecast (Reports → Forecast): money expected in and out over the next 13 weeks, and the cash left, beside
the last 13 weeks as they went.

Money in starts from each customer's own payment rhythm (watchlist.analyse, the same one the Watchlist and a
project's next payment use): the last payment plus the usual gap between payments, again and again, for about the
recent amount.

- steady: three payments or more, a rhythm that isn't slowing or shrinking, and (if the customer has projects) an
  active project;
- rough: two payments only, a rhythm that is slowing or shrinking, or no active project left;
- overdue: one expected payment that hasn't come yet, after a few days' grace (a quarter of the gap, two days at
  least); counted as coming now. A customer two or more payments behind is left out: the Watchlist flags them, and
  the forecast doesn't count on them.

A rhythm says what a customer pays while they stay, and many don't: taken as it is, it promises far more than comes.
So the forecast learns from its own past (calibrate): the same forecast made on each of the last 26 weeks, set beside
what came in, gives for each week ahead
- the share of the rhythms' money that came (realised), and
- the share of all money in that came from customers not counted on when the forecast was made: new ones, a second
  payment, one back after a pause (new business). It is taken of the last 13 weeks' money in a week (the run rate),
  so the forecast follows the business's present size, and drifts toward that run rate further ahead, where few
  rhythms reach.

Money out is the usual: expenses and salary paid per day over the last finished salary periods, and owner drawings
less the money owners put in, over the same days (left out on request, to see the business's own cash). Salary owed
now is shown beside it, since paying it all at once would take that much more.

Three cases: low (customers counted on, at the realised share), expected (also new business), high (also open bids at
interview or offer on the platforms, at the share of such bids hired over the last year, spread from the third week
on).

The check (/reports/forecast/check) runs the same forecast as it would have been made some weeks ago, and sets it
beside what happened, so the page shows how far to trust it.

The detectors are plain functions over numbers, tested on their own (tests/test_forecast.py).
"""

import uuid
from collections.abc import Iterable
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
from app.modules.reporting.periods import ZERO
from app.modules.reporting.watchlist import MIN_ACTIVE, analyse
from app.modules.salary import api as salary
from app.modules.settings import api as settings

router = APIRouter(tags=["reports"])
Report = Depends(require("reports.financial"))

HISTORY_DAYS = 730
MIN_GAP_DAYS = 7  # payments closer than a week are one payment split up: a week at least
MIN_GRACE_DAYS = 2  # a payment isn't late until a few days past its date: a quarter of the gap, two days at least
BASIS_PERIODS = 3  # finished salary periods the usual money out is taken from
CALIBRATION_ORIGINS = 26  # past forecasts (one a week) each week ahead is learnt from
RUN_RATE_WEEKS = 13  # money in a week lately: the last 13 weeks
CALIBRATION_WARMUP_DAYS = 90  # the first days of the books give no rhythms yet: no past forecast made in them
PIPELINE_FROM_WEEK = 2  # won bids take time to pay: their money is spread from the third week on
SHRINKING = ("slowing", "dropping", "smaller")
HORIZONS = (30, 60, 90)
WEEKS = 13  # the forecast looks 13 weeks ahead, and the page shows as many before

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


def grace_days(gap: int) -> int:
    return max(gap // 4, MIN_GRACE_DAYS)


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
    grace = timedelta(days=grace_days(gap))
    day = pat.last + timedelta(days=gap)
    missed = 0
    while day + grace < today:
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
        out.append(Payment(max(day, today), typical, level))  # due in the last few days (in its grace): now
        day += timedelta(days=gap)
    return Projection(out, level, gap, typical, today if missed else first, missed, " ".join(notes) if notes else None)


@dataclass(frozen=True)
class Calibration:
    realised: list[Decimal | None]  # per week ahead: share of the rhythms' money that came (None: nothing to learn)
    new_share: list[Decimal]  # per week ahead: share of all money in from customers not counted on
    origins: int  # past forecasts learnt from (for the first week ahead)


def calibrate(histories: Iterable[list[tuple[date, Decimal]]], today: date, weeks: int) -> Calibration:
    """The forecast made on each of the last weeks (rhythms only), beside what came in. For week i ahead, the past
    forecasts whose week i is over, the latest CALIBRATION_ORIGINS of them. `histories`: (day, total) per customer,
    up to today."""
    hist = [sorted(h) for h in histories if h]
    if not hist:
        return Calibration([None] * weeks, [ZERO] * weeks, 0)
    earliest = min(h[0][0] for h in hist) + timedelta(days=CALIBRATION_WARMUP_DAYS)
    fore = [ZERO] * weeks
    came = [ZERO] * weeks
    new = [ZERO] * weeks
    count = [0] * weeks
    for k in range(1, CALIBRATION_ORIGINS + weeks):  # the forecast made k weeks ago
        made = today - timedelta(days=7 * k)
        if made < earliest:
            break
        ahead = [i for i in range(min(k, weeks)) if k - i <= CALIBRATION_ORIGINS]  # weeks over, the latest only
        if not ahead:
            continue
        until = made + timedelta(days=7 * (ahead[-1] + 1) - 1)
        for i in ahead:
            count[i] += 1
        for h in hist:
            before = [x for x in h if x[0] < made]
            proj = None
            if before and (made - before[-1][0]).days <= HISTORY_DAYS // 2:
                proj = project_payments(before, made, until, has_active_project=None)
                if proj.confidence is None:
                    proj = None
            for i in ahead:
                start = made + timedelta(days=7 * i)
                end = start + timedelta(days=6)
                got = sum((a for d, a in h if start <= d <= end), ZERO)
                if proj is None:
                    new[i] += got
                else:
                    fore[i] += sum((p.amount for p in proj.payments if start <= p.day <= end), ZERO)
                    came[i] += got
    realised: list[Decimal | None] = []
    share: list[Decimal] = []
    for i in range(weeks):
        if not count[i]:  # further ahead than the books reach: as the furthest week learnt
            realised.append(realised[-1] if realised else None)
            share.append(share[-1] if share else ZERO)
            continue
        realised.append((came[i] / fore[i]).quantize(Decimal("0.01")) if fore[i] else None)
        total = came[i] + new[i]
        share.append((new[i] / total).quantize(Decimal("0.01")) if total else ZERO)
    return Calibration(realised, share, count[0])


def weekly(
    today: date,
    weeks: int,
    incoming: list[Payment],
    out_per_day: Decimal,
    pipeline_total: Decimal,
    cash_now: Decimal,
    *,
    calibration: Calibration | None = None,
    run_rate: Decimal = ZERO,
    draw_per_day: Decimal = ZERO,
) -> list["ForecastWeek"]:
    """Week by week from today: money in for each case, money out, and the cash left at the end of each week.
    `run_rate`: money in a week lately, new business is its learnt share. Without a calibration (or with nothing
    learnt for a week) the rhythms count in full and there's no new business."""
    rows: list[ForecastWeek] = []
    cash_low = cash_expected = cash_high = cash_now
    spread_weeks = max(weeks - PIPELINE_FROM_WEEK, 1)
    for i in range(weeks):
        start = today + timedelta(days=7 * i)
        end = start + timedelta(days=6)
        rhythm = sum((p.amount for p in incoming if start <= p.day <= end), ZERO)
        share = calibration.realised[i] if calibration else None
        low = rhythm * share if share is not None else rhythm
        new = calibration.new_share[i] * run_rate if calibration else ZERO
        expected = low + new
        high = expected + (pipeline_total / spread_weeks if i >= PIPELINE_FROM_WEEK else ZERO)
        out = out_per_day * 7
        drawn = draw_per_day * 7
        cash_low += low - out - drawn
        cash_expected += expected - out - drawn
        cash_high += high - out - drawn
        rows.append(
            ForecastWeek(
                start=start,
                end=end,
                rhythm=_q(rhythm),
                in_low=_q(low),
                in_expected=_q(expected),
                in_high=_q(high),
                new_business=_q(new),
                out=_q(out),
                drawings=_q(drawn),
                cash_low=_q(cash_low),
                cash_expected=_q(cash_expected),
                cash_high=_q(cash_high),
            )
        )
    return rows


def _q(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"))


def _pct(v: Decimal | None) -> str:
    return f"{round(v * 100)}%" if v is not None else "?"


# ---- the report -----------------------------------------------------------------------------------


class ForecastWeek(BaseModel):
    start: date
    end: date
    rhythm: Decimal  # what the customers' rhythms say, in full
    in_low: Decimal  # the rhythms at the share that usually comes
    in_expected: Decimal  # and new business
    in_high: Decimal
    new_business: Decimal
    out: Decimal  # expenses and salary
    drawings: Decimal  # owner drawings (0 when left out)
    cash_low: Decimal  # at the end of the week
    cash_expected: Decimal
    cash_high: Decimal


class PastWeek(BaseModel):
    """A week that has gone: what came in from customers, went out, and the cash at its end."""

    start: date
    end: date
    money_in: Decimal  # from customers (owner money left out), as the forecast counts it
    out: Decimal  # expenses and salary
    drawings: Decimal  # owner drawings less money put in (below zero: more put in than taken)
    cash: Decimal


class ForecastHorizon(BaseModel):
    days: int
    rhythm: Decimal
    in_low: Decimal
    in_expected: Decimal
    in_high: Decimal
    new_business: Decimal
    out: Decimal
    drawings: Decimal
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
    draw_per_day: Decimal  # the usual owner drawings, whether counted or not
    drawings_included: bool
    realised: list[Decimal | None]  # per week ahead: share of the rhythms' money that usually comes
    new_business_basis: str
    weeks: list[ForecastWeek]
    history: list[PastWeek]  # the 13 weeks before, oldest first
    horizons: list[ForecastHorizon]
    customers: list[ForecastCustomer]
    pipeline: list[ForecastBid]
    pipeline_total: Decimal
    pipeline_basis: str
    has_pipeline: bool  # False: the high case is the expected one (no bid valued)
    first_negative_week: date | None  # the expected case's first week ending below zero
    first_negative_week_low: date | None


class ForecastCheck(BaseModel):
    """The forecast as it would have been made on `made_on`, beside what happened over the same weeks."""

    base_currency: str
    made_on: date
    until: date
    weeks: int
    cash_then: Decimal
    rhythm: Decimal
    in_low: Decimal
    in_expected: Decimal
    in_high: Decimal
    new_business: Decimal
    out: Decimal
    drawings: Decimal
    cash_low: Decimal
    cash_expected: Decimal
    cash_high: Decimal
    actual_in: Decimal  # from customers (owner money left out), as the forecast counts it
    actual_out: Decimal  # expenses and salary
    actual_drawings: Decimal
    actual_cash: Decimal


@router.get("/reports/forecast", response_model=ForecastOut)
async def forecast(
    drawings: bool = True,
    _: CurrentUser = Report,
    session: AsyncSession = Depends(get_session),
) -> ForecastOut:
    """Money expected in and out over the next 13 weeks, in three cases, and the cash left week by week."""
    out = await compute(session, drawings=drawings)
    await session.commit()  # salary balances may have added the current salary period
    return out


@router.get("/reports/forecast/check", response_model=ForecastCheck)
async def forecast_check(
    weeks: Annotated[int, Query(ge=2, le=13)] = 4,
    _: CurrentUser = Report,
    session: AsyncSession = Depends(get_session),
) -> ForecastCheck:
    """The forecast made `weeks` ago (drawings counted) against what came in, went out and was left since."""
    out = await check(session, weeks)
    await session.commit()
    return out


async def _cash(session: AsyncSession, on: date) -> Decimal:
    return sum(
        (
            h.market_value if h.market_value is not None else h.book_value
            for h in await accounting.holdings(session, on)
        ),
        ZERO,
    )


async def _money_out(session: AsyncSession, start: date, end: date) -> tuple[Decimal, Decimal]:
    """Expenses and salary paid, and owner drawings less money the owners put in, from `start` to `end`: both as
    positive amounts (owners putting in more than they took counts as no drawings)."""
    spent = drawn = ZERO
    for _day, parts in await accounting.cash_flows(session, start, end):
        spent -= parts["expense"] + parts["salary"]
        drawn -= parts["equity"]
    return spent, max(drawn, ZERO)  # net of money put in; money put in isn't forecast


async def _received(session: AsyncSession, start: date, end: date) -> dict[uuid.UUID, list[tuple[date, Decimal]]]:
    rows = await payments.party_daily_totals(
        session, direction="receive", date_from=start, date_to=end, exclude_owner=True
    )
    paid: dict[uuid.UUID, list[tuple[date, Decimal]]] = {}
    for party, day, _n, total in rows:
        if party is not None and total > 0:
            paid.setdefault(party, []).append((day, total))
    return paid


async def _history(
    session: AsyncSession, today: date, cash_now: Decimal, paid: dict[uuid.UUID, list[tuple[date, Decimal]]]
) -> list[PastWeek]:
    """The WEEKS weeks before today. Cash at a week's end: cash now less the money moved after it."""
    start = today - timedelta(days=7 * WEEKS)
    flows = await accounting.cash_flows(session, start, today)
    rows = []
    for i in range(WEEKS):
        ws = start + timedelta(days=7 * i)
        we = ws + timedelta(days=6)
        week = [parts for d, parts in flows if ws <= d <= we]
        rows.append(
            PastWeek(
                start=ws,
                end=we,
                money_in=_q(sum((a for h in paid.values() for d, a in h if ws <= d <= we), ZERO)),
                out=_q(-sum((p["expense"] + p["salary"] for p in week), ZERO)),
                drawings=_q(-sum((p["equity"] for p in week), ZERO)),
                cash=_q(cash_now - sum((sum(p.values(), ZERO) for d, p in flows if d > we), ZERO)),
            )
        )
    return rows


async def compute(
    session: AsyncSession, days: int = 7 * WEEKS, *, drawings: bool = True, today: date | None = None
) -> ForecastOut:
    """The forecast from `today` (default: the company's today; an earlier day for the check)."""
    today = today or await settings.today(session)
    base = await settings.base_currency(session)
    weeks = -(-days // 7)
    until = today + timedelta(days=weeks * 7 - 1)

    # Money in: each customer's rhythm.
    paid = await _received(session, today - timedelta(days=HISTORY_DAYS), today)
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

    # What the rhythms' money usually comes to, and new business: learnt from the past forecasts.
    calibration = calibrate(paid.values(), today, weeks)
    run_start = today - timedelta(days=7 * RUN_RATE_WEEKS)
    run_rate = _q(sum((a for h in paid.values() for d, a in h if run_start <= d < today), ZERO) / RUN_RATE_WEEKS)
    if calibration.origins and any(r is not None for r in calibration.realised):
        near = calibration.realised[min(3, weeks - 1)]
        far = calibration.realised[-1]
        new_business_basis = (
            f"Learnt from the forecast as made on each of the last {calibration.origins} weeks: of what customers' "
            f"rhythms foresaw, about {_pct(near)} came in the first four weeks ahead"
            + (f" and {_pct(far)} {weeks} weeks ahead" if weeks > 4 else "")
            + f". Customers not counted on then (new ones, a second payment, one back after a pause) brought "
            f"{_pct(calibration.new_share[0])} of the money in the first week ahead and "
            f"{_pct(calibration.new_share[-1])} {weeks} weeks ahead: taken of the last {RUN_RATE_WEEKS} weeks' "
            f"{_q(run_rate)} {base.code} a week."
        )
    else:
        new_business_basis = (
            "Too little history to learn from past forecasts yet: the rhythms count in full, and new business isn't "
            "forecast."
        )

    # Money out: the usual of the last finished salary periods.
    basis = [p for p in await salary.list_periods(session) if p.end_date < today][:BASIS_PERIODS][::-1]
    out_per_day = draw_per_day = ZERO
    out_basis = "No finished salary period yet: money out isn't forecast."
    if basis:
        spent, drawn = await _money_out(session, basis[0].start_date, basis[-1].end_date)
        span = (basis[-1].end_date - basis[0].start_date).days + 1
        out_per_day = quantize(max(spent, ZERO) / span, base.precision)
        draw_per_day = quantize(drawn / span, base.precision)
        labels = ", ".join(p.label for p in basis)
        out_basis = (
            f"Expenses and salary paid per day over {labels} ({span} days); owner drawings less money put in over the "
            f"same days, {_q(drawn)} {base.code} in all."
        )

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

    cash_now = await _cash(session, today)
    owed = sum((max(b.balance, ZERO) for b in (await salary.balances(session, None, until=today)).values()), ZERO)
    week_rows = weekly(
        today,
        weeks,
        incoming,
        out_per_day,
        pipeline_total,
        cash_now,
        calibration=calibration if calibration.origins else None,
        run_rate=run_rate,
        draw_per_day=draw_per_day if drawings else ZERO,
    )

    past = await _history(session, today, cash_now, paid)

    horizons = []
    for h in HORIZONS:
        n = -(-h // 7)
        if n > len(week_rows):
            continue
        part = week_rows[:n]
        horizons.append(
            ForecastHorizon(
                days=h,
                rhythm=sum((w.rhythm for w in part), ZERO),
                in_low=sum((w.in_low for w in part), ZERO),
                in_expected=sum((w.in_expected for w in part), ZERO),
                in_high=sum((w.in_high for w in part), ZERO),
                new_business=sum((w.new_business for w in part), ZERO),
                out=sum((w.out for w in part), ZERO),
                drawings=sum((w.drawings for w in part), ZERO),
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
        draw_per_day=draw_per_day,
        drawings_included=drawings,
        realised=calibration.realised,
        new_business_basis=new_business_basis,
        weeks=week_rows,
        history=past,
        horizons=horizons,
        customers=customers,
        pipeline=bids,
        pipeline_total=_q(pipeline_total),
        pipeline_basis=pipeline_basis,
        has_pipeline=pipeline_total > 0,
        first_negative_week=next((w.start for w in week_rows if w.cash_expected < 0), None),
        first_negative_week_low=next((w.start for w in week_rows if w.cash_low < 0), None),
    )


async def check(session: AsyncSession, weeks: int = 4) -> ForecastCheck:
    """The forecast made `weeks` weeks ago, with owner drawings, against what happened since (up to yesterday)."""
    today = await settings.today(session)
    made_on = today - timedelta(days=7 * weeks)
    until = today - timedelta(days=1)
    fc = await compute(session, 7 * weeks, today=made_on)
    rows = fc.weeks
    received = await _received(session, made_on, until)
    spent, drawn = await _money_out(session, made_on, until)
    return ForecastCheck(
        base_currency=fc.base_currency,
        made_on=made_on,
        until=until,
        weeks=weeks,
        cash_then=fc.cash_now,
        rhythm=sum((w.rhythm for w in rows), ZERO),
        in_low=sum((w.in_low for w in rows), ZERO),
        in_expected=sum((w.in_expected for w in rows), ZERO),
        in_high=sum((w.in_high for w in rows), ZERO),
        new_business=sum((w.new_business for w in rows), ZERO),
        out=sum((w.out for w in rows), ZERO),
        drawings=sum((w.drawings for w in rows), ZERO),
        cash_low=rows[-1].cash_low,
        cash_expected=rows[-1].cash_expected,
        cash_high=rows[-1].cash_high,
        actual_in=_q(sum((a for h in received.values() for _d, a in h), ZERO)),
        actual_out=_q(max(spent, ZERO)),
        actual_drawings=_q(drawn),
        actual_cash=_q(await _cash(session, until)),
    )
