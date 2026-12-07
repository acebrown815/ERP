"""ContactOut (https://api.contactout.com): find people by job title, skills, location and more, and save the ones
chosen, with their email, to the same developer list as GitHub's.

Credits are spent in two steps, so the person decides before paying for contact details:
- count (free): how many match, and about how many have an email;
- search: up to 25 profiles a page, without contact details (1 search credit per profile returned). Each says
  whether ContactOut has an email for them;
- reveal: the emails of the profiles ticked (1 email credit per email found), saved as developers (source
  "contactout"). Profiles already in the list are never revealed again.

One company key (an administrator sets it; kept encrypted, never returned). Tests replace `transport` with an
httpx.MockTransport.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import secrets
from app.core.errors import AppError, Conflict, Forbidden, TooManyRequests, ValidationFailed, field_error
from app.modules.auth.api import CurrentUser
from app.modules.dev_search.audit_log import record
from app.modules.dev_search.models import ContactOutKey, DevCandidate

log = structlog.get_logger()

API = "https://api.contactout.com"
TIMEOUT_SECONDS = 60.0
PAGE_SIZE = 25  # ContactOut's most per page
MAX_REVEAL = 100  # one batch call
transport: httpx.AsyncBaseTransport | None = None

# The search filters offered (ContactOut's names). Lists hold up to 50 values each.
COMPANY_FILTERS = ("current", "past", "both")
LIST_FILTERS = ("job_title", "skills", "location", "company", "seniority", "years_of_experience", "industry")
SENIORITIES = ("owner / founder", "cxo", "partner", "vp", "head", "director", "manager", "senior", "entry", "intern")
EXPERIENCE = ("0_1", "1_2", "3_5", "6_10", "10")


class NoKey(Conflict):
    code, title = "contactout_no_key", "ContactOut isn't set up"

    def __init__(self) -> None:
        super().__init__("No ContactOut API key yet: an administrator adds it under Sourcing -> Keys & Proxies")


class OutOfCredits(Conflict):
    code, title = "contactout_out_of_credits", "ContactOut credits are used up"


class Refused(AppError):
    status, code, title = 502, "contactout_failed", "ContactOut didn't answer as expected"


# ---- the API --------------------------------------------------------------------------------------------------


async def _call(key: str, method: str, path: str, *, body: dict[str, Any] | None = None, params: Any = None) -> Any:
    """One ContactOut call. Raises: OutOfCredits, TooManyRequests (with when to try again), Refused (bad key,
    no access, or an error); a "not found" answer comes back as {}."""
    headers = {"token": key, "authorization": "basic", "Accept": "application/json"}
    try:
        async with httpx.AsyncClient(base_url=API, timeout=TIMEOUT_SECONDS, transport=transport) as client:
            response = await client.request(method, path, json=body, params=params, headers=headers)
    except httpx.HTTPError as e:
        raise Refused(f"Couldn't reach ContactOut: {type(e).__name__}") from e
    try:
        data = response.json()
    except ValueError:
        data = {}
    message = str(data.get("message") or data.get("error") or "") if isinstance(data, dict) else ""
    status = response.status_code
    if status == 429:
        wait = response.headers.get("retry-after")
        raise TooManyRequests(
            f"ContactOut's rate limit: try again in {wait} seconds"
            if wait
            else "ContactOut's rate limit: try again in a minute"
        )
    if status == 403:
        if "credit" in message.lower():
            raise OutOfCredits("ContactOut credits are used up: buy more, or wait for the next period")
        raise Refused(f"ContactOut refused it: {message or 'no access to this endpoint with this key'}")
    if status in (400, 401):
        raise Refused(f"ContactOut refused the request (HTTP {status}): {message or 'check the API key'}")
    if status == 404 or (isinstance(data, dict) and data.get("status_code") == 404):
        return {}
    if status >= 400:
        raise Refused(f"ContactOut returned HTTP {status}" + (f": {message}" if message else ""))
    if isinstance(data, dict) and isinstance(data.get("status_code"), int) and data["status_code"] >= 400:
        raise Refused(f"ContactOut: {message or 'HTTP ' + str(data['status_code'])}")
    return data


# ---- the key ---------------------------------------------------------------------------------------------------


def _admin(user: CurrentUser) -> None:
    from app.modules.dev_search.service import sees_all

    if not sees_all(user):
        raise Forbidden("Only an administrator can change the ContactOut key")


async def _row(session: AsyncSession) -> ContactOutKey | None:
    return (await session.execute(select(ContactOutKey))).scalar_one_or_none()


async def _key(session: AsyncSession) -> str:
    row = await _row(session)
    if row is None:
        raise NoKey()
    try:
        return secrets.decrypt(row.key_encrypted)
    except secrets.SecretUnreadable as e:
        raise Refused("The ContactOut key can't be read (the encryption key changed): add it again") from e


@dataclass
class Credits:
    """What's left this period: email, phone and search credits (None: not known)."""

    email: int | None = None
    phone: int | None = None
    search: int | None = None
    error: str | None = None  # why it couldn't be read


