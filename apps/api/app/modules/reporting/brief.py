"""The weekly Company Brief (Reports → Company Brief): one page for management on how the company is doing and what to
do this week, written by the AI from the figures the other reports already count.

What the AI reads (`facts`, kept with the brief so it can be checked):
- money: income, expenses and salary paid per salary period (the last six), and cash now;
- the cash forecast (forecast.py): 30/60/90 days in three cases, customers not counted on, the bid pipeline;
- customers: who brought the income in the last 90 days against the 90 before, and how concentrated it is;
- bids: the last 4 weeks against the 4 before, in total and per platform;
- the Watchlist: every finding still there, with what someone noted and the AI's reading of it when asked;
- weekly reports: the last 4 weeks' figures and the latest AI analysis of them (work_reports.pulse).

Findings and customers carry references ("F3", "C2") the AI cites, so each point in the brief links to the page that
proves it. People are sent as "Person N", never by name. The worker makes it on Monday night (after the Watchlist)
and tells whoever sees the company's finances (bell, and email under Settings → Notifications); it can be made again
on demand. One per week, kept: past weeks stay readable.
"""

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.core.errors import ValidationFailed, field_error
from app.modules.accounting import api as accounting
from app.modules.ai import api as ai
from app.modules.auth.api import CurrentUser, require
from app.modules.employees import api as employees
from app.modules.payments import api as payments
from app.modules.platform_bids import api as platform_bids
from app.modules.reporting import forecast as forecasting
from app.modules.reporting.aitext import Masker, clip
from app.modules.reporting.findings import stored as explanation_of
from app.modules.reporting.models import CompanyBrief, WatchlistFinding
from app.modules.reporting.periods import ZERO, bucketer, recent_periods
from app.modules.settings import api as settings
from app.modules.work_reports import api as work_reports

log = structlog.get_logger()
router = APIRouter(tags=["reports"])
Report = Depends(require("reports.financial"))

RUN_LIMIT = timedelta(minutes=20)  # a run still "running" after this stopped (the API restarted)
MONEY_PERIODS = 6
CUSTOMERS_SHOWN = 12
FINDINGS_SHOWN = 40
BID_WEEKS = 4
WEEKS_LISTED = 26

# Raise when SYSTEM, SCHEMA or the facts change, so ratings in Settings → AI can be compared by version.
PROMPT_VERSION = "2"

SYSTEM = """You write the weekly brief for the owner of a software services company: one page on how the company is \
doing and what management should do this week. You get the company's own figures: money per month (salary periods), \
a cash forecast, customers, bids on freelance and job platforms, the Watchlist (things that left their usual pattern, \
with what management noted), and the staff's weekly reports.

Write:
- headline: one sentence: how the company is doing this week, and the single most important thing.
- summary: 3-5 sentences: income, profit and cash against the months before; the outlook; what drives it.
- changes: up to 5 changes that matter most since the period before (income, a customer, bids, the team...). Each \
with a short title, a detail with the numbers, direction "up", "down" or "flat" for the company, and refs.
- risks: up to 5 risks, most serious first: to cash, to income (a customer slowing or gone, a concentration on one \
customer), to delivery (projects at risk, blocked people). Each with title, detail, severity ("high", "medium", \
"low") and refs.
- opportunities: up to 3: a customer growing, a platform or kind of bid that wins, an open offer worth chasing.
- actions: up to 6 concrete steps for this week, most important first. Each: the action, the owner (a role such as \
"Finance", "Sales / bidding", "Project manager", or a person as they appear, "Person 2"), why (tied to the figures), \
and refs.
- cash_outlook: 2-3 sentences on cash over the next 90 days: the expected case, the low case, and what would change it.

refs: the references of the facts a point rests on, exactly as given ("F3" for a Watchlist finding, "C2" for a \
customer, "FORECAST", "BIDS", "MONEY", "TEAM"); an empty list when none fits. Every point that rests on the \
weekly reports (projects at risk, blockers, people who need attention, plans slipping) includes "TEAM". Findings \
marked seen or snoozed have been looked at: mention them only when they got worse or matter to cash. Use only \
what the figures say; never invent numbers, customers, projects or people. Money is in the company's currency. \
The current salary period and the current week are still in progress: don't read a drop into them. People appear \
only as "Person N": refer to them only that way. Plain text, no markdown."""

