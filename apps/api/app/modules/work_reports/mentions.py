"""Who each submitted weekly report says the work was for: the customers and projects it names, and clients it names
that aren't in the app. The Watchlist compares this with the money that came in ("possible unrecorded income",
reporting/income.py).

Three sources, combined:
- the projects the employee picked in the report (always);
- customer and project names found in the report's text (always; strict whole-word matching, app/core/names.py);
- AI (Settings → AI), which also understands nicknames, abbreviations and clients that aren't customers in the app.
  Each report is read once, after it is submitted, and again only when its text changes.

What is sent to the AI: the report's text (projects, what they did, the plan, blockers) and the names of customers and
projects in the app. Not the employee's name.
"""

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import names, rich_text
from app.core.errors import NotFound
from app.modules.ai import api as ai
from app.modules.audit import api as audit
from app.modules.parties import api as parties
from app.modules.projects import api as projects
from app.modules.work_reports import service
from app.modules.work_reports.models import NotClientName, WorkReport, WorkReportMention

log = structlog.get_logger()

MAX_REFS = 400  # customers and projects listed for the AI, each
QUOTE_LIMIT = 200
READ_LIMIT = 40  # reports read in one go (nightly, or when the Watchlist asks)

# Part of what a stored reading was made from: a change here (the instructions or the text sent) reads reports again.
PROMPT_VERSION = "2"

