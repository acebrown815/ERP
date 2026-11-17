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
from app.modules.ai import api as ai
from app.modules.parties import api as parties
from app.modules.projects import api as projects
from app.modules.work_reports import service
from app.modules.work_reports.models import WorkReport, WorkReportMention

log = structlog.get_logger()

MAX_REFS = 400  # customers and projects listed for the AI, each
QUOTE_LIMIT = 200
READ_LIMIT = 40  # reports read in one go (nightly, or when the Watchlist asks)

SYSTEM = """You read an employee's weekly work report for a software company and list who the work was for.

The company's customers and projects are listed with short references (C1, C2, ... for customers; P1, P2, ... for \
projects, with each project's customer). List every client, customer, company or person the report says the employee \
did work for, delivered to, talked to about work, invoiced or was paid by. For each:
- ref: the reference of the matching customer or project from the lists, if it is one of them (also when the report \
uses a nickname, an abbreviation or a person at that client). Prefer the project when the report makes clear which \
one. An empty string when it isn't in the lists.
- name: the client or project as the report names it.
- quote: the words of the report that show it, copied exactly, at most 150 characters.

Leave out: the employee's own company and colleagues; job sites and freelance platforms (Upwork, LinkedIn, Fiverr, \
Toptal, ...) unless the report says the work itself was for them; tools, libraries and technologies; prospects the \
employee only applied or bid to without doing any work. An empty list when the report names no one."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "clients": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"ref": {"type": "string"}, "name": {"type": "string"}, "quote": {"type": "string"}},
                "required": ["ref", "name", "quote"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["clients"],
    "additionalProperties": False,
}


@dataclass
class Refs:
    """The customers and projects the report can be matched with."""

    customers: dict[uuid.UUID, str]
    projects: dict[uuid.UUID, tuple[str, uuid.UUID | None]]  # name, customer

    def listing(self) -> tuple[str, dict[str, tuple[str, uuid.UUID]]]:
        lines, by_ref = ["Customers:"], {}
        for i, (pid, name) in enumerate(list(self.customers.items())[:MAX_REFS], start=1):
            lines.append(f"C{i}: {name}")
            by_ref[f"C{i}"] = ("customer", pid)
        lines.append("Projects:")
        for i, (pid, (name, customer)) in enumerate(list(self.projects.items())[:MAX_REFS], start=1):
            owner = self.customers.get(customer) if customer else None
            lines.append(f"P{i}: {name}" + (f" (customer: {owner})" if owner else ""))
            by_ref[f"P{i}"] = ("project", pid)
        return "\n".join(lines), by_ref


async def refs(session: AsyncSession) -> Refs:
    customers = {p.id: p.name for p in await parties.choices(session, kinds=("customer",), q=None, limit=2000)}
    stmt = projects.list_stmt(q=None, status=None, customer_party_id=None, only_ids=None)
    rows = (await session.execute(stmt.limit(2000))).scalars()
    return Refs(customers, {p.id: (p.name, p.customer_party_id) for p in rows})


async def report_text(session: AsyncSession, report: WorkReport) -> str:
    """The report as plain text: the parts that say what the work was and who for."""
    lines = (await service.projects_of(session, [report.id])).get(report.id, [])
    plans = (await service.plans_of(session, [report.id])).get(report.id, [])
    project_names = await projects.names(session, [x.project_id for x in lines])
    out = []
    if lines:
        out.append(
            "Projects: "
            + "; ".join(f"{project_names.get(x.project_id, '?')}" + (f" ({x.note})" if x.note else "") for x in lines)
        )
    done = rich_text.text_of(report.done)
    if done:
        out.append(f"What they did: {done}")
    if plans:
        out.append("Plan for next week: " + "; ".join(rich_text.text_of(p.text) for p in plans))
    if report.blockers.strip():
        out.append(f"Blockers: {report.blockers.strip()}")
    return "\n".join(out)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def read(session: AsyncSession, cfg: ai.AiConfig, report: WorkReport, known: Refs) -> WorkReportMention | None:
    """Reads one report with AI and keeps the result. None when it has no text. Raises ai.AiUnavailable."""
    text = await report_text(session, report)
    if not text:
        return None
    listing, by_ref = known.listing()
    answer = await ai.complete_json(
        cfg,
        system=SYSTEM,
        user=f"{listing}\n\nThe weekly report:\n{text}",
        schema=SCHEMA,
        max_tokens=3000,
    )
    if not isinstance(answer, dict) or not isinstance(answer.get("clients"), list):
        raise ai.AiUnavailable("The AI service's answer wasn't a list of clients")
    found: list[dict[str, Any]] = []
    for c in answer["clients"][:30]:
        if not isinstance(c, dict) or not str(c.get("name", "")).strip():
            continue
        kind, ref_id = by_ref.get(str(c.get("ref", "")).strip().upper(), ("unknown", None))
        found.append(
            {
                "kind": kind,
                "id": str(ref_id) if ref_id else None,
                "name": str(c["name"]).strip()[:200],
                "quote": str(c.get("quote", "")).strip()[:QUOTE_LIMIT],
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
            if names.named_in(text, name):
                seen.project_ids.add(pid)
                seen.quotes.setdefault(pid, names.quote_around(text, name))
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
                elif m.get("name"):
                    # A client the AI didn't match may since have been added as a customer or a project.
                    customer = next((cid for cid, n in known.customers.items() if names.same(n, m["name"])), None)
                    project = next((pid for pid, (n, _c) in known.projects.items() if names.same(n, m["name"])), None)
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