_REFS = {"type": "array", "items": {"type": "string"}}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                    "direction": {"type": "string", "enum": ["up", "down", "flat"]},
                    "refs": _REFS,
                },
                "required": ["title", "detail", "direction", "refs"],
                "additionalProperties": False,
            },
        },
        "risks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                    "severity": {"type": "string", "enum": ["high", "medium", "low"]},
                    "refs": _REFS,
                },
                "required": ["title", "detail", "severity", "refs"],
                "additionalProperties": False,
            },
        },
        "opportunities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "detail": {"type": "string"}, "refs": _REFS},
                "required": ["title", "detail", "refs"],
                "additionalProperties": False,
            },
        },
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "action": {"type": "string"},
                    "owner": {"type": "string"},
                    "why": {"type": "string"},
                    "refs": _REFS,
                },
                "required": ["action", "owner", "why", "refs"],
                "additionalProperties": False,
            },
        },
        "cash_outlook": {"type": "string"},
    },
    "required": ["headline", "summary", "changes", "risks", "opportunities", "actions", "cash_outlook"],
    "additionalProperties": False,
}

# Where the fixed references point.
FIXED_REFS = {
    "FORECAST": ("Cash forecast", "/reports/forecast"),
    "MONEY": ("Overview", "/reports/overview"),
    "BIDS": ("Bids", "/bidding/bids"),
    "TEAM": ("Weekly reports", "/weekly-report/company"),
}


def week_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _money(v: Decimal | None, base: str) -> str:
    return "—" if v is None else f"{v:,.0f} {base}"


def _pct(part: Decimal, whole: Decimal) -> str:
    return f"{round(part * 100 / whole)}%" if whole else "—"


def _change(now: Decimal, before: Decimal) -> str:
    if not before:
        return "new" if now else "no change"
    diff = round((now - before) * 100 / before)
    return f"{'+' if diff > 0 else ''}{diff}%"


# ---- the facts -------------------------------------------------------------------------------------


class Facts(BaseModel):
    text: str
    refs: dict[str, tuple[str, str]]  # "F3" -> (label, href)
    team_weeks: int | None = None  # the weekly-report AI analysis quoted under TEAM: its period, and when made
    team_analysis_at: datetime | None = None


async def money_lines(session: AsyncSession, base: str, periods: int) -> list[str]:
    """Income, expenses, salary paid and profit per salary period, oldest first."""
    cols, _ = await recent_periods(session, periods)
    at = bucketer(cols)
    n = len(cols)
    flow = {k: [ZERO] * n for k in ("income", "expense", "salary")}
    for day, parts in await accounting.cash_flows(session, cols[0].start_date, cols[-1].end_date):
        i = at(day)
        if i is None:
            continue
        flow["income"][i] += parts["income"]
        flow["expense"][i] -= parts["expense"]
        flow["salary"][i] -= parts["salary"]
    out = ["[MONEY] Per salary period, oldest first (* in progress): income | expenses | salary paid | profit"]
    for i, c in enumerate(cols):
        profit = flow["income"][i] - flow["expense"][i] - flow["salary"][i]
        out.append(
            f"- {c.label}{'*' if c.in_progress else ''} ({c.start_date.isoformat()} – {c.end_date.isoformat()}): "
            f"{_money(flow['income'][i], base)} | {_money(flow['expense'][i], base)} | "
            f"{_money(flow['salary'][i], base)} | {_money(profit, base)}"
        )
    return out