SYSTEM = """You help a software company make sure all the paid work its employees do is recorded. You read one \
employee's weekly report and sort out every organisation or person it names, so that work done for someone who isn't \
covered by any project in the company's books can be spotted.

You get:
- the company's projects (P1, P2, ...) with each one's customer, and its customers (C1, C2, ...). The projects the \
employee picked in this report come first, marked "picked";
- the report, with its shape kept: "## " starts a heading, "- " a list item, and lines under a heading or a numbered \
section (1., 1.1., 2.) belong to it.

For every organisation or person the report names, give one entry:
- name: as the report names it.
- relation:
  - "project": part of one of the listed projects. That is the project's own work and anything under its section \
of the report (tickets, features, products, environments), the project's customer, the people at that customer, and \
the customer's own clients, partners or users the work is for or shown to (a demo for the customer's client, a \
feature for the customer's end user). A section named after a project or its customer covers everything under it.
  - "customer": one of the listed customers, when no single project is clear.
  - "independent": the employee did, delivered or was paid for work for them, and no listed project or customer \
covers it: a client of their own. Only this needs looking into, so be sure: when the report shows it belongs to a \
listed project, it is "project".
  - "other": named but not a client: colleagues, managers or teammates, the employee's own company, job sites and \
work platforms (Upwork, LinkedIn, Outlier, Alignerr, ...) unless the report says the work was for them directly, \
tools and technologies, prospects the employee only applied or bid to.
- ref: the matching project (P..) or customer (C..) for "project" and "customer"; an empty string otherwise.
- quote: the words of the report that show it, copied exactly, at most 150 characters.
- reason: a few words on why (e.g. "under the Calisen section; the client's demo").

Use only the report. An empty list when it names no one."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "names": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "relation": {"type": "string", "enum": ["project", "customer", "independent", "other"]},
                    "ref": {"type": "string"},
                    "quote": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["name", "relation", "ref", "quote", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["names"],
    "additionalProperties": False,
}
NOTE_LIMIT = 300  # a project line's note: enough to say what the work was


@dataclass
class Refs:
    """The customers and projects the report can be matched with."""

    customers: dict[uuid.UUID, str]
    projects: dict[uuid.UUID, tuple[str, uuid.UUID | None]]  # name, customer
    # Taught by people: a project's other names (its "also known as"), and names that aren't clients.
    aliases: dict[uuid.UUID, list[str]] = field(default_factory=dict)
    not_clients: list[str] = field(default_factory=list)

    def listing(self, picked: set[uuid.UUID] = frozenset()) -> tuple[str, dict[str, tuple[str, uuid.UUID]]]:  # type: ignore[assignment]
        """The projects (those picked in the report first) and customers, with short references for the AI."""
        by_ref: dict[str, tuple[str, uuid.UUID]] = {}
        lines = ["Projects:"]
        ordered = sorted(self.projects.items(), key=lambda kv: kv[0] not in picked)[:MAX_REFS]
        for i, (pid, (name, customer)) in enumerate(ordered, start=1):
            owner = self.customers.get(customer) if customer else None
            also = self.aliases.get(pid)
            mark = " [picked]" if pid in picked else ""
            lines.append(
                f"P{i}: {name}"
                + (f" (customer: {owner})" if owner else "")
                + (f"; also known as: {', '.join(also)}" if also else "")
                + mark
            )
            by_ref[f"P{i}"] = ("project", pid)
        lines.append("Customers:")
        for i, (pid, name) in enumerate(list(self.customers.items())[:MAX_REFS], start=1):
            lines.append(f"C{i}: {name}")
            by_ref[f"C{i}"] = ("customer", pid)
        if self.not_clients:
            lines.append('Names the company has said aren\'t clients (always "other"): ' + ", ".join(self.not_clients))
        return "\n".join(lines), by_ref

    def project_named(self, name: str) -> uuid.UUID | None:
        """The project with this name or one of its other names."""
        for pid, (n, _c) in self.projects.items():
            if names.same(n, name) or any(names.same(a, name) for a in self.aliases.get(pid, [])):
                return pid
        return None

    def not_a_client(self, name: str) -> bool:
        return any(names.same(n, name) for n in self.not_clients)


async def refs(session: AsyncSession) -> Refs:
    customers = {p.id: p.name for p in await parties.choices(session, kinds=("customer",), q=None, limit=2000)}
    stmt = projects.list_stmt(q=None, status=None, customer_party_id=None, only_ids=None)
    rows = list((await session.execute(stmt.limit(2000))).scalars())
    aliases = {p.id: projects.alias_list(p) for p in rows if p.aliases}
    taught = [r.name for r in (await session.execute(select(NotClientName))).scalars()]
    return Refs(customers, {p.id: (p.name, p.customer_party_id) for p in rows}, aliases, taught)


# ---- names someone said aren't clients -----------------------------------------------------------


async def not_clients(session: AsyncSession) -> list[NotClientName]:
    return list((await session.execute(select(NotClientName).order_by(NotClientName.name))).scalars())


async def add_not_client(
    session: AsyncSession, *, name: str, note: str | None, actor_id: uuid.UUID | None
) -> NotClientName:
    key = names.key(name)
    row = (await session.execute(select(NotClientName).where(NotClientName.name_key == key))).scalars().first()
    if row is None:
        row = NotClientName(
            name_key=key, name=name.strip()[:200], note=(note or "").strip() or None, created_by=actor_id
        )
        session.add(row)
        await session.flush()
        await audit.record(
            session,
            actor_id=actor_id,
            action="work_report.not_client_added",
            entity_type="work_report_not_client",
            entity_id=row.id,
            after={"name": row.name, "note": row.note},
        )
    return row


async def remove_not_client(session: AsyncSession, *, row_id: uuid.UUID, actor_id: uuid.UUID | None) -> None:
    row = await session.get(NotClientName, row_id)
    if row is None:
        raise NotFound("Name not found")
    await audit.record(
        session,
        actor_id=actor_id,
        action="work_report.not_client_removed",
        entity_type="work_report_not_client",
        entity_id=row.id,
        before={"name": row.name, "note": row.note},
    )
    await session.delete(row)
    await session.flush()


async def picked_projects(session: AsyncSession, report: WorkReport) -> set[uuid.UUID]:
    return {x.project_id for x in (await service.projects_of(session, [report.id])).get(report.id, [])}


async def report_text(session: AsyncSession, report: WorkReport) -> str:
    """The report as text with its shape kept (headings, sections, list items): what the work was and who for."""
    lines = (await service.projects_of(session, [report.id])).get(report.id, [])
    plans = (await service.plans_of(session, [report.id])).get(report.id, [])
    project_names = await projects.names(session, [x.project_id for x in lines])
    out = []
    if lines:
        out.append("# Projects picked for this week")
        for x in sorted(lines, key=lambda x: -(x.share or 0)):
            share = f", {x.share}% of the week" if x.share is not None else ""
            note = " ".join((x.note or "").split())[:NOTE_LIMIT]
            out.append(f"- {project_names.get(x.project_id, '?')}{share}" + (f": {note}" if note else ""))
    done = rich_text.outline_of(report.done)
    if done:
        out.append(f"# What they did\n{done}")
    plan = rich_text.outline_of(report.plan_html) if report.plan_html else ""
    if not plan and plans:
        plan = "\n".join(f"- {rich_text.text_of(p.text)}" for p in plans)
    if plan:
        out.append(f"# Plan for next week\n{plan}")
    if report.blockers.strip():
        out.append(f"# Blockers\n{report.blockers.strip()}")
    return "\n".join(out)


def _hash(text: str) -> str:
    return hashlib.sha256(f"v{PROMPT_VERSION}\n{text}".encode()).hexdigest()


async def read(session: AsyncSession, cfg: ai.AiConfig, report: WorkReport, known: Refs) -> WorkReportMention | None:
    """Reads one report with AI and keeps the result. None when it has no text. Raises ai.AiUnavailable."""
    text = await report_text(session, report)
    if not text:
        return None
    listing, by_ref = known.listing(await picked_projects(session, report))
    answer = await ai.complete_json(
        cfg,
        system=SYSTEM,
        user=f"{listing}\n\nThe weekly report:\n{text}",
        schema=SCHEMA,
        max_tokens=6000,
        effort="medium",  # deciding what belongs to which project takes some thought
        feature="report_mentions",
        prompt_version=PROMPT_VERSION,
    )
    if not isinstance(answer, dict) or not isinstance(answer.get("names"), list):
        raise ai.AiUnavailable("The AI service's answer wasn't a list of names")
    found: list[dict[str, Any]] = []
    for c in answer["names"][:40]:
        if not isinstance(c, dict) or not str(c.get("name", "")).strip():
            continue
        relation = str(c.get("relation", "other"))
        ref_kind, ref_id = by_ref.get(str(c.get("ref", "")).strip().upper(), (None, None))
        if relation in ("project", "customer") and ref_id is not None:
            kind = ref_kind  # the reference decides which of the two it is
        elif relation == "independent":
            kind = "unknown"
        else:
            kind = "other"  # not a client, or "project" without saying which: nothing to check
        found.append(
            {
                "kind": kind,
                "id": str(ref_id) if ref_id and kind in ("project", "customer") else None,
                "name": str(c["name"]).strip()[:200],
                "quote": str(c.get("quote", "")).strip()[:QUOTE_LIMIT],
                "reason": str(c.get("reason", "")).strip()[:200],
            }
        )
    row = await session.get(WorkReportMention, report.id)
    if row is None:
        row = WorkReportMention(report_id=report.id, input_hash="", content={}, model="")
        session.add(row)
    row.input_hash, row.content, row.model = _hash(text), {"mentions": found}, cfg.model
    row.read_at = datetime.now(UTC)
    await session.flush()
    return row


async def read_pending(session: AsyncSession, since: date, limit: int = READ_LIMIT) -> int:
    """Reads, with AI, the submitted reports from `since` on that weren't read yet or changed since. Stops at the first
    failure (the next run tries again). Returns how many were read; 0 when AI isn't set up. The caller commits."""
    cfg = await ai.config(session)
    if cfg is None:
        return 0
    reports = list(
        (
            await session.execute(
                select(WorkReport)
                .where(WorkReport.status == "submitted", WorkReport.week_start >= since)
                .order_by(WorkReport.week_start.desc())
            )
        ).scalars()
    )
    stored = await _stored(session, [r.id for r in reports])
    known: Refs | None = None
    done = 0
    for report in reports:
        if done >= limit:
            break
        row = stored.get(report.id)
        if row is not None and row.input_hash == _hash(await report_text(session, report)):
            continue
        known = known or await refs(session)
        try:
            if await read(session, cfg, report, known):
                done += 1
        except ai.AiUnavailable as e:
            log.warning("ai.mentions_failed", report_id=str(report.id), reason=str(e))
            break
    return done