def _remaining(usage: dict[str, Any], prefix: str) -> int | None:
    # Postpaid keys report "remaining"; prepaid ones report the live balance as "quota".
    left = usage.get(f"{prefix}remaining")
    if left is None:
        left = usage.get(f"{prefix}quota")
    try:
        return int(left) if left is not None else None
    except (TypeError, ValueError):
        return None


async def _credits(key: str) -> Credits:
    data = await _call(key, "GET", "/v1/stats", params={"period": datetime.now(UTC).strftime("%Y-%m")})
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return Credits(error="ContactOut didn't report the credits")
    return Credits(email=_remaining(usage, ""), phone=_remaining(usage, "phone_"), search=_remaining(usage, "search_"))


@dataclass
class KeyState:
    configured: bool
    hint: str | None = None
    updated_at: datetime | None = None
    credits: Credits | None = None


async def state(session: AsyncSession) -> KeyState:
    row = await _row(session)
    if row is None:
        return KeyState(configured=False)
    try:
        credits = await _credits(await _key(session))
    except (Refused, OutOfCredits, TooManyRequests) as e:
        credits = Credits(error=str(e))
    return KeyState(configured=True, hint=row.hint, updated_at=row.updated_at, credits=credits)


async def set_key(session: AsyncSession, *, user: CurrentUser, key: str) -> None:
    """Checked with ContactOut first (its credits report), so a wrong key is refused."""
    _admin(user)
    key = key.strip()
    if len(key) < 8:
        raise ValidationFailed("That isn't a ContactOut API key", errors=[field_error("key", "Too short")])
    try:
        await _credits(key)
    except Refused as e:
        raise ValidationFailed(str(e), errors=[field_error("key", str(e))]) from e
    row = await _row(session)
    if row is None:
        row = ContactOutKey(key_encrypted="", hint="")
        session.add(row)
    row.key_encrypted, row.hint, row.updated_by = secrets.encrypt(key), key[-4:], user.id
    row.updated_at = datetime.now(UTC)
    await session.flush()


async def delete_key(session: AsyncSession, *, user: CurrentUser) -> None:
    _admin(user)
    row = await _row(session)
    if row is not None:
        await session.delete(row)
        await session.flush()


# ---- count and search ------------------------------------------------------------------------------------------


@dataclass
class Filters:
    job_title: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    location: list[str] = field(default_factory=list)
    company: list[str] = field(default_factory=list)
    seniority: list[str] = field(default_factory=list)
    years_of_experience: list[str] = field(default_factory=list)
    industry: list[str] = field(default_factory=list)
    keyword: str = ""
    current_titles_only: bool = True
    # Which employer the companies are matched against: "current", "past" or "both" (current or past).
    company_filter: str = "both"

    def clean(self) -> "Filters":
        lists = {k: [v.strip() for v in getattr(self, k) if v and v.strip()][:50] for k in LIST_FILTERS}
        bad = [s for s in lists["seniority"] if s not in SENIORITIES]
        bad += [y for y in lists["years_of_experience"] if y not in EXPERIENCE]
        if bad:
            raise ValidationFailed(f"Unknown choice: {bad[0]}")
        if self.company_filter not in COMPANY_FILTERS:
            raise ValidationFailed(f"Unknown choice: {self.company_filter}")
        out = Filters(
            **lists,
            keyword=self.keyword.strip()[:500],
            current_titles_only=self.current_titles_only,
            company_filter=self.company_filter,
        )
        if not any(lists.values()) and not out.keyword:
            raise ValidationFailed("Give at least one filter: a job title, skill, location, company or keyword")
        return out

    def body(self) -> dict[str, Any]:
        out: dict[str, Any] = {k: v for k in LIST_FILTERS if (v := getattr(self, k))}
        if self.keyword:
            out["keyword"] = self.keyword
        if self.job_title:
            out["current_titles_only"] = self.current_titles_only
        if self.company:
            out["company_filter"] = self.company_filter
        return out

    def summary(self) -> dict[str, Any]:
        return {k: v for k, v in self.body().items() if k not in ("current_titles_only", "company_filter")}