def forecast_lines(fc: forecasting.ForecastOut, base: str) -> list[str]:
    """The cash forecast in a few lines: cash now, the horizons, who is no longer counted on, the open bids."""
    out = [
        f"[FORECAST] Cash now {_money(fc.cash_now, base)}; salary owed now {_money(fc.salary_owed, base)}. "
        f"Usual money out {_money(fc.out_per_day * 30, base)} per 30 days and owner drawings "
        f"{_money(fc.draw_per_day * 30, base)} ({fc.out_basis})",
        f"- money in: {fc.new_business_basis} Low = customers paying now only; expected = also new business.",
    ]
    for h in fc.horizons:
        out.append(
            f"- next {h.days} days: money in low {_money(h.in_low, base)} / expected {_money(h.in_expected, base)} / "
            f"high {_money(h.in_high, base)}; money out {_money(h.out, base)}, drawings {_money(h.drawings, base)}; "
            f"cash at the end low "
            f"{_money(h.cash_low, base)} / expected {_money(h.cash_expected, base)} / high {_money(h.cash_high, base)}"
        )
    if fc.first_negative_week_low:
        out.append(f"- in the low case cash goes below zero in the week of {fc.first_negative_week_low.isoformat()}")
    if fc.first_negative_week:
        out.append(f"- in the expected case cash goes below zero in the week of {fc.first_negative_week.isoformat()}")
    gone = [c for c in fc.customers if c.confidence is None and c.missed >= 2]
    if gone:
        out.append(
            "- customers no longer counted on (two or more payments behind): "
            + "; ".join(
                f"{c.name} (last paid {c.last_payment.isoformat()}, usually {_money(c.typical_amount, base)})"
                for c in gone[:8]
            )
        )
    out.append(
        f"- open bids at interview or offer: {len(fc.pipeline)}; weighted value of the fixed-price ones "
        f"{_money(fc.pipeline_total, base)}"
    )
    return out