async def read_report(report_id: uuid.UUID) -> None:
    """After a report is submitted (a background task): read it now rather than at night."""
    from app.core.db import SessionLocal

    try:
        async with SessionLocal() as session:
            report = await session.get(WorkReport, report_id)
            cfg = await ai.config(session)
            if report is None or report.status != "submitted" or cfg is None:
                return
            stored = await session.get(WorkReportMention, report.id)
            if stored is not None and stored.input_hash == _hash(await report_text(session, report)):
                return  # saved again without changing its text
            await read(session, cfg, report, await refs(session))
            await session.commit()
    except Exception:
        log.exception("ai.mentions_failed", report_id=str(report_id))


async def _stored(session: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, WorkReportMention]:
    if not ids:
        return {}
    rows = await session.execute(select(WorkReportMention).where(WorkReportMention.report_id.in_(ids)))
    return {r.report_id: r for r in rows.scalars()}


@dataclass
class WorkSeen:
    """One submitted report: who it says the work was for."""

    report_id: uuid.UUID
    employee_id: uuid.UUID
    week_start: date
    project_ids: set[uuid.UUID] = field(default_factory=set)
    customer_ids: set[uuid.UUID] = field(default_factory=set)
    unknown: dict[str, str] = field(default_factory=dict)  # a client not in the app: name as written → quote
    quotes: dict[uuid.UUID, str] = field(default_factory=dict)  # project or customer → the words that named it
    read_by_ai: bool = False


