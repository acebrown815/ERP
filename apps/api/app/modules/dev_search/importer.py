"""Developers from a CSV file: a ContactOut export (from ContactOut's own site), or any list with an email column,
added to the shared developer list so everyone can use them.

The columns are found by their names, whatever their order: an email (several email columns are fine: personal
ones are taken first), a name (or first and last name), and optionally a LinkedIn URL, job title, company,
location, headline and website. A row without a valid email is skipped. So is anyone already in the list (the
same email or the same LinkedIn profile), and anyone in the file twice: importing the same file again adds nothing.

Nothing is saved until `commit`: the person sees a preview first.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.api import CurrentUser
from app.modules.dev_search.audit_log import record
from app.modules.dev_search.models import DevCandidate

MAX_ROWS = 20_000
PREVIEW_ROWS = 50
ImportSource = Literal["contactout", "csv"]  # where the file came from: the developers' source

EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# field -> the header names taken for it (lower case, words separated by one space), best first.
HEADERS: dict[str, tuple[str, ...]] = {
    "name": ("full name", "name", "contact name", "person name"),
    "first_name": ("first name", "firstname", "given name"),
    "last_name": ("last name", "lastname", "surname", "family name"),
    "linkedin_url": ("linkedin url", "linkedin", "linkedin profile", "linkedin profile url", "profile url", "li url"),
    "title": ("job title", "title", "current title", "position", "role", "current position"),
    "company": ("company", "company name", "current company", "organization", "organisation", "employer"),
    "location": ("location", "address", "full location"),
    "city": ("city",),
    "state": ("state", "region", "province"),
    "country": ("country",),
    "headline": ("headline", "summary", "bio", "about"),
    "website": ("website", "personal website", "blog", "url"),
}
# Email columns, taken in this order; any other column with "email" in its name comes after them.
EMAIL_HEADERS = ("email", "email address", "personal email", "personal emails", "emails", "work email", "work emails")
NOT_EMAIL = ("status", "verified", "valid", "type", "source", "confidence", "score", "domain")


class UnreadableImport(Exception):
    """The file can't be read at all. The message is shown to the person importing."""