async def gather(session: AsyncSession, today: date) -> tuple[Facts, Masker]:
    """Everything the AI reads, with people masked, and where each reference points."""
    base = (await settings.base_currency(session)).code
    staff = await employees.active_in(session)
    masker = Masker((e.id, e.full_name) for e in staff)
    refs: dict[str, tuple[str, str]] = dict(FIXED_REFS)
    out = [f"Today: {today.isoformat()} (week of {week_of(today).isoformat()}). Money is in {base}."]

    out += ["", *await money_lines(session, base, MONEY_PERIODS)]
    fc = await forecasting.compute(session, 90)
    out += ["", *forecast_lines(fc, base)]

    # Customers: the last 90 days against the 90 before.
    rows = await payments.party_daily_totals(
        session, direction="receive", date_from=today - timedelta(days=179), date_to=today, exclude_owner=True
    )
    now: dict[uuid.UUID, Decimal] = {}
    before: dict[uuid.UUID, Decimal] = {}
    for party, day, _n, total in rows:
        if party is None:
            continue
        bucket = now if (today - day).days < 90 else before
        bucket[party] = bucket.get(party, ZERO) + total
    total_now, total_before = sum(now.values(), ZERO), sum(before.values(), ZERO)
    names = await lookup.resolve(session, "party", [*now, *before])
    # Biggest payers now first, then those who paid before; by name on a tie, so references are stable.
    ranked = sorted(
        set(now) | set(before),
        key=lambda p: (-now.get(p, ZERO), -before.get(p, ZERO), names.get(p, "").lower()),
    )
    out += [
        "",
        f"Customers: received {_money(total_now, base)} in the last 90 days ({_change(total_now, total_before)} on the "
        f"90 before, {_money(total_before, base)}), from {len(now)} customers (before: {len(before)}).",
    ]
    top = sorted(now.values(), reverse=True)
    if total_now:
        out.append(
            f"Concentration in the last 90 days: the largest customer {_pct(sum(top[:1], ZERO), total_now)}, the "
            f"largest three {_pct(sum(top[:3], ZERO), total_now)}."
        )
    for i, party in enumerate(ranked[:CUSTOMERS_SHOWN], start=1):
        ref = f"C{i}"
        name = names.get(party, "?")
        refs[ref] = (name, f"/parties/{party}")
        a, b = now.get(party, ZERO), before.get(party, ZERO)
        out.append(
            f"- [{ref}] {name}: {_money(a, base)} (before {_money(b, base)}, {_change(a, b)}; "
            f"{_pct(a, total_now)} of the last 90 days)"
        )

    # BIDS: the last weeks against the weeks before.
    this_week = week_of(today)
    first = this_week - timedelta(weeks=BID_WEEKS)
    prior = first - timedelta(weeks=BID_WEEKS)
    cur = await platform_bids.stats(session, platform_bids.Filters(date_from=first, date_to=today))
    old = await platform_bids.stats(session, platform_bids.Filters(date_from=prior, date_to=first - timedelta(days=1)))

    def funnel(f: Any) -> str:
        return (
            f"{f.bids} bids, {f.replied} replied ({_pct(Decimal(f.replied), Decimal(f.tracked))}), {f.interview} "
            f"interviews, {f.offer} offers, {f.hired} hired"
        )

    if cur.total.bids == 0 and old.total.bids == 0:
        # Nothing recorded is not the same as nothing sent: bids may be kept in the bids sheet instead.
        out += [
            "",
            f"[BIDS] No platform bids are recorded in the app for the last {BID_WEEKS * 2} weeks. They may be kept "
            "elsewhere (the bids sheet), so this says nothing about whether bidding stopped: don't conclude it did. "
            "At most, suggest recording bids in the app so the pipeline can be seen.",
        ]
    else:
        out += [
            "",
            f"[BIDS] Platform bids placed from {first.isoformat()} (the last {BID_WEEKS} full weeks and this one): "
            f"{funnel(cur.total)}. The {BID_WEEKS} weeks before: {funnel(old.total)}. (Job-board applications from "
            "the bids sheet aren't counted here.)",
        ]
        platform_names = {p.id: p.name for p in (await session.execute(select(platform_bids.BidPlatform))).scalars()}
        for pid, f in sorted(cur.by_platform.items(), key=lambda kv: -kv[1].bids)[:6]:
            out.append(f"- {platform_names.get(pid, '?')}: {funnel(f)}")
        people = sorted(cur.by_person.items(), key=lambda kv: -kv[1].bids)[:8]
        if people:
            out.append(
                "By person: "
                + "; ".join(
                    f"{masker.label(e)}: {f.bids} bids, {f.replied} replied, {f.hired} hired" for e, f in people
                )
            )

    # The Watchlist, as the nightly run left it.
    found = list(
        (await session.execute(select(WatchlistFinding).where(WatchlistFinding.resolved_on.is_(None)))).scalars()
    )
    order = {"high": 0, "medium": 1, "low": 2}
    found.sort(key=lambda r: (r.status != "open", order.get(r.severity, 3), r.subject.lower()))
    out += ["", f"The Watchlist: {len(found)} findings still there ({sum(r.status == 'open' for r in found)} open)."]
    for i, r in enumerate(found[:FINDINGS_SHOWN], start=1):
        ref = f"F{i}"
        refs[ref] = (r.subject, r.href)
        since = r.first_seen.isoformat()
        line = f"- [{ref}] {r.kind} · {r.subject}: {r.title} ({r.severity}, {r.status}, since {since}). {r.detail}"
        if r.note:
            line += f" Note: {r.note}"
        explained = explanation_of(r)
        if explained:
            line += f" AI reading: {explained.summary}"
        out.append(clip(line, 900))

    # TEAM
    team = await work_reports.pulse(session, today)
    out += ["", f"[TEAM] Weekly reports. {team.text}" if team else "[TEAM] Nobody writes weekly reports yet."]
    weeks = team.analysis_weeks if team else None
    if weeks:  # TEAM opens the period the quoted analysis was made for
        refs["TEAM"] = ("Weekly reports", f"/weekly-report/company?weeks={weeks}")

    facts = Facts(
        text=masker.mask("\n".join(out)),
        refs=refs,
        team_weeks=weeks,
        team_analysis_at=team.analysis_at if team else None,
    )
    return facts, masker


# ---- the answer ------------------------------------------------------------------------------------

_REF = re.compile(r"^[A-Z]+\d*$")