async def work_seen(session: AsyncSession, since: date) -> list[WorkSeen]:
    """Every submitted report from `since` on, with the customers and projects it names (all three sources)."""
    reports = list(
        (
            await session.execute(
                select(WorkReport)
                .where(WorkReport.status == "submitted", WorkReport.week_start >= since)
                .order_by(WorkReport.week_start)
            )
        ).scalars()
    )
    if not reports:
        return []
    ids = [r.id for r in reports]
    lines = await service.projects_of(session, ids)
    stored = await _stored(session, ids)
    known = await refs(session)
    out = []
    for r in reports:
        seen = WorkSeen(r.id, r.employee_id, r.week_start)
        for x in lines.get(r.id, []):
            seen.project_ids.add(x.project_id)
            if x.note:
                seen.quotes.setdefault(x.project_id, x.note)
        text = await report_text(session, r)
        for pid, (name, _customer) in known.projects.items():
            for n, shortest in ((name, names.MIN_LENGTH), *((a, 2) for a in known.aliases.get(pid, []))):
                if names.named_in(text, n, shortest):
                    seen.project_ids.add(pid)
                    seen.quotes.setdefault(pid, names.quote_around(text, n))
                    break
        for cid, name in known.customers.items():
            if names.named_in(text, name):
                seen.customer_ids.add(cid)
                seen.quotes.setdefault(cid, names.quote_around(text, name))
        row = stored.get(r.id)
        if row is not None and row.input_hash == _hash(text):
            seen.read_by_ai = True
            for m in row.content.get("mentions", []):
                ref = uuid.UUID(m["id"]) if m.get("id") else None
                if m.get("kind") == "project" and ref in known.projects:
                    seen.project_ids.add(ref)
                    seen.quotes.setdefault(ref, m.get("quote", ""))
                elif m.get("kind") == "customer" and ref in known.customers:
                    seen.customer_ids.add(ref)
                    seen.quotes.setdefault(ref, m.get("quote", ""))
                elif m.get("kind") == "unknown" and m.get("name"):
                    # Work for a client of their own, as the AI judged it ("independent"). Since then it may have
                    # been added as a customer, as a project or one of a project's other names, or set aside as not
                    # a client. Names that are "other" (colleagues, platforms, a project's end client) are never
                    # findings.
                    if known.not_a_client(m["name"]):
                        continue
                    customer = next((cid for cid, n in known.customers.items() if names.same(n, m["name"])), None)
                    project = known.project_named(m["name"])
                    if customer or project:
                        target = customer or project
                        (seen.customer_ids if customer else seen.project_ids).add(target)  # type: ignore[arg-type]
                        seen.quotes.setdefault(target, m.get("quote", ""))  # type: ignore[arg-type]
                    else:
                        seen.unknown.setdefault(m["name"], m.get("quote", ""))
        out.append(seen)
    return out


def project_customers(known: Refs) -> dict[uuid.UUID, uuid.UUID]:
    return {pid: c for pid, (_n, c) in known.projects.items() if c is not None}