def _key(header: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", header.lower().replace("e-mail", "email")).split())


@dataclass
class Row:
    line: int
    email: str
    name: str | None
    linkedin_url: str | None
    title: str | None
    company: str | None
    location: str | None
    headline: str | None
    website: str | None


@dataclass
class Parsed:
    rows: list[Row]
    errors: list[tuple[int, str]]  # (line, why it's skipped)
    columns: dict[str, str]  # field -> the file's header used for it, to show what was understood


def _clip(value: str | None, n: int) -> str | None:
    text = " ".join((value or "").split())
    return text[:n] or None


def _linkedin(value: str | None) -> str | None:
    text = (value or "").strip()
    if not text or "linkedin.com/" not in text.lower():
        return None
    # As ContactOut's search gives them (https://www.linkedin.com/in/...), so the same person matches.
    text = re.sub(r"^(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/", "https://www.linkedin.com/", text, flags=re.I)
    return text.split("?")[0].split("#")[0].rstrip("/")[:500]


def parse(text: str) -> Parsed:
    text = text.lstrip("\ufeff")  # the byte-order mark Excel puts first
    # Comma, or semicolon / tab (Excel in some languages): whichever the header row has most of.
    first = text.split("\n", 1)[0]
    reader = csv.reader(io.StringIO(text), delimiter=max(",;\t", key=first.count))
    try:
        header = next(reader)
    except (StopIteration, csv.Error) as e:
        raise UnreadableImport("The file is empty") from e
    keys = [_key(h) for h in header]

    def find(names: tuple[str, ...]) -> int | None:
        return next((keys.index(n) for n in names if n in keys), None)

    at = {f: find(names) for f, names in HEADERS.items()}
    emails = [keys.index(n) for n in EMAIL_HEADERS if n in keys]
    emails += [i for i, k in enumerate(keys) if "email" in k and i not in emails and not any(w in k for w in NOT_EMAIL)]
    if not emails:
        raise UnreadableImport(
            "No email column found: the first row must be the column names, with one called Email "
            "(or Personal Email, Work Email, …)"
        )
    if at["website"] is not None and at["website"] == at["linkedin_url"]:
        at["website"] = None
    columns = {f: header[i] for f, i in at.items() if i is not None}
    columns["email"] = ", ".join(header[i] for i in emails)

    rows: list[Row] = []
    errors: list[tuple[int, str]] = []
    try:
        for record_ in reader:
            line = reader.line_num
            if not any(c.strip() for c in record_):
                continue
            if len(rows) + len(errors) >= MAX_ROWS:
                raise UnreadableImport(f"At most {MAX_ROWS:,} rows at once: split the file")

            def cell(f: str, r: list[str] = record_) -> str | None:
                i = at[f]
                return r[i] if i is not None and i < len(r) else None

            email = next(
                (m.group(0) for i in emails if i < len(record_) for m in [EMAIL.search(record_[i])] if m), None
            )
            if not email:
                errors.append((line, "No email"))
                continue
            name = cell("name") or " ".join(p for p in (cell("first_name"), cell("last_name")) if p and p.strip())
            location = cell("location") or ", ".join(
                p.strip() for p in (cell("city"), cell("state"), cell("country")) if p and p.strip()
            )
            linkedin, website = _linkedin(cell("linkedin_url")), _clip(cell("website"), 500)
            if linkedin is None and _linkedin(website):  # a plain "URL" column holding LinkedIn profiles
                linkedin, website = _linkedin(website), None
            rows.append(
                Row(
                    line=line,
                    email=email[:320],
                    name=_clip(name, 300),
                    linkedin_url=linkedin,
                    title=_clip(cell("title"), 300),
                    company=_clip(cell("company"), 300),
                    location=_clip(location, 300),
                    headline=_clip(cell("headline"), 2000),
                    website=website,
                )
            )
    except csv.Error as e:
        raise UnreadableImport(f"The file can't be read as CSV: {e}") from e
    if not rows and not errors:
        raise UnreadableImport("The file has no rows under its column names")
    return Parsed(rows=rows, errors=errors, columns=columns)


@dataclass
class Result:
    rows: int  # rows read (not counting empty ones)
    new: int  # added (or, in a preview, to be added)
    already: int  # already in the developer list: the same email or LinkedIn profile
    duplicates: int  # in the file more than once: only the first is taken
    errors: list[tuple[int, str]]
    columns: dict[str, str]
    preview: list[dict[str, Any]] = field(default_factory=list)  # the first new ones


async def run(
    session: AsyncSession,
    *,
    user: CurrentUser,
    text: str,
    source: ImportSource,
    label: str,
    location: str,
    commit: bool,
) -> Result:
    """Reads the file and adds the new developers (only with `commit`), found by `user`, under `label` (the list's
    "skill" filter) and `location` (its "searched location" filter)."""
    parsed = parse(text)
    label = label.strip()[:200] or "CSV import"
    location = location.strip()[:200]
    seen_emails: set[str] = set()
    seen_urls: set[str] = set()
    unique: list[Row] = []
    duplicates = 0
    for r in parsed.rows:
        url = (r.linkedin_url or "").lower()
        if r.email.lower() in seen_emails or (url and url in seen_urls):
            duplicates += 1
            continue
        seen_emails.add(r.email.lower())
        if url:
            seen_urls.add(url)
        unique.append(r)

    known_emails: set[str] = set()
    known_urls: set[str] = set()
    emails, urls = list(seen_emails), list(seen_urls)
    for start in range(0, len(emails), 5000):
        chunk = emails[start : start + 5000]
        lowered = func.lower(DevCandidate.email)
        known_emails |= set((await session.execute(select(lowered).where(lowered.in_(chunk)))).scalars())
    for start in range(0, len(urls), 5000):
        chunk = urls[start : start + 5000]
        lowered = func.lower(DevCandidate.linkedin_url)
        known_urls |= set((await session.execute(select(lowered).where(lowered.in_(chunk)))).scalars())
    new = [
        r
        for r in unique
        if r.email.lower() not in known_emails and not (r.linkedin_url and r.linkedin_url.lower() in known_urls)
    ]

    added = len(new)
    if commit:
        values = [
            {
                "source": source,
                "email": r.email,
                "name": r.name,
                "linkedin_url": r.linkedin_url,
                "title": r.title,
                "company": r.company,
                "location": r.location,
                "bio": r.headline,
                "blog": r.website,
                "profile_url": r.linkedin_url or "",
                "found_keyword": label,
                "found_location": location,
                "found_by": user.id,
            }
            for r in new
        ]
        added = 0
        for start in range(0, len(values), 1000):
            # Someone else adding the same LinkedIn profile meanwhile: skipped, not an error.
            stmt = insert(DevCandidate).values(values[start : start + 1000]).on_conflict_do_nothing()
            added += len((await session.execute(stmt.returning(DevCandidate.id))).all())
        await record(
            session,
            user,
            "developers.import",
            "dev_candidates",
            None,
            {"source": source, "label": label, "location": location, "rows": len(parsed.rows), "added": added},
        )

    return Result(
        rows=len(parsed.rows) + len(parsed.errors),
        new=added,
        already=len(unique) - len(new),
        duplicates=duplicates,
        errors=parsed.errors,
        columns=parsed.columns,
        preview=[
            {
                "line": r.line,
                "name": r.name,
                "email": r.email,
                "title": r.title,
                "company": r.company,
                "location": r.location,
                "linkedin_url": r.linkedin_url,
            }
            for r in new[:PREVIEW_ROWS]
        ],
    )