def content_of(answer: Any, facts: Facts, masker: Masker) -> dict[str, Any]:
    """The answer checked and trimmed: names put back, references turned into links."""
    if not isinstance(answer, dict) or not isinstance(answer.get("headline"), str):
        raise ai.AiUnavailable("The AI service's answer wasn't a brief")

    def links(x: dict[str, Any]) -> list[dict[str, str]]:
        out, seen = [], set()
        for ref in x.get("refs") or []:
            ref = str(ref).strip().strip("[]").upper()
            if _REF.match(ref) and ref in facts.refs and ref not in seen:
                seen.add(ref)
                label, href = facts.refs[ref]
                out.append({"ref": ref, "label": label, "href": href})
        return out[:4]

    def items(
        key: str, fields: dict[str, int], limit: int, enums: dict[str, tuple[str, ...]] | None = None
    ) -> list[dict[str, Any]]:
        out = []
        for x in (answer.get(key) or [])[:limit]:
            if not isinstance(x, dict) or not str(x.get(next(iter(fields)), "")).strip():
                continue
            row: dict[str, Any] = {f: clip(x.get(f), n) for f, n in fields.items()}
            for f, allowed in (enums or {}).items():
                row[f] = x.get(f) if x.get(f) in allowed else allowed[-1]
            row["links"] = links(x)
            out.append(row)
        return out

    content = {
        "headline": clip(answer["headline"], 300),
        "summary": clip(answer.get("summary"), 2000),
        "changes": items("changes", {"title": 200, "detail": 600}, 5, {"direction": ("up", "down", "flat")}),
        "risks": items("risks", {"title": 200, "detail": 600}, 5, {"severity": ("high", "medium", "low")}),
        "opportunities": items("opportunities", {"title": 200, "detail": 600}, 3),
        "actions": items("actions", {"action": 300, "owner": 120, "why": 500}, 6),
        "cash_outlook": clip(answer.get("cash_outlook"), 1200),
    }
    content = masker.unmask_all(content)
    content["team_weeks"] = facts.team_weeks
    content["team_analysis_at"] = facts.team_analysis_at.isoformat() if facts.team_analysis_at else None
    return content


# ---- making it -------------------------------------------------------------------------------------


async def row_for(session: AsyncSession, week: date) -> CompanyBrief | None:
    return (await session.execute(select(CompanyBrief).where(CompanyBrief.week_start == week))).scalars().first()


def running(row: CompanyBrief | None, now: datetime) -> bool:
    return row is not None and row.status == "running" and now - row.started_at < RUN_LIMIT


async def start(session: AsyncSession, week: date) -> bool:
    """Marks the week's brief running; False when one already is. The caller commits, then runs `run`."""
    row = await row_for(session, week)
    now = datetime.now(UTC)
    if running(row, now):
        return False
    if row is None:
        row = CompanyBrief(week_start=week, model="")
        session.add(row)
    row.status, row.error, row.started_at = "running", None, now
    await session.flush()
    return True


async def run(week: date) -> bool:
    """The background part, after `start`: gather the facts, one request to the AI. True when the brief is ready."""
    from app.core.db import SessionLocal

    async with SessionLocal() as session:
        try:
            cfg = await ai.config(session)
            if cfg is None:
                raise ai.AiUnavailable("AI isn't set up (Settings → AI)")
            today = await settings.today(session)
            facts, masker = await gather(session, today)
            answer = await ai.complete_json(
                cfg,
                system=SYSTEM,
                user=facts.text,
                schema=SCHEMA,
                max_tokens=10000,
                effort="medium",
                feature="company_brief",
                prompt_version=PROMPT_VERSION,
            )
            content = content_of(answer, facts, masker)
            row = await row_for(session, week)
            if row is None:
                return False
            content["prompt_version"] = PROMPT_VERSION
            row.status, row.error, row.content, row.model = "ready", None, content, cfg.model
            row.facts, row.generated_at = masker.unmask(facts.text), datetime.now(UTC)
            await _notify(session, row)
            await session.commit()
            log.info("ai.brief", week=week.isoformat(), chars=len(facts.text), model=cfg.model)
            return True
        except Exception as e:
            await session.rollback()
            message = str(e) if isinstance(e, ai.AiUnavailable) else "Something went wrong making the brief"
            if not isinstance(e, ai.AiUnavailable):
                log.exception("ai.brief.failed")
            row = await row_for(session, week)
            if row is not None:
                row.status, row.error = "failed", message[:500]
                await session.commit()
            return False


async def _notify(session: AsyncSession, row: CompanyBrief) -> None:
    """Once per week's brief: the bell of everyone who sees the company's finances (and email, by their settings)."""
    if row.notified_at is not None or not row.content:
        return
    from app.modules.calendar import api as calendar
    from app.modules.rbac import api as rbac

    for user_id in await rbac.user_ids_with(session, "reports.financial"):
        await calendar.notify(
            session,
            user_id=user_id,
            kind="company_brief",
            title=f"Company Brief, week of {row.week_start.isoformat()}",
            body=str(row.content.get("headline", ""))[:2000],
            link="/reports/overview?view=brief",
            dedupe_key=f"company_brief:{row.week_start.isoformat()}:{user_id}",
        )
    row.notified_at = datetime.now(UTC)


