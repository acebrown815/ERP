"""Bids from a CSV file, or from a tab of the bids sheet assigned to a platform. The columns are the form's fields,
in the form's order, so a sheet tab kept by hand, a CSV file and the form in the app all match (the web app offers
the same header row as a template).
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.modules.platform_bids.models import BID_KINDS, RATE_TYPES, STATUSES

# (field, header, other headers accepted). The order is the template's: Date, Title and Link first (the same three as
# a job-board tab), then everything else, which is optional. The names suit any platform: a freelance site (Upwork),
# an AI-training platform (micro1, Outlier), a job board. Older names (Job title, Job link, Account, Connects) work.
COLUMNS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("bid_date", "Date", ("bid date", "applied", "applied on", "sent")),
    ("title", "Title", ("job title", "job", "project", "position", "role")),
    ("url", "Link", ("job link", "url", "job url", "posting")),
    ("platform", "Platform", ("site",)),  # CSV only: a sheet tab's platform is set in Settings → Bids
    ("status", "Status", ("stage",)),
    ("client", "Client", ("company", "client name", "employer")),
    ("account", "Profile", ("account", "account used", "profile used")),
    ("kind", "Type", ("bid type",)),
    ("rate_type", "Rate type", ("rate", "pay type")),
    ("amount", "Amount", ("bid", "bid amount", "price", "budget", "pay")),
    ("currency", "Currency", ()),
    ("connects", "Credits", ("connects", "connects spent", "credits spent", "bids used")),
    ("notes", "Notes", ("note", "comment", "comments")),
    ("person", "Person", ("employee", "bidder", "name")),  # CSV only, for those who record others' bids
)
HEADER_ROW = [header for _, header, _ in COLUMNS]
# A tab of the bids sheet assigned to a platform: the tab gives the platform, and the tab's owner is the person.
TAB_HEADER_ROW = [header for name, header, _ in COLUMNS if name not in ("platform", "person")]
# Only these need filling in (Date and Title on every row; Link whenever there is one). The rest is optional: an
# empty Status is Submitted, Type follows the platform (service.default_kind), Rate type is None without an amount.
MAIN_COLUMNS = ["Date", "Title", "Link"]

LABELS = {
    "kind": {"proposal": "Proposal", "application": "Application", "assessment": "Assessment"},
    "rate_type": {"fixed": "Fixed", "hourly": "Hourly", "none": "None"},
    "status": {
        "submitted": "Submitted",
        "viewed": "Viewed",
        "replied": "Replied",
        "interview": "Interview",
        "offer": "Offer",
        "hired": "Hired",
        "declined": "Declined",
        "withdrawn": "Withdrawn",
        "no_response": "No response",
    },
}
MAX_ROWS = 5_000


class UnreadableImport(Exception):
    """The file or sheet can't be read at all. The message is shown to the person importing."""


@dataclass
class Row:
    line: int  # as the person sees it: the header is line 1
    values: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _choice(kind: str, raw: str, allowed: tuple[str, ...]) -> str | None:
    k = _key(raw).replace(" ", "_")
    if k in allowed:
        return k
    for value, label in LABELS[kind].items():
        if _key(label) == _key(raw):
            return value
    return None


def _parse_date(raw: str) -> date | None:
    raw = raw.strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%d.%m.%Y", "%d %b %Y", "%b %d, %Y", "%d %B %Y", "%B %d, %Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _parse_amount(raw: str) -> Decimal | None:
    cleaned = re.sub(r"[^\d.\-]", "", raw.replace(",", ""))
    if not cleaned:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    return value if value >= 0 else None


def _columns(header: list[str], required: tuple[str, ...]) -> dict[str, int]:
    """Where each field is in the header row. Raises when a required one is missing."""
    by_header = {_key(h): i for i, h in enumerate(header) if str(h).strip()}
    where: dict[str, int] = {}
    for name, label, aliases in COLUMNS:
        for candidate in (label, *aliases, name):
            if _key(candidate) in by_header:
                where[name] = by_header[_key(candidate)]
                break
    missing = [label for name, label, _ in COLUMNS if name in required and name not in where]
    if missing:
        raise UnreadableImport(
            f"Missing column{'s' if len(missing) > 1 else ''}: {', '.join(missing)}. "
            f"The first row should be: {', '.join(HEADER_ROW)}"
        )
    return where


