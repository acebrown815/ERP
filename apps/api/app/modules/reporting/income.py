"""Possible unrecorded income (Reports → Watchlist, finance only): work that should have brought money in, with no money
recorded for it. Each finding names the employee and the customer, with the evidence, for a person to look into: a
customer paying late or a project on hold explains most of them ("Mark seen" with a note).

- unpaid_work: an employee's weekly reports (or time logged) show work for a customer week after week, while nothing
  has come in from that customer, or for its projects, for QUIET_DAYS or more;
- unknown_client: their reports name a client that isn't a customer in the app (needs AI: work_reports/mentions.py);
- hired_no_income: a bid marked Hired on a platform HIRED_GRACE_DAYS or more ago, with no money since from its project
  or from a customer with the client's name.

The detectors are plain functions over facts, tested on their own (tests/test_income_checks.py).
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import names
from app.modules.employees import api as employees
from app.modules.payments import api as payments
from app.modules.platform_bids import api as platform_bids
from app.modules.settings import api as settings
from app.modules.tasks import api as tasks
from app.modules.work_reports import api as work_reports

WEEKS = 6  # weekly reports and time looked at: this week and the five before
MIN_WEEKS = 2  # weeks with work for a customer before it counts
RECENT_DAYS = 21  # the latest of them at most this long ago: the work is still going on
QUIET_DAYS = 45  # nothing in from the customer for this long
NEVER_PAID_WEEKS = 4  # a customer who never paid: only after this many weeks of work (a new one may not be billed yet)
SERIOUS_DAYS = 90
MIN_HOURS = Decimal(4)  # time logged in a week that counts as work that week
HIRED_GRACE_DAYS = 30  # time for the first payment after a bid is won
HIRED_WINDOW_DAYS = 180
EVIDENCE = 3
NAMESPACE = uuid.UUID("5a6c1c1e-6f0e-4b52-9d43-2f1f0c7a1b10")


def pair_id(*parts: object) -> uuid.UUID:
    """A stable id for an employee-and-customer pair, so the Watchlist remembers each pair's finding on its own."""
    return uuid.uuid5(NAMESPACE, ":".join(str(p) for p in parts))


@dataclass
class Trail:
    """One employee's work for one customer over the last WEEKS weeks."""

    weeks: set[date] = field(default_factory=set)  # Mondays of weeks with work for them
    hours: Decimal = Decimal(0)
    projects: set[uuid.UUID] = field(default_factory=set)
    quotes: list[tuple[date, str]] = field(default_factory=list)


@dataclass
class Unpaid:
    weeks: int
    last_work: date
    last_paid: date | None
    days_unpaid: int | None
    severity: str


def unpaid(trail: Trail, last_paid: date | None, today: date) -> Unpaid | None:
    """Whether work for a customer went on while no money came in from them."""
    if len(trail.weeks) < MIN_WEEKS:
        return None
    last_work = max(trail.weeks)
    if (today - last_work).days > RECENT_DAYS:
        return None
    if last_paid is None:
        if len(trail.weeks) < NEVER_PAID_WEEKS:
            return None
        return Unpaid(len(trail.weeks), last_work, None, None, "high")
    days = (today - last_paid).days
    if days < QUIET_DAYS:
        return None
    serious = days >= SERIOUS_DAYS and len(trail.weeks) >= NEVER_PAID_WEEKS
    return Unpaid(len(trail.weeks), last_work, last_paid, days, "high" if serious else "medium")


@dataclass
class Finding:
    code: str
    severity: str
    employee_id: uuid.UUID
    subject_id: uuid.UUID
    subject: str
    title: str
    detail: str
    href: str
    evidence: list[str]


def _week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _evidence(quotes: list[tuple[date, str]]) -> list[str]:
    seen, out = set(), []
    for week, q in sorted(quotes, key=lambda x: x[0], reverse=True):
        if q and q not in seen:
            seen.add(q)
            out.append(f"Week of {week.isoformat()}: “{q}”")
        if len(out) >= EVIDENCE:
            break
    return out


def since(today: date) -> date:
    """The Monday of the first week looked at."""
    return _week(today) - timedelta(weeks=WEEKS - 1)