@dataclass
class Count:
    total: int
    with_email: int  # ContactOut's estimate: personal or work emails
    with_phone: int


def _int(v: Any) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


async def count(session: AsyncSession, filters: Filters) -> Count:
    """Free: how many match, before spending anything."""
    data = await _call(await _key(session), "POST", "/v1/people/count", body=filters.clean().body())
    personal, work = _int(data.get("estimated_personal_emails")), _int(data.get("estimated_work_emails"))
    return Count(
        total=_int(data.get("total_results")),
        with_email=max(personal, work),
        with_phone=_int(data.get("estimated_phones")),
    )


@dataclass
class Person:
    """One profile from a search: who they are, and whether ContactOut has an email for them. No contact details."""

    linkedin_url: str
    name: str
    title: str | None
    headline: str | None
    company: str | None
    location: str | None
    skills: list[str]
    seniority: str | None
    has_email: bool
    has_phone: bool
    candidate_id: uuid.UUID | None = None  # already in the developer list


@dataclass
class Page:
    page: int
    total: int
    people: list[Person]


def _text(v: Any, limit: int = 300) -> str | None:
    s = str(v).strip() if v not in (None, "", [], {}) else ""
    return s[:limit] or None


def _person(url: str, p: dict[str, Any]) -> Person:
    company = p.get("company")
    company_name = company.get("name") if isinstance(company, dict) else company
    location = p.get("location") or p.get("country")
    raw_available = p.get("contact_availability")
    available: dict[str, Any] = raw_available if isinstance(raw_available, dict) else {}
    raw_skills = p.get("skills")
    skills: list[Any] = raw_skills if isinstance(raw_skills, list) else []
    seniority = p.get("seniority")
    return Person(
        linkedin_url=url[:500],
        name=_text(p.get("full_name")) or url.rstrip("/").rsplit("/", 1)[-1],
        title=_text(p.get("title")),
        headline=_text(p.get("headline"), 500),
        company=_text(company_name),
        location=_text(location),
        skills=[str(s)[:80] for s in skills[:15]],
        seniority=_text(seniority[0] if isinstance(seniority, list) and seniority else seniority, 50),
        has_email=bool(available.get("personal_email") or available.get("work_email")),
        has_phone=bool(available.get("phone")),
    )


async def _saved(session: AsyncSession, urls: list[str]) -> dict[str, uuid.UUID]:
    """Of these LinkedIn URLs, the ones already in the developer list (lower-cased URL -> developer)."""
    if not urls:
        return {}
    lowered = {u.lower() for u in urls}
    rows = await session.execute(
        select(func.lower(DevCandidate.linkedin_url), DevCandidate.id).where(
            func.lower(DevCandidate.linkedin_url).in_(lowered)
        )
    )
    return {u: cid for u, cid in rows.all()}


async def search(session: AsyncSession, *, user: CurrentUser, filters: Filters, page: int) -> Page:
    """One page of profiles, without contact details: 1 search credit per profile returned."""
    filters = filters.clean()
    page = max(1, min(page, 400))
    body = {**filters.body(), "page": page, "page_size": PAGE_SIZE, "reveal_info": False}
    data = await _call(await _key(session), "POST", "/v1/people/search", body=body)
    profiles = data.get("profiles") if isinstance(data, dict) else None
    items = list(profiles.items()) if isinstance(profiles, dict) else []
    people = [_person(url, p if isinstance(p, dict) else {}) for url, p in items if url]
    saved = await _saved(session, [p.linkedin_url for p in people])
    for p in people:
        p.candidate_id = saved.get(p.linkedin_url.lower())
    raw_metadata = data.get("metadata") if isinstance(data, dict) else None
    metadata: dict[str, Any] = raw_metadata if isinstance(raw_metadata, dict) else {}
    await record(
        session,
        user,
        "contactout.search",
        "contactout",
        None,
        {**filters.summary(), "page": page, "profiles": len(people)},
    )
    return Page(page=page, total=_int(metadata.get("total_results")) or len(people), people=people)