def _rows(where: dict[str, int], lines: list[tuple[int, list[str]]]) -> list[Row]:
    rows: list[Row] = []
    for line, cells in lines:
        if not any(c.strip() for c in cells):
            continue
        if len(rows) >= MAX_ROWS:
            raise UnreadableImport(f"At most {MAX_ROWS} rows at a time")
        raw = {name: (cells[i].strip() if i < len(cells) else "") for name, i in where.items()}
        rows.append(_row(line, raw))
    return rows


def parse(content: str) -> list[Row]:
    """The rows of a CSV text, each with its values or what is wrong with it. Blank rows are skipped."""
    if content.startswith("﻿"):
        content = content[1:]
    reader = csv.reader(io.StringIO(content))
    try:
        header = next(reader)
    except StopIteration as exc:
        raise UnreadableImport("The file is empty") from exc
    where = _columns(header, ("bid_date", "platform", "title"))
    return _rows(where, list(enumerate(reader, start=2)))


def parse_tab(header: list[str], rows: list[dict[str, Any]], platform: str) -> list[Row]:
    """A tab of the bids sheet assigned to a platform: rows keyed by header, as the sheet's web app returns them. The
    tab's platform applies to every row, so it needs no Platform column."""
    where = _columns([str(h) for h in header], ("bid_date", "title"))
    lines = []
    for i, r in enumerate(rows):
        cells = ["" if r.get(h) is None else str(r.get(h)) for h in header]
        lines.append((int(r.get("row") or i + 2), cells))
    out = _rows(where, lines)
    for row in out:
        row.values["platform"] = platform
        row.errors = [e for e in row.errors if not e.startswith("Platform")]
    return out


def _row(line: int, raw: dict[str, str]) -> Row:
    row = Row(line)
    v = row.values
    v["bid_date"] = _parse_date(raw.get("bid_date", ""))
    if v["bid_date"] is None:
        row.errors.append(f"Date '{raw.get('bid_date', '')}' isn't a date (use 2026-11-16)")
    v["platform"] = raw.get("platform", "")
    if not v["platform"]:
        row.errors.append("Platform is empty")
    v["title"] = raw.get("title", "")[:300]
    if not v["title"]:
        row.errors.append("Title is empty")
    # Left empty: Type follows the platform (see service.default_kind); Rate type is "none" without an amount.
    for name, allowed, default in (
        ("kind", BID_KINDS, None),
        ("rate_type", RATE_TYPES, None),
        ("status", STATUSES, "submitted"),
    ):
        text_ = raw.get(name, "")
        v[name] = _choice(name, text_, allowed) if text_ else default
        if text_ and v[name] is None:
            options = ", ".join(LABELS[name].values())
            row.errors.append(f"{dict((n, label) for n, label, _ in COLUMNS)[name]} '{text_}' isn't one of: {options}")
    amount = raw.get("amount", "")
    v["amount"] = _parse_amount(amount) if amount else None
    if amount and v["amount"] is None:
        row.errors.append(f"Amount '{amount}' isn't a number")
    if v["rate_type"] is None:
        v["rate_type"] = "fixed" if v["amount"] is not None else "none"
    connects = raw.get("connects", "")
    v["connects"] = int(connects) if connects.isdigit() else None
    if connects and v["connects"] is None:
        row.errors.append(f"Credits '{connects}' isn't a whole number")
    v["currency"] = (raw.get("currency") or "USD").upper()[:10]
    v["url"] = raw.get("url", "")[:1000] or None
    if v["url"] and not re.match(r"^https?://", v["url"], re.I):
        row.errors.append("Link should start with http:// or https://")
    v["account"] = raw.get("account", "")[:120] or None
    v["client"] = raw.get("client", "")[:200] or None
    v["notes"] = raw.get("notes", "")[:5000] or None
    v["person"] = raw.get("person", "") or None
    return row