async def weekly_brief() -> bool:
    """Worker, Monday night: this week's brief, unless it is made already or AI isn't set up."""
    from app.core.db import SessionLocal

    async with SessionLocal() as session:
        if await ai.config(session) is None:
            return False
        week = week_of(await settings.today(session))
        row = await row_for(session, week)
        if row is not None and row.status == "ready":
            return False
        if not await start(session, week):
            return False
        await session.commit()
    return await run(week)


# ---- the page --------------------------------------------------------------------------------------


class BriefLink(BaseModel):
    ref: str
    label: str
    href: str


class BriefChange(BaseModel):
    title: str
    detail: str
    direction: Literal["up", "down", "flat"]
    links: list[BriefLink]


class BriefRisk(BaseModel):
    title: str
    detail: str
    severity: Literal["high", "medium", "low"]
    links: list[BriefLink]


class BriefOpportunity(BaseModel):
    title: str
    detail: str
    links: list[BriefLink]


class BriefAction(BaseModel):
    action: str
    owner: str
    why: str
    links: list[BriefLink]


class BriefContent(BaseModel):
    headline: str
    summary: str
    changes: list[BriefChange]
    risks: list[BriefRisk]
    opportunities: list[BriefOpportunity]
    actions: list[BriefAction]
    cash_outlook: str
    # The weekly-report AI analysis the team points come from (Weekly Report → Company): its period, when made.
    team_weeks: int | None = None
    team_analysis_at: datetime | None = None
    prompt_version: str | None = None  # PROMPT_VERSION when it was made (none before versions were kept)


class BriefWeek(BaseModel):
    week_start: date
    headline: str | None


class BriefOut(BaseModel):
    id: uuid.UUID | None  # the week's brief, for ratings (None before one is made)
    week_start: date  # the week shown
    this_week: date
    ai_ready: bool  # AI is set up
    running: bool
    error: str | None
    content: BriefContent | None
    facts: str | None  # what the AI read
    model: str | None
    generated_at: datetime | None
    weeks: list[BriefWeek]  # briefs made, newest first


async def _out(session: AsyncSession, week: date | None) -> BriefOut:
    today = await settings.today(session)
    this_week = week_of(today)
    made = list(
        (
            await session.execute(select(CompanyBrief).order_by(CompanyBrief.week_start.desc()).limit(WEEKS_LISTED))
        ).scalars()
    )
    if week is None:  # the newest ready one, or this week's
        ready = next((r for r in made if r.content), None)
        current = await row_for(session, this_week)
        week = this_week if (current is not None and current.content) or ready is None else ready.week_start
    row = await row_for(session, week_of(week))
    now = datetime.now(UTC)
    return BriefOut(
        id=row.id if row else None,
        week_start=week_of(week),
        this_week=this_week,
        ai_ready=await ai.config(session) is not None,
        running=running(row, now),
        error=row.error if row and row.status == "failed" else None,
        content=BriefContent(**row.content) if row and row.content else None,
        facts=row.facts if row else None,
        model=row.model if row and row.content else None,
        generated_at=row.generated_at if row else None,
        weeks=[
            BriefWeek(week_start=r.week_start, headline=(r.content or {}).get("headline")) for r in made if r.content
        ],
    )


@router.get("/reports/brief", response_model=BriefOut)
async def company_brief(
    week: date | None = None, _: CurrentUser = Report, session: AsyncSession = Depends(get_session)
) -> BriefOut:
    """A week's Company Brief (the newest when no week is given), and the weeks that have one."""
    return await _out(session, week)


@router.post("/reports/brief", response_model=BriefOut)
async def make_company_brief(
    background: BackgroundTasks, _: CurrentUser = Report, session: AsyncSession = Depends(get_session)
) -> BriefOut:
    """Makes this week's brief again, in the background (`running` until it is done)."""
    if await ai.config(session) is None:
        raise ValidationFailed(
            "AI isn't set up", errors=[field_error("ai", "An administrator sets it up under Settings → AI")]
        )
    week = week_of(await settings.today(session))
    if await start(session, week):
        await session.commit()
        background.add_task(run, week)
    return await _out(session, week)