# ---- reveal and save -------------------------------------------------------------------------------------------


@dataclass
class Chosen:
    """A profile ticked in the search results, as shown there (saved with the developer)."""

    linkedin_url: str
    name: str
    title: str | None = None
    headline: str | None = None
    company: str | None = None
    location: str | None = None
    found_keyword: str = ""  # what it was searched for (a job title, skill or keyword)
    found_location: str = ""  # the location searched, if any


@dataclass
class Revealed:
    saved: list[uuid.UUID]  # new developers
    saved_urls: list[str]  # their LinkedIn URLs, as chosen
    no_email: int  # ContactOut had no email for them (no credit spent)
    already: int  # already in the list: not revealed again
    same_email: int  # their email was already in the list (found on GitHub, say)


def _emails(value: Any) -> list[str]:
    """The emails of one profile in a batch answer: a list, or {emails: [...]} (with phones)."""
    if isinstance(value, dict):
        value = value.get("emails") or [*value.get("personal_emails", []), *value.get("work_emails", [])]
    if not isinstance(value, list):
        return []
    return [e.strip() for e in value if isinstance(e, str) and "@" in e]


async def reveal(session: AsyncSession, *, user: CurrentUser, chosen: list[Chosen]) -> Revealed:
    """Their emails (1 email credit per email found), saved as developers. Ones already in the list are skipped
    before asking, so they cost nothing."""
    unique = {c.linkedin_url.strip().lower(): c for c in chosen if c.linkedin_url.strip().startswith("http")}
    if not unique:
        raise ValidationFailed("Choose at least one profile")
    if len(unique) > MAX_REVEAL:
        raise ValidationFailed(f"At most {MAX_REVEAL} at once")
    known = await _saved(session, list(unique))
    wanted = [c for url, c in unique.items() if url not in known]
    result = Revealed(saved=[], saved_urls=[], no_email=0, already=len(unique) - len(wanted), same_email=0)
    if wanted:
        data = await _call(
            await _key(session),
            "POST",
            "/v1/people/linkedin/batch",
            body={"profiles": [c.linkedin_url.strip() for c in wanted], "include_phone": False},
        )
        found = data.get("profiles") if isinstance(data, dict) else None
        by_url = {str(k).strip().lower(): v for k, v in found.items()} if isinstance(found, dict) else {}
        emails_known = set(
            (
                await session.execute(
                    select(func.lower(DevCandidate.email)).where(
                        func.lower(DevCandidate.email).in_(
                            {e.lower() for c in wanted for e in _emails(by_url.get(c.linkedin_url.strip().lower()))}
                        )
                    )
                )
            ).scalars()
        )
        for c in wanted:
            emails = _emails(by_url.get(c.linkedin_url.strip().lower()))
            if not emails:
                result.no_email += 1
                continue
            email = next((e for e in emails if e.lower() not in emails_known), None)
            if email is None:
                result.same_email += 1
                continue
            emails_known.add(email.lower())
            row = DevCandidate(
                source="contactout",
                login=None,
                linkedin_url=c.linkedin_url.strip()[:500],
                name=_text(c.name),
                title=_text(c.title),
                email=email[:320],
                location=_text(c.location),
                company=_text(c.company),
                bio=_text(c.headline, 2000),
                profile_url=c.linkedin_url.strip()[:500],
                found_keyword=(c.found_keyword or c.title or "")[:200],
                found_location=(c.found_location or c.location or "")[:200],
                found_by=user.id,
            )
            session.add(row)
            await session.flush()
            result.saved.append(row.id)
            result.saved_urls.append(c.linkedin_url)
    await record(
        session,
        user,
        "contactout.reveal",
        "contactout",
        None,
        {
            "chosen": len(unique),
            "saved": len(result.saved),
            "no_email": result.no_email,
            "already_in_list": result.already,
            "same_email_in_list": result.same_email,
        },
    )
    log.info("dev_search.contactout_reveal", by=str(user.id), saved=len(result.saved), asked=len(wanted))
    return result