async def find(session: AsyncSession, today: date) -> list[Finding]:
    since_ = since(today)
    known = await work_reports.refs(session)
    owner = work_reports.project_customers(known)
    seen = await work_reports.work_seen(session, since_)
    hours = await tasks.hours_by_employee_project(session, date_from=since_, date_to=today)
    hired = await platform_bids.hired_between(
        session, today - timedelta(days=HIRED_WINDOW_DAYS), today - timedelta(days=HIRED_GRACE_DAYS)
    )

    # Money in, per customer and per project: the last day, and every day (for "since the bid was won").
    received: dict[uuid.UUID, list[date]] = defaultdict(list)
    for party, day, _n, _total in await payments.party_daily_totals(
        session, direction="receive", date_from=today - timedelta(days=730), date_to=today
    ):
        if party is not None:
            received[party].append(day)
    project_paid: dict[uuid.UUID, list[date]] = defaultdict(list)
    for pid, day, _total in await payments.project_daily_income(
        session, date_from=today - timedelta(days=730), date_to=today
    ):
        project_paid[pid].append(day)

    def last_paid(customer: uuid.UUID) -> date | None:
        days = list(received.get(customer, []))
        for pid, c in owner.items():
            if c == customer:
                days += project_paid.get(pid, [])
        return max(days) if days else None

    trails: dict[tuple[uuid.UUID, uuid.UUID], Trail] = defaultdict(Trail)
    unknown: dict[tuple[uuid.UUID, str], tuple[str, list[tuple[date, str]], set[date]]] = {}
    for s in seen:
        for pid in s.project_ids:
            if pid in owner:
                t = trails[(s.employee_id, owner[pid])]
                t.weeks.add(s.week_start)
                t.projects.add(pid)
                t.quotes.append((s.week_start, s.quotes.get(pid, "")))
        for cid in s.customer_ids:
            t = trails[(s.employee_id, cid)]
            t.weeks.add(s.week_start)
            t.quotes.append((s.week_start, s.quotes.get(cid, "")))
        for name, quote in s.unknown.items():
            k = (s.employee_id, names.key(name))
            entry = unknown.setdefault(k, (name, [], set()))
            entry[1].append((s.week_start, quote))
            entry[2].add(s.week_start)
    for emp, pid, week, h in hours:
        if pid in owner and h >= MIN_HOURS:
            t = trails[(emp, owner[pid])]
            t.weeks.add(_week(week))
            t.hours += h
            t.projects.add(pid)

    people = await employees.names(
        session, list({e for e, _ in trails} | {e for e, _ in unknown} | {b.employee_id for b in hired})
    )
    out: list[Finding] = []
    for (emp, customer), t in trails.items():
        u = unpaid(t, last_paid(customer), today)
        if u is None:
            continue
        who, client = people.get(emp, "?"), known.customers.get(customer, "?")
        logged = f", with {t.hours:g} hours logged on its projects" if t.hours else ""
        work = f"{who}'s weekly reports and time show work for {client} in {u.weeks} of the last {WEEKS} weeks{logged}"
        if u.last_paid is None:
            title, money = f"Working for {client}, who has never paid", f"Nothing has ever come in from {client}."
        else:
            title = f"Working for {client}, nothing in for {u.days_unpaid} days"
            money = f"The last money from {client} came in on {u.last_paid.isoformat()}, {u.days_unpaid} days ago."
        out.append(
            Finding(
                "unpaid_work",
                u.severity,
                emp,
                pair_id(emp, customer),
                f"{who} · {client}",
                title,
                f"{work} (latest: week of {u.last_work.isoformat()}). {money}",
                f"/weekly-report/people/{emp}",
                _evidence(t.quotes),
            )
        )

    company = (await settings.get_company(session)).name
    for (emp, name_key), (name, quotes, weeks) in unknown.items():
        if names.same(name, company):
            continue
        who = people.get(emp, "?")
        out.append(
            Finding(
                "unknown_client",
                "medium" if len(weeks) >= MIN_WEEKS else "low",
                emp,
                pair_id(emp, "unknown", name_key),
                f"{who} · {name}",
                f"Work for {name}, who isn't a customer here",
                f"{who}'s weekly reports name {name} as someone they worked for, in {len(weeks)} of the last {WEEKS}"
                f" weeks, but there's no customer or project of that name in the app.",
                f"/weekly-report/people/{emp}",
                _evidence(quotes),
            )
        )

    for b in hired:
        if b.project_id is not None:
            bid_customer = owner.get(b.project_id)
            paid = [d for d in project_paid.get(b.project_id, []) if d >= b.bid_date]
            if bid_customer is not None:
                paid += [d for d in received.get(bid_customer, []) if d >= b.bid_date]
            linked = "its project"
        else:
            match = (
                next((cid for cid, n in known.customers.items() if names.same(n, b.client)), None) if b.client else None
            )
            paid = [d for d in received.get(match, []) if d >= b.bid_date] if match else []
            linked = f"{known.customers[match]}" if match else ""
        if paid:
            continue
        who = people.get(b.employee_id, "?")
        days = (today - b.hired_on).days
        client = f" for {b.client}" if b.client else ""
        if linked:
            money = f"Nothing has come in from {linked} since the bid ({b.bid_date.isoformat()})."
        else:
            money = (
                "It isn't linked to a project, and no customer here has the client's name, so no payment can be"
                " matched to it."
            )
        out.append(
            Finding(
                "hired_no_income",
                "high" if days >= SERIOUS_DAYS else "medium",
                b.employee_id,
                b.id,
                f"{who} · {b.title[:80]}",
                f"Hired on {b.platform} {days} days ago, no income since",
                f"{who}'s bid “{b.title}”{client} on {b.platform} was marked Hired on {b.hired_on.isoformat()}."
                f" {money}",
                "/bidding/bids?tab=bids",
                [],
            )
        )
    return out
