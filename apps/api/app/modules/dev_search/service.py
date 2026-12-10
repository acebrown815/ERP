"""Developer search: GitHub tokens, search runs and the developers they find.

The collector follows the AI-Collaboration GitHub User Collector Apps Script: for each location, then each keyword,
it pages through GitHub's user search (`type:user location:"<location>" <keyword>`), queues the users of a page and
looks each one up. Public profile emails take priority; otherwise the collector checks one attributed commit from
the first public repository by last push. Commit emails are saved with their source URL for manual review.
Users without a usable email are noted (DevCheckedLogin). A user already looked up, saved or not, by anyone's search,
is never looked up again.

One step at a time (step()): the background worker calls it for every active run, so a run continues until it has
been through every location and keyword, survives restarts, and stops or pauses where it is.
"""

import csv
import io
import random
import re
import traceback
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal, cast
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import Select, delete, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup, secrets
from app.core.errors import Conflict, Forbidden, NotFound, TooManyRequests, ValidationFailed, field_error
from app.modules.auth.api import CurrentUser, active_user_ids
from app.modules.dev_search import github, proxies
from app.modules.dev_search.audit_log import record
from app.modules.dev_search.models import (
    MARK_STATUSES,
    DevCandidate,
    DevCandidateExport,
    DevCandidateMark,
    DevCheckedLogin,
    DevSearchRun,
    DevSheetExport,
    GithubToken,
)
from app.modules.rbac.api import Scope
from app.modules.settings import api as settings

log = structlog.get_logger()

PERMISSION = "dev_search.use"
ACTIVE = ("running", "paused")
NO_TOKEN_RETRY = timedelta(minutes=5)
TRANSIENT_RETRY = timedelta(minutes=1)
RUN_LOG_KEEP = 300  # entries of a search's activity log kept (the newest)
EXPIRY_WARNING = timedelta(days=7)  # a token expiring this soon is flagged on the screens
MAX_TERMS = 200

# Pacing. GitHub gives a token 5,000 requests an hour ("core") and 30 searches a minute ("search"). After each reply
# the token's remaining budget is spread evenly until it resets: a full hourly budget allows a request every 0.72s
# (slower than the worker's 1s step, so no wait), a nearly spent one waits longer, so a token slows down instead of
# hitting the limit while searches use the other tokens meanwhile. Searches come out at about one every 2s. Kept per
# GitHub account (its tokens share one limit), and in memory: the worker is one process, and a restart only forgets a
# few seconds of pacing.
_paced_until: dict[tuple[str, str], datetime] = {}  # (GitHub account, resource) -> not before
# Secondary (anti-abuse) limits in a row, per token: each waits twice as long as the last (GitHub's advice).
_strikes: dict[uuid.UUID, int] = {}
SECONDARY_MAX_WAIT = timedelta(hours=1)


def sees_all(user: CurrentUser) -> bool:
    return user.can(PERMISSION, Scope.ALL)


# ---- tokens ---------------------------------------------------------------------------------------------------------


async def all_tokens(session: AsyncSession) -> list[GithubToken]:
    """Everyone's tokens, for the shared list (never their value): by owner, in the order they were added."""
    return list(
        (
            await session.execute(
                select(GithubToken).order_by(GithubToken.user_id, GithubToken.created_at, GithubToken.id)
            )
        ).scalars()
    )


async def tokens_of(session: AsyncSession, user_id: uuid.UUID) -> list[GithubToken]:
    rows = await session.execute(
        select(GithubToken).where(GithubToken.user_id == user_id).order_by(GithubToken.created_at, GithubToken.id)
    )
    return list(rows.scalars())


async def add_token(session: AsyncSession, *, user: CurrentUser, label: str, token: str) -> GithubToken:
    """Checks the token with GitHub first (GET /user), to save the account it belongs to and refuse a wrong one."""
    token = token.strip()
    label = label.strip() or "GitHub token"
    if len(token) < 20 or any(c.isspace() for c in token):
        raise ValidationFailed("That doesn't look like a GitHub token", errors=[field_error("token", "Not a token")])
    row = GithubToken(user_id=user.id, label=label[:80], token_encrypted=secrets.encrypt(token), hint=token[-4:])
    via = await proxies.exit_for(session, row)
    if not via.ok:
        raise ValidationFailed(_no_proxy_text(via))
    reply = await github.get(token, "/user")
    await proxies.after(session, reply)
    if reply.kind == "bad_token":
        raise ValidationFailed("GitHub refused this token", errors=[field_error("token", reply.message)])
    if reply.kind == "failed":
        raise ValidationFailed(
            f"Couldn't check the token: {reply.message}", errors=[field_error("token", reply.message)]
        )
    if reply.token_expires_at and reply.token_expires_at <= datetime.now(UTC):
        raise ValidationFailed("This token has expired", errors=[field_error("token", "Expired: create a new one")])
    login = str(reply.data.get("login") or "") if reply.kind == "ok" and isinstance(reply.data, dict) else None
    row.github_login = login or None
    row.limited_until = reply.reset_at if reply.kind == "limited" else None
    row.expires_at = reply.token_expires_at
    session.add(row)
    await session.flush()
    return row


async def check_token(session: AsyncSession, *, user: CurrentUser, token_id: uuid.UUID) -> GithubToken:
    """Asks GitHub about the token again (e.g. after renewing it there): working again, or why not. Anyone who uses
    the searches may check any token (searches share them all); only its owner removes it."""
    row = await session.get(GithubToken, token_id)
    if row is None:
        raise NotFound("Token not found")
    try:
        secret = secrets.decrypt(row.token_encrypted)
    except secrets.SecretUnreadable:
        row.status, row.last_error = "invalid", "Can't be read with this server's key: add it again"
        await session.flush()
        return row
    now = datetime.now(UTC)
    via = await proxies.exit_for(session, row, now)
    if not via.ok:
        raise ValidationFailed(_no_proxy_text(via))
    reply = await github.get(secret, "/user", now=now)
    await proxies.after(session, reply, now)
    if reply.kind == "failed":
        raise ValidationFailed(f"Couldn't reach GitHub to check it: {reply.message}")
    if reply.token_expires_at:
        row.expires_at = reply.token_expires_at
    if reply.kind == "bad_token":
        row.status, row.last_error = "invalid", reply.message[:300]
    elif row.expires_at and row.expires_at <= now:
        row.status, row.last_error = "invalid", f"Expired on {row.expires_at:%Y-%m-%d}"
    else:
        row.status, row.last_error = "ok", None
        row.limited_until = reply.reset_at if reply.kind == "limited" else None
        if reply.kind == "ok" and isinstance(reply.data, dict) and reply.data.get("login"):
            row.github_login = str(reply.data["login"])[:100]
    await session.flush()
    return row


async def delete_token(session: AsyncSession, *, user: CurrentUser, token_id: uuid.UUID) -> None:
    row = await session.get(GithubToken, token_id)
    if row is None or row.user_id != user.id:
        raise NotFound("Token not found")
    await session.delete(row)
    await session.flush()


def _no_proxy_text(via: proxies.Exit) -> str:
    """No proxy can be used now: why, and until when."""
    when = f" until {via.wait_until:%H:%M} UTC" if via.wait_until else ""
    return (
        f"No proxy can be used{when}: they're all resting after problems, or their last check failed. "
        "Check them under Sourcing → Keys & Proxies → Proxies (one that works is used again at once)."
    )


def _account(token: GithubToken) -> str:
    """GitHub counts limits per account, not per token: tokens of one account share its pace."""
    return (token.github_login or str(token.id)).lower()


def _paced(token: GithubToken, resource: str, now: datetime) -> bool:
    return _paced_until.get((_account(token), resource), now) > now


async def _token_pool(session: AsyncSession) -> list[GithubToken]:
    """The tokens every search may use: everyone's (shared), but not those of someone deactivated (a person who left
    shouldn't have their GitHub account keep working for the team)."""
    rows = list((await session.execute(select(GithubToken).order_by(GithubToken.created_at, GithubToken.id))).scalars())
    active = await active_user_ids(session, {t.user_id for t in rows})
    return [t for t in rows if t.user_id in active]


async def _usable_token(session: AsyncSession, now: datetime, resource: str) -> tuple[GithubToken, str] | None:
    """A random working token of the shared pool, not at its limit nor slowed down for `resource`: picked again for
    every request, which spreads the work over all of them. Pacing is per GitHub account, so every search using an
    account's tokens shares its one budget."""
    pool = await _token_pool(session)
    random.shuffle(pool)
    for row in pool:
        if row.status == "ok" and row.expires_at and row.expires_at <= now:
            row.status, row.last_error = "invalid", f"Expired on {row.expires_at:%Y-%m-%d}"
        if row.status != "ok" or (row.limited_until and row.limited_until > now):
            continue  # a token at its limit is used again once the limit lifts
        if _paced(row, resource, now):
            continue
        try:
            return row, secrets.decrypt(row.token_encrypted)
        except secrets.SecretUnreadable:
            row.status, row.last_error = "invalid", "Can't be read with this server's key: add it again"
    return None


# ---- runs -----------------------------------------------------------------------------------------------------------


def _terms(values: list[str], field: str) -> list[str]:
    out: list[str] = []
    for v in values:
        v = " ".join(v.split())[:200]
        if v and v.lower() not in {x.lower() for x in out}:
            out.append(v)
    if not out:
        raise ValidationFailed("Add at least one", errors=[field_error(field, "Add at least one")])
    if len(out) > MAX_TERMS:
        raise ValidationFailed(f"At most {MAX_TERMS}", errors=[field_error(field, f"At most {MAX_TERMS}")])
    return out


DAILY_LIMIT_LOCK = 7_401_732  # advisory lock: two searches started at once can't both take the last one left


@dataclass
class DailySearches:
    """Searches started today (company time zone), everyone together, against the company's daily limit."""

    limit: int | None  # None: no limit
    used: int
    resets_at: datetime

    @property
    def left(self) -> int | None:
        return None if self.limit is None else max(0, self.limit - self.used)


async def searches_today(session: AsyncSession) -> DailySearches:
    company = await settings.get_company(session)
    zone = ZoneInfo(company.timezone)
    start = datetime.combine(await settings.today(session), time(), tzinfo=zone)
    raw = await settings.policy(session, SEARCHES_PER_DAY)
    used = await session.scalar(select(func.count()).select_from(DevSearchRun).where(DevSearchRun.created_at >= start))
    return DailySearches(
        limit=None if raw in (None, "off") else int(raw),
        used=used or 0,
        resets_at=(start + timedelta(days=1)).astimezone(UTC),
    )


# Kept in the company policies; set from Sourcing -> Developers -> GitHub search.
SEARCHES_PER_DAY = "dev_searches_per_day"


async def set_searches_per_day(session: AsyncSession, user: CurrentUser, value: str) -> None:
    """Anyone with GitHub access (the route requires it), from the Searches page. Validated, and audited with
    who changed it, by the settings module."""
    company = await settings.get_company(session)
    await settings.update_company(
        session, actor_id=user.id, version=company.version, changes={"policies": {SEARCHES_PER_DAY: value}}
    )


class DailyLimitReached(TooManyRequests):
    code, title = "daily_search_limit", "Today's searches are used up"


class DuplicateSearch(Conflict):
    """Someone already ran a search with the same conditions: starting it again needs confirming."""

    code, title = "duplicate_search", "The same search was already run"


def _same_terms(a: list[str], b: list[str]) -> bool:
    return {x.casefold() for x in a} == {x.casefold() for x in b}


def _searched_pairs(run: DevSearchRun) -> set[tuple[str, str]]:
    """The (location, skill) searches a run has been all the way through."""
    locations, keywords = [x.casefold() for x in run.locations], [x.casefold() for x in run.keywords]
    if run.status == "done":
        return {(loc, kw) for loc in locations for kw in keywords}
    pairs = {(loc, kw) for loc in locations[: run.location_index] for kw in keywords}
    if run.location_index < len(locations):
        pairs |= {(locations[run.location_index], kw) for kw in keywords[: run.keyword_index]}
    return pairs


@dataclass
class DuplicateCheck:
    same: list[DevSearchRun]  # anyone's searches with exactly these locations and skills (any order or case)
    already_searched: int  # of the location and skill pairs asked for, how many someone has been through
    total: int


async def check_duplicates(session: AsyncSession, *, locations: list[str], keywords: list[str]) -> DuplicateCheck:
    locations, keywords = _terms(locations, "locations"), _terms(keywords, "keywords")
    runs = list((await session.execute(select(DevSearchRun).order_by(DevSearchRun.created_at.desc()))).scalars())
    same = [r for r in runs if _same_terms(r.locations, locations) and _same_terms(r.keywords, keywords)]
    wanted = {(loc.casefold(), kw.casefold()) for loc in locations for kw in keywords}
    searched: set[tuple[str, str]] = set()
    for r in runs:
        searched |= _searched_pairs(r)
    return DuplicateCheck(same=same, already_searched=len(wanted & searched), total=len(wanted))


# ---- how big a search is ----------------------------------------------------------------------------------------
# Every location is searched with every skill, each pair up to 1,000 GitHub users, and each user costs one to five
# requests (profile; when it has no email, their repo list and the commits of up to github.REPOS_CHECKED repos until
# one shows an email). A GitHub account allows 5,000 requests an hour, so a long list of each can mean days of work
# that holds up everyone else's searches.

CORE_PER_HOUR = 5000  # GitHub's REST limit per account
SEARCH_PER_HOUR = 30 * 60  # its search limit per account (30 a minute)
REQUESTS_PER_USER = 3.5  # the profile, plus the repo list and a commit list or more for most (few show an email)
HISTORY_MIN_SEARCHES = 20  # pairs finished before past searches' yield is trusted over the 1,000 a pair can hold
WARN_HOURS = 4.0  # longer: started only once confirmed
MAX_HOURS = 24.0  # longer: not started (fewer locations or skills, or more GitHub accounts)


Verdict = Literal["ok", "long", "too_big"]


@dataclass
class Estimate:
    searches: int  # location and skill pairs
    new_searches: int  # of those, the ones nobody has been through (the others' users are skipped, already known)
    users: int  # GitHub users to look up, about
    accounts: int  # GitHub accounts with a working token, sharing the work
    hours: float
    verdict: Verdict  # "long": started once confirmed; "too_big": refused


async def estimate(session: AsyncSession, *, locations: list[str], keywords: list[str]) -> Estimate:
    """About how long a search would take with the GitHub tokens there are."""
    locations, keywords = _terms(locations, "locations"), _terms(keywords, "keywords")
    found = await check_duplicates(session, locations=locations, keywords=keywords)
    new = found.total - found.already_searched
    done, checked = (
        await session.execute(select(func.sum(DevSearchRun.searches_done), func.sum(DevSearchRun.checked)))
    ).one()
    per_search = float(github.SEARCH_RESULT_CAP)
    if (done or 0) >= HISTORY_MIN_SEARCHES:
        per_search = min(per_search, max(1.0, (checked or 0) / done))
    users = round(new * per_search)
    accounts = len({_account(t) for t in await _token_pool(session) if t.status == "ok"})
    pages = found.total * max(1, -(-round(per_search) // github.PER_PAGE))
    hours = (users * REQUESTS_PER_USER / CORE_PER_HOUR + pages / SEARCH_PER_HOUR) / max(accounts, 1)
    verdict: Verdict = "too_big" if hours > MAX_HOURS else "long" if hours > WARN_HOURS else "ok"
    return Estimate(found.total, new, users, accounts, hours, verdict)


def describe_hours(hours: float) -> str:
    if hours < 1:
        return f"about {max(1, round(hours * 60))} minutes"
    if hours < 48:
        return f"about {round(hours)} hour{'s' if round(hours) != 1 else ''}"
    return f"about {round(hours / 24)} days"


def _accounts_text(n: int) -> str:
    if n == 0:
        return "no working GitHub token yet (counted as one)"
    return f"{n} GitHub account{'s' if n != 1 else ''} sharing the work"


class SearchTooBig(ValidationFailed):
    code, title = "search_too_big", "This search is too big"


class LongSearch(Conflict):
    """It would take hours: starting it needs confirming."""

    code, title = "long_search", "This search will take a long time"


async def start_run(
    session: AsyncSession,
    *,
    user: CurrentUser,
    locations: list[str],
    keywords: list[str],
    confirm_duplicate: bool = False,
    confirm_long: bool = False,
) -> DevSearchRun:
    """A new search. Their run still going, if any, is stopped first (it can be resumed later). One that would take
    more than MAX_HOURS is refused; more than WARN_HOURS, or the same conditions as an earlier search (anyone's),
    unless confirmed."""
    locations, keywords = _terms(locations, "locations"), _terms(keywords, "keywords")
    size = await estimate(session, locations=locations, keywords=keywords)
    if size.verdict == "too_big":
        raise SearchTooBig(
            f"{size.searches:,} searches (locations × skills) would mean looking up about {size.users:,} GitHub "
            f"users: {describe_hours(size.hours)} with {_accounts_text(size.accounts)}, holding up everyone else's "
            f"searches. Use fewer locations or skills (it has to fit in {MAX_HOURS:.0f} hours), or split it into "
            "smaller searches."
        )
    if size.verdict == "long" and not confirm_long:
        raise LongSearch(f"This search will take {describe_hours(size.hours)}. Start it anyway?")
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": DAILY_LIMIT_LOCK})
    today = await searches_today(session)
    if today.left == 0:
        raise DailyLimitReached(
            f"All {today.limit} of today's searches have been started (the limit is for everyone together, "
            "so GitHub isn't searched too often). Resume a stopped search, or start a new one tomorrow."
        )
    if not confirm_duplicate:
        found = await check_duplicates(session, locations=locations, keywords=keywords)
        if found.same:
            raise DuplicateSearch("A search with the same locations and skills was already run. Start it anyway?")
    now = datetime.now(UTC)
    await session.execute(
        update(DevSearchRun)
        .where(DevSearchRun.user_id == user.id, DevSearchRun.status.in_(ACTIVE))
        .values(status="stopped", note="Stopped when a new search started", resume_at=None)
    )
    run = DevSearchRun(user_id=user.id, locations=locations, keywords=keywords, last_activity_at=now)
    _log(
        run,
        now,
        "info",
        f"Started: {len(locations) * len(keywords)} searches ({len(locations)} locations × {len(keywords)} keywords), "
        f"estimated {describe_hours(size.hours)}",
    )
    session.add(run)
    await session.flush()
    await record(
        session,
        user,
        "search.started",
        "dev_search_run",
        run.id,
        {
            "locations": locations,
            "keywords": keywords,
            "searches": len(locations) * len(keywords),
            "same_as_earlier_confirmed": confirm_duplicate,
            "estimated_hours": round(size.hours, 1),
        },
    )
    return run


async def get_run(session: AsyncSession, user: CurrentUser, run_id: uuid.UUID) -> DevSearchRun:
    """Everyone with dev_search.use sees every search (shared, like the developers found)."""
    run = await session.get(DevSearchRun, run_id)
    if run is None:
        raise NotFound("Search not found")
    return run


def can_manage(user: CurrentUser, run: DevSearchRun) -> bool:
    """Stop / resume: whoever started it, or an administrator (dev_search.use at scope all)."""
    return run.user_id == user.id or sees_all(user)


async def _managed_run(session: AsyncSession, user: CurrentUser, run_id: uuid.UUID) -> DevSearchRun:
    run = await get_run(session, user, run_id)
    if not can_manage(user, run):
        raise Forbidden("Only the person who started this search can stop or resume it")
    return run


async def stop_run(session: AsyncSession, user: CurrentUser, run_id: uuid.UUID) -> DevSearchRun:
    run = await _managed_run(session, user, run_id)
    if run.status in ACTIVE:
        run.status, run.note, run.resume_at = "stopped", "Stopped", None
        _log(run, datetime.now(UTC), "info", f"Stopped by {user.full_name}")
        await session.flush()
    return run


async def resume_run(session: AsyncSession, user: CurrentUser, run_id: uuid.UUID) -> DevSearchRun:
    run = await _managed_run(session, user, run_id)
    if run.status == "done":
        raise ValidationFailed("This search has finished: start a new one")
    if run.status != "running":
        await session.execute(
            update(DevSearchRun)
            .where(DevSearchRun.user_id == run.user_id, DevSearchRun.status.in_(ACTIVE), DevSearchRun.id != run.id)
            .values(status="stopped", note="Stopped when another search resumed", resume_at=None)
        )
        run.status, run.note, run.resume_at = "running", None, None
        _log(run, datetime.now(UTC), "info", f"Resumed by {user.full_name}")
        await session.flush()
    return run


def runs_stmt(user: CurrentUser, *, mine: bool = False) -> Select[Any]:
    """Everyone's searches (shared), newest first; `mine`: only the user's own."""
    stmt = select(DevSearchRun).order_by(DevSearchRun.created_at.desc(), DevSearchRun.id)
    return stmt.where(DevSearchRun.user_id == user.id) if mine else stmt


def total_searches(run: DevSearchRun) -> int:
    return len(run.locations) * len(run.keywords)


# ---- found developers -----------------------------------------------------------------------------------------------


@dataclass
class CandidateFilter:
    q: str | None = None
    run_id: uuid.UUID | None = None
    location: list[str] = field(default_factory=list)  # any of these searched locations
    keyword: list[str] = field(default_factory=list)  # any of these skills
    found_by: uuid.UUID | None = None
    # "profile" (public on their GitHub profile), "commit" (from a public commit), "contactout" (revealed there, or
    # uploaded from a ContactOut export) or "csv" (uploaded from another file).
    email_source: str | None = None
    lives_in: str | None = None  # text in the location on their GitHub profile
    min_followers: int | None = None
    min_repos: int | None = None
    hireable: bool | None = None  # True: only those marked available for hire
    has_website: bool | None = None  # True: only those with a website / blog
    added_from: date | None = None  # saved on or after this day (UTC)
    added_to: date | None = None  # saved on or before this day (UTC)
    sort: str = "newest"  # see SORTS
    # Marks, any of: a status in MARK_STATUSES or "none" (not marked), by anyone; prefixed "me:" (e.g. "me:none"),
    # by the viewer (viewer_id). Unprefixed ones follow status_by ("anyone", or "me"), which also sets status_counts'.
    status: list[str] = field(default_factory=list)
    status_by: str = "anyone"
    viewer_id: uuid.UUID | None = None
    # Exported to a sheet: "any" / "none" (by anyone), "me" / "not_me" (by the viewer).
    exported: str | None = None


MAX_SEARCH_WORDS = 8
# The developer list's orders; each ends on the id, so pages never repeat or skip a row.
SORTS: dict[str, tuple[Any, ...]] = {
    "newest": (DevCandidate.created_at.desc(), DevCandidate.id),
    "oldest": (DevCandidate.created_at.asc(), DevCandidate.id),
    "followers": (DevCandidate.followers.desc(), DevCandidate.created_at.desc(), DevCandidate.id),
    "repos": (DevCandidate.public_repos.desc(), DevCandidate.created_at.desc(), DevCandidate.id),
    "name": (func.lower(func.coalesce(DevCandidate.name, DevCandidate.login)), DevCandidate.id),
    # The other way round, for the list's column headers.
    "name_desc": (func.lower(func.coalesce(DevCandidate.name, DevCandidate.login)).desc(), DevCandidate.id),
    "followers_asc": (DevCandidate.followers.asc(), DevCandidate.created_at.desc(), DevCandidate.id),
    "email": (func.lower(DevCandidate.email).asc().nulls_last(), DevCandidate.id),
    "email_desc": (func.lower(DevCandidate.email).desc().nulls_last(), DevCandidate.id),
    "location": (func.lower(DevCandidate.location).asc().nulls_last(), DevCandidate.id),
    "location_desc": (func.lower(DevCandidate.location).desc().nulls_last(), DevCandidate.id),
}


def _like(word: str) -> str:
    """`word` anywhere, matched literally (% and _ typed in a search are not wildcards)."""
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _word_matches(word: str) -> Any:
    """The word anywhere in the name, login, title, email, location, company, bio, website or the search that found
    them (models.SEARCH_COLUMNS, kept together in lower case in search_text, which a trigram index serves)."""
    return DevCandidate.search_text.like(_like(word.lower()), escape="\\")


STATUS_FILTER = re.compile(r"^(?:(me|anyone):)?(none|" + "|".join(MARK_STATUSES) + r")$")


def _marked(f: CandidateFilter, status: str | None, by: str | None = None) -> Any:
    """Developers with a mark (of `status`, or any status when None), by the viewer or by anyone (`by`, else
    f.status_by)."""
    mark = select(DevCandidateMark.candidate_id).where(DevCandidateMark.candidate_id == DevCandidate.id)
    if (by or f.status_by) == "me":
        mark = mark.where(DevCandidateMark.user_id == f.viewer_id)
    if status is not None:
        mark = mark.where(DevCandidateMark.status == status)
    return mark.exists()


def candidates_stmt(f: CandidateFilter) -> Select[Any]:
    """The developers found, shared: everyone with dev_search.use sees what everyone found."""
    stmt = select(DevCandidate).order_by(*SORTS.get(f.sort, SORTS["newest"]))
    if f.exported:
        sent = select(DevCandidateExport.candidate_id).where(DevCandidateExport.candidate_id == DevCandidate.id)
        if f.exported in ("me", "not_me"):
            sent = sent.join(DevSheetExport, DevSheetExport.id == DevCandidateExport.export_id).where(
                DevSheetExport.user_id == f.viewer_id
            )
        stmt = stmt.where(sent.exists() if f.exported in ("any", "me") else ~sent.exists())
    clauses = []
    for token in f.status:
        found = STATUS_FILTER.match(token)
        if found:
            by, status = found.groups()
            clauses.append(~_marked(f, None, by) if status == "none" else _marked(f, status, by))
    if clauses:
        stmt = stmt.where(or_(*clauses))
    if f.lives_in and f.lives_in.strip():
        stmt = stmt.where(DevCandidate.location.ilike(_like(f.lives_in.strip()), escape="\\"))
    if f.min_followers:
        stmt = stmt.where(DevCandidate.followers >= f.min_followers)
    if f.min_repos:
        stmt = stmt.where(DevCandidate.public_repos >= f.min_repos)
    if f.hireable:
        stmt = stmt.where(DevCandidate.hireable.is_(True))
    if f.has_website:
        stmt = stmt.where(DevCandidate.blog.is_not(None), DevCandidate.blog != "")
    if f.added_from:
        stmt = stmt.where(DevCandidate.created_at >= datetime.combine(f.added_from, time.min, UTC))
    if f.added_to:
        stmt = stmt.where(DevCandidate.created_at < datetime.combine(f.added_to + timedelta(days=1), time.min, UTC))
    if f.found_by:
        stmt = stmt.where(DevCandidate.found_by == f.found_by)
    if f.email_source == "profile":
        stmt = stmt.where(DevCandidate.source == "github", DevCandidate.email_commit_url.is_(None))
    elif f.email_source == "commit":
        stmt = stmt.where(DevCandidate.email_commit_url.is_not(None))
    elif f.email_source in ("contactout", "csv"):
        stmt = stmt.where(DevCandidate.source == f.email_source)
    if f.run_id:
        stmt = stmt.where(DevCandidate.run_id == f.run_id)
    if f.location:
        stmt = stmt.where(DevCandidate.found_location.in_(f.location))
    if f.keyword:
        stmt = stmt.where(DevCandidate.found_keyword.in_(f.keyword))
    if f.q and f.q.strip():
        # Every word must match somewhere (name, login, email, location, company, bio, website, the search that found
        # them): "python berlin" finds Python people in Berlin. "Exact phrases" in quotes stay one word.
        text = f.q.strip()
        words = [quoted or bare for quoted, bare in re.findall(r'"([^"]+)"|(\S+)', text)][:MAX_SEARCH_WORDS]
        lowered = text.lower()
        if lowered in ("commit", "from a commit", "private"):  # where the email came from, typed
            stmt = stmt.where(or_(_word_matches(text), DevCandidate.email_commit_url.is_not(None)))
        elif lowered in ("public", "profile", "public on profile"):
            stmt = stmt.where(or_(_word_matches(text), DevCandidate.email_commit_url.is_(None)))
        else:
            stmt = stmt.where(*(_word_matches(w) for w in words))
    return stmt


@dataclass
class Facets:
    keywords: list[tuple[str, int]]  # the skills developers were found with, and how many each
    locations: list[tuple[str, int]]  # the searched locations, and how many each


# The developer list's dropdowns (facets, finders) count every developer: about 0.5 s with 300,000 of them, and the
# page asks on every load. Kept per API process and worked out again once a developer was added (developers are never
# deleted, and what one was found with, and by whom, doesn't change), and at least every DROPDOWNS_FOR anyway: two
# searches saving at once can add developers older than the newest one already seen.
DROPDOWNS_FOR = timedelta(minutes=1)
_dropdowns: dict[str, tuple[tuple[Any, ...], datetime, Any]] = {}


async def _kept[T](session: AsyncSession, name: str, work: Callable[[], Awaitable[T]]) -> T:
    """`work()`'s result, reused while no developer was added since (the newest one's time: one index lookup)."""
    version = (await session.scalar(select(func.max(DevCandidate.created_at))),)
    now = datetime.now(UTC)
    kept = _dropdowns.get(name)
    if kept is not None and kept[0] == version and now - kept[1] < DROPDOWNS_FOR:
        return cast(T, kept[2])
    result = await work()
    _dropdowns[name] = (version, now, result)
    return result


async def facets(session: AsyncSession) -> Facets:
    """What the Skill and Searched location filters offer: every value found, most developers first."""
    return await _kept(session, "facets", lambda: _facets(session))


async def _facets(session: AsyncSession) -> Facets:

    async def counts(column: Any) -> list[tuple[str, int]]:
        n = func.count()
        rows = await session.execute(select(column, n).group_by(column).order_by(n.desc(), column))
        return [(str(v), int(c)) for v, c in rows.all() if v]

    return Facets(
        keywords=await counts(DevCandidate.found_keyword), locations=await counts(DevCandidate.found_location)
    )


CSV_COLUMNS = [
    "login",
    "name",
    "email",
    "location",
    "company",
    "blog",
    "twitter",
    "hireable",
    "public_repos",
    "followers",
    "profile_url",
    "found_location",
    "found_keyword",
    "created_at",
    "email_source",
    "email_commit_url",
    # Added with ContactOut, at the end so existing columns keep their place.
    "source",
    "linkedin_url",
    "title",
]


async def email_sources(session: AsyncSession, f: CandidateFilter) -> dict[str, int]:
    """How many of the developers matching `f` (whatever its email_source) have a GitHub profile email, a commit
    one, one from ContactOut, and one uploaded from a CSV file."""
    matching = candidates_stmt(CandidateFilter(**{**f.__dict__, "email_source": None})).order_by(None).subquery()
    from_commit = matching.c.email_commit_url.is_not(None)
    from_github = matching.c.source == "github"
    row = (
        await session.execute(
            select(
                func.count().filter(from_github, ~from_commit),
                func.count().filter(from_commit),
                func.count().filter(matching.c.source == "contactout"),
                func.count().filter(matching.c.source == "csv"),
            )
        )
    ).one()
    return {"profile": int(row[0]), "commit": int(row[1]), "contactout": int(row[2]), "csv": int(row[3])}


async def status_counts(session: AsyncSession, f: CandidateFilter) -> dict[str, int]:
    """Of the developers matching `f` (whatever its status), how many are not marked and how many have each status,
    by the viewer or by anyone (f.status_by). By anyone, a developer two people marked differently counts in both."""
    rest = CandidateFilter(**{**f.__dict__, "status": []})
    matching = candidates_stmt(rest).order_by(None).with_only_columns(DevCandidate.id).subquery()
    # One pass over the marks, a row per developer saying which statuses they have, joined to those matching:
    # far faster on a long list than looking each developer's marks up once per status.
    marks = select(
        DevCandidateMark.candidate_id,
        *(func.bool_or(DevCandidateMark.status == s).label(s) for s in MARK_STATUSES),
    ).group_by(DevCandidateMark.candidate_id)
    if f.status_by == "me":
        marks = marks.where(DevCandidateMark.user_id == f.viewer_id)
    m = marks.subquery()
    columns = [func.count().filter(m.c.candidate_id.is_(None))]
    columns += [func.count().filter(m.c[s].is_(True)) for s in MARK_STATUSES]
    joined = matching.outerjoin(m, m.c.candidate_id == matching.c.id)
    row = (await session.execute(select(*columns).select_from(joined))).one()
    return dict(zip(("none", *MARK_STATUSES), (int(n) for n in row), strict=True))


MAX_BULK = 5000  # developers one status change may cover


async def matching_ids(session: AsyncSession, f: CandidateFilter) -> list[uuid.UUID]:
    stmt = candidates_stmt(f).order_by(None).with_only_columns(DevCandidate.id).limit(MAX_BULK + 1)
    ids = list((await session.execute(stmt)).scalars())
    if len(ids) > MAX_BULK:
        raise ValidationFailed(f"That's more than {MAX_BULK:,} developers: narrow the filters first")
    return ids


async def set_status(
    session: AsyncSession,
    *,
    user: CurrentUser,
    status: str | None,
    ids: list[uuid.UUID] | None = None,
    matching: CandidateFilter | None = None,
) -> int:
    """Set the viewer's own status on the developers `ids` (or every one matching `matching`); None clears it.
    Others' marks are never touched. Returns how many developers it covered."""
    if status is not None and status not in MARK_STATUSES:
        raise ValidationFailed("Unknown status", errors=[field_error("status", "Unknown status")])
    if matching is not None:
        targets = await matching_ids(session, matching)
    else:
        if not ids:
            raise ValidationFailed("Choose at least one developer")
        if len(set(ids)) > MAX_BULK:
            raise ValidationFailed(f"At most {MAX_BULK:,} developers at once")
        # Only developers that exist (one removed meanwhile is skipped, not an error).
        targets = list((await session.execute(select(DevCandidate.id).where(DevCandidate.id.in_(set(ids))))).scalars())
    if not targets:
        return 0
    if status is None:
        await session.execute(
            delete(DevCandidateMark).where(
                DevCandidateMark.user_id == user.id, DevCandidateMark.candidate_id.in_(targets)
            )
        )
    else:
        now = datetime.now(UTC)
        for start in range(0, len(targets), 1000):
            stmt = insert(DevCandidateMark).values(
                [
                    {"candidate_id": cid, "user_id": user.id, "status": status, "updated_at": now}
                    for cid in targets[start : start + 1000]
                ]
            )
            await session.execute(
                stmt.on_conflict_do_update(
                    index_elements=[DevCandidateMark.candidate_id, DevCandidateMark.user_id],
                    set_={"status": stmt.excluded.status, "updated_at": stmt.excluded.updated_at},
                )
            )
    return len(targets)


@dataclass
class Removed:
    removed: int
    not_yours: int  # found by someone else: only they, or an administrator, may remove them


async def remove_candidates(
    session: AsyncSession,
    *,
    user: CurrentUser,
    ids: list[uuid.UUID] | None = None,
    matching: CandidateFilter | None = None,
) -> Removed:
    """Take the developers `ids` (or every one matching `matching`) off the shared list, with everyone's marks on them.
    Anyone removes the ones they found; an administrator removes any. GitHub users removed are noted as looked up, so
    later searches don't bring them back."""
    if matching is not None:
        targets = await matching_ids(session, matching)
    else:
        if not ids:
            raise ValidationFailed("Choose at least one developer")
        if len(set(ids)) > MAX_BULK:
            raise ValidationFailed(f"At most {MAX_BULK:,} developers at once")
        targets = list(set(ids))
    if not targets:
        return Removed(0, 0)
    rows = (
        await session.execute(
            select(DevCandidate.id, DevCandidate.login, DevCandidate.email, DevCandidate.found_by).where(
                DevCandidate.id.in_(targets)
            )
        )
    ).all()
    allowed = [r for r in rows if sees_all(user) or r.found_by == user.id]
    if allowed:
        now = datetime.now(UTC)
        logins = sorted({r.login.lower() for r in allowed if r.login})
        for start in range(0, len(logins), 1000):
            stmt = insert(DevCheckedLogin).values(
                [{"login": login, "checked_at": now} for login in logins[start : start + 1000]]
            )
            await session.execute(stmt.on_conflict_do_update(index_elements=["login"], set_={"checked_at": now}))
        await session.execute(delete(DevCandidate).where(DevCandidate.id.in_([r.id for r in allowed])))
        await record(
            session,
            user,
            "developers.remove",
            "dev_candidates",
            None,
            {
                "developers": len(allowed),
                **({"all_matching": True, **filter_summary(matching)} if matching is not None else {}),
                "emails": [r.email for r in allowed[:200]],  # who they were (the first 200)
            },
        )
    return Removed(len(allowed), len(rows) - len(allowed))


async def marks_of(session: AsyncSession, candidate_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[DevCandidateMark]]:
    """Everyone's marks on these developers, most recent first."""
    out: dict[uuid.UUID, list[DevCandidateMark]] = {cid: [] for cid in candidate_ids}
    if not candidate_ids:
        return out
    rows = await session.execute(
        select(DevCandidateMark)
        .where(DevCandidateMark.candidate_id.in_(candidate_ids))
        .order_by(DevCandidateMark.updated_at.desc())
    )
    for m in rows.scalars():
        out[m.candidate_id].append(m)
    return out


STATUS_LABELS = {"seen": "Seen", "contacted": "Contacted", "replied": "Replied", "not_fit": "Not a fit"}


async def finders(session: AsyncSession) -> list[tuple[uuid.UUID, int]]:
    """Who found developers, and how many each, most first."""
    return await _kept(session, "finders", lambda: _finders(session))


async def _finders(session: AsyncSession) -> list[tuple[uuid.UUID, int]]:
    n = func.count(DevCandidate.id)
    rows = await session.execute(
        select(DevCandidate.found_by, n)
        .where(DevCandidate.found_by.is_not(None))
        .group_by(DevCandidate.found_by)
        .order_by(n.desc())
    )
    return [(uid, count) for uid, count in rows.all() if uid is not None]


def filter_summary(f: CandidateFilter) -> dict[str, Any]:
    """The filters set (for the audit log): what was searched, without the viewer or the empty ones."""
    defaults = {"sort": "newest", "status_by": "anyone"}
    return {
        k: (str(v) if isinstance(v, (uuid.UUID, date)) else v)
        for k, v in f.__dict__.items()
        if k != "viewer_id" and v not in (None, "", [], False) and defaults.get(k) != v
    }


async def candidates_csv(session: AsyncSession, f: CandidateFilter) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([*CSV_COLUMNS, "found_by", "my_status", "team_status"])
    rows = list((await session.execute(candidates_stmt(f))).scalars())
    marks = await marks_of(session, [c.id for c in rows])
    names = await lookup.resolve(
        session, "user", [*(c.found_by for c in rows), *(m.user_id for ms in marks.values() for m in ms)]
    )
    for c in rows:
        row = [
            "" if (v := getattr(c, col)) is None else v.isoformat() if col == "created_at" else v for col in CSV_COLUMNS
        ]
        row.append(names.get(c.found_by, "") if c.found_by else "")
        mine = next((m.status for m in marks[c.id] if m.user_id == f.viewer_id), None)
        row.append(STATUS_LABELS[mine] if mine else "")
        row.append("; ".join(f"{names.get(m.user_id, 'Unknown')}: {STATUS_LABELS[m.status]}" for m in marks[c.id]))
        if c.email_commit_url and c.email.startswith(("=", "+", "-", "@")):
            # A Git author controls this field; don't let a spreadsheet evaluate it as a formula.
            row[CSV_COLUMNS.index("email")] = "'" + c.email
        writer.writerow(row)
    return out.getvalue()


# ---- the collector --------------------------------------------------------------------------------------------------


def _clip(value: Any, n: int) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text[:n] or None


LogLevel = Literal["info", "warn", "error"]


def _log(run: DevSearchRun, now: datetime, level: LogLevel, text: str, detail: dict[str, Any] | None = None) -> None:
    """Adds to the search's activity log (shown on the Searches page: the server's logs can't be read from the app).
    The same message again, e.g. the same failure every minute, is counted on the last entry rather than repeated."""
    entries = list(run.log or [])
    last = entries[-1] if entries else None
    text = text[:500]
    if last and last.get("text") == text and last.get("level") == level:
        entries[-1] = {
            **last,
            "at": now.isoformat(),
            "count": int(last.get("count", 1)) + 1,
            "detail": detail or last.get("detail"),
        }
    else:
        entries.append({"at": now.isoformat(), "level": level, "text": text, "count": 1, "detail": detail})
    run.log = entries[-RUN_LOG_KEEP:]  # a new list: JSONB changes are only saved on assignment
    (log.info if level == "info" else log.warning)("dev_search.run_log", run_id=str(run.id), text=text, detail=detail)


def _move_next(run: DevSearchRun, now: datetime) -> None:
    """The next keyword, or the next location's first. Past the last location the run is done once its queue is
    empty (step())."""
    if run.location_index < len(run.locations) and run.keyword_index < len(run.keywords):
        _log(
            run,
            now,
            "info",
            f'Finished "{run.keywords[run.keyword_index]}" in {run.locations[run.location_index]} '
            f"({run.searches_done + 1} of {len(run.locations) * len(run.keywords)})",
        )
    run.page = 1
    run.keyword_index += 1
    run.searches_done += 1
    if run.keyword_index >= len(run.keywords):
        run.keyword_index = 0
        run.location_index += 1


def _pause(run: DevSearchRun, until: datetime, note: str, reply: github.Reply | None = None) -> None:
    run.status, run.resume_at, run.note = "paused", until, note[:300]
    _log(run, datetime.now(UTC), "warn", note, reply.detail if reply else None)


async def _known_logins(session: AsyncSession, logins: list[str]) -> set[str]:
    """Of these logins (lower case), those already looked up by anyone: saved, or checked without an email. They are
    never looked up again."""
    wanted = list({x.lower() for x in logins})
    if not wanted:
        return set()
    saved = await session.execute(
        select(func.lower(DevCandidate.login)).where(func.lower(DevCandidate.login).in_(wanted))
    )
    checked = await session.execute(select(DevCheckedLogin.login).where(DevCheckedLogin.login.in_(wanted)))
    return set(saved.scalars()) | set(checked.scalars())


async def _note_checked(session: AsyncSession, login: str, now: datetime) -> None:
    stmt = insert(DevCheckedLogin).values(login=login.lower(), checked_at=now)
    await session.execute(stmt.on_conflict_do_update(index_elements=["login"], set_={"checked_at": now}))


async def _proxy_ok(session: AsyncSession, run: DevSearchRun, reply: github.Reply, now: datetime) -> bool:
    """False when the token's proxy couldn't carry the request, or GitHub refused its address: the step is tried
    again (not paused; after a few failures the proxy rests and the token moves to another)."""
    rested = await proxies.after(session, reply, now)
    if rested:
        _log(run, now, "warn", rested, reply.detail)
    if reply.proxy_failed or reply.address_refused:
        if not rested:
            _log(
                run, now, "warn", f"The token's proxy couldn't get an answer from GitHub: {reply.message}", reply.detail
            )
        return False
    return True


def _use(token: GithubToken, reply: github.Reply, now: datetime) -> bool:
    """Records what GitHub said about the token. False when the run must try again with another token."""
    token.last_used_at = now
    if reply.token_expires_at:
        token.expires_at = reply.token_expires_at
    _pace(token, reply, now)
    if reply.kind == "limited":
        until = reply.reset_at or now + TRANSIENT_RETRY
        if reply.secondary:  # 1, 2, 4, 8 ... minutes while it keeps happening
            strikes = _strikes.get(token.id, 0)
            _strikes[token.id] = strikes + 1
            until = max(until, now + min(TRANSIENT_RETRY * 2**strikes, SECONDARY_MAX_WAIT))
        token.limited_until = until
        return False
    _strikes.pop(token.id, None)
    if reply.kind == "bad_token":
        token.status, token.last_error = "invalid", reply.message[:300]
        return False
    token.last_error = None
    return True


def _pace(token: GithubToken, reply: github.Reply, now: datetime) -> None:
    """Spreads what is left of the token's budget evenly until it resets (see _paced_until)."""
    budget = reply.budget
    if budget is None:
        return
    key = (_account(token), budget.resource)
    if budget.remaining <= 0:
        _paced_until[key] = max(budget.reset_at, now)
        return
    spacing = max((budget.reset_at - now).total_seconds(), 0.0) / budget.remaining
    _paced_until[key] = max(_paced_until.get(key, now), now) + timedelta(seconds=spacing * reply.requests)


async def _fetch_page(session: AsyncSession, run: DevSearchRun, token: GithubToken, secret: str, now: datetime) -> None:
    location, keyword = run.locations[run.location_index], run.keywords[run.keyword_index]
    if (run.page - 1) * github.PER_PAGE >= github.SEARCH_RESULT_CAP:
        _move_next(run, now)
        return
    reply = await github.get(secret, github.search_path(location, keyword, run.page), now=now)
    if not await _proxy_ok(session, run, reply, now) or not _use(token, reply, now):
        return
    if reply.kind == "failed":
        _pause(
            run,
            now + TRANSIENT_RETRY,
            f'GitHub search failed ("{keyword}" in {location}, page {run.page}), trying again shortly: {reply.message}',
            reply,
        )
        return
    items = reply.data.get("items") if reply.kind == "ok" and isinstance(reply.data, dict) else None
    if not items:  # no (more) results, or a query GitHub can't run
        _move_next(run, now)
        return
    run.queue = [str(i["login"]) for i in items if isinstance(i, dict) and i.get("login")]
    run.queue_location, run.queue_keyword = location, keyword
    if len(items) < github.PER_PAGE:  # a short page is the last one
        _move_next(run, now)
    else:
        run.page += 1


async def _check_user(session: AsyncSession, run: DevSearchRun, token: GithubToken, secret: str, now: datetime) -> None:
    """Looks up the next user of the queue nobody has looked up before; those already saved or checked, by anyone's
    search, are dropped without asking GitHub (and not counted as checked)."""
    known = await _known_logins(session, run.queue)
    while run.queue and run.queue[0].lower() in known:
        run.queue = run.queue[1:]
    if not run.queue:
        return
    login = run.queue[0]
    reply = await github.get(secret, github.user_path(login), now=now)
    if not await _proxy_ok(session, run, reply, now) or not _use(token, reply, now):
        return  # kept in the queue: checked again with the next token
    if reply.kind == "failed":
        _pause(
            run,
            now + TRANSIENT_RETRY,
            f"GitHub didn't answer about {login}, trying again shortly: {reply.message}",
            reply,
        )
        return
    p = reply.data if reply.kind == "ok" and isinstance(reply.data, dict) else {}
    email = _clip(p.get("email"), 320)
    email_commit_url = None
    if p and not email:
        profile_login = str(p.get("login") or login)
        reply = await github.get_commit_contact(secret, profile_login, now=now)
        if not await _proxy_ok(session, run, reply, now) or not _use(token, reply, now):
            return  # keep the user queued for the next token
        if reply.kind == "failed":
            _pause(
                run,
                now + TRANSIENT_RETRY,
                f"GitHub commit lookup for {profile_login} failed, trying again shortly: {reply.message}",
                reply,
            )
            return
        if reply.skipped:
            _log(run, now, "warn", f"No commit email for {profile_login}, moved on: {reply.skipped}", reply.detail)
        if reply.kind == "ok" and isinstance(reply.data, github.CommitContact):
            email, email_commit_url = reply.data.email, reply.data.commit_url
    if not email:
        await _note_checked(session, login, now)
    else:
        session.add(
            DevCandidate(
                login=str(p.get("login") or login)[:100],
                github_id=p.get("id") if isinstance(p.get("id"), int) else None,
                name=_clip(p.get("name"), 300),
                email=email,
                email_commit_url=email_commit_url,
                location=_clip(p.get("location"), 300),
                company=_clip(p.get("company"), 300),
                bio=_clip(p.get("bio"), 2000),
                blog=_clip(p.get("blog"), 500),
                twitter=_clip(p.get("twitter_username"), 100),
                hireable=p.get("hireable") if isinstance(p.get("hireable"), bool) else None,
                public_repos=int(p.get("public_repos") or 0),
                followers=int(p.get("followers") or 0),
                profile_url=str(p.get("html_url") or f"https://github.com/{login}")[:500],
                found_location=run.queue_location,
                found_keyword=run.queue_keyword,
                run_id=run.id,
                found_by=run.user_id,
            )
        )
        run.saved += 1
    run.queue = run.queue[1:]
    run.checked += 1


async def step(session: AsyncSession, run: DevSearchRun, now: datetime | None = None) -> None:
    """One unit of work: check the next queued user, or fetch the next search page. Caller commits."""
    now = now or datetime.now(UTC)
    if run.status == "paused":
        run.status, run.resume_at, run.note = "running", None, None
    if run.status != "running":
        return
    resource = "core" if run.queue else "search"
    picked = await _usable_token(session, now, resource)
    if picked is None:
        working = [t for t in await _token_pool(session) if t.status == "ok"]
        if any(_paced(t, resource, now) and not (t.limited_until and t.limited_until > now) for t in working):
            return  # slowed down to stay within GitHub's limit: carries on at a later step
        tokens = [t for t in working if t.limited_until]
        if tokens:
            until = min(t.limited_until for t in tokens if t.limited_until)
            _pause(run, until, f"All GitHub tokens are at GitHub's rate limit; continues at {until:%H:%M} UTC")
        else:
            _pause(run, now + NO_TOKEN_RETRY, "No working GitHub token: add one under Sourcing → Keys & Proxies")
        return
    token, secret = picked
    via = await proxies.exit_for(session, token, now)
    if not via.ok:
        until = via.wait_until or now + NO_TOKEN_RETRY
        _pause(run, until, _no_proxy_text(via))
        return
    if via.moved:
        _log(run, now, "info", f"GitHub token {token.label} (…{token.hint}) {via.moved}")
    if run.queue:
        await _check_user(session, run, token, secret, now)
    elif run.location_index < len(run.locations):
        await _fetch_page(session, run, token, secret, now)
    if run.status == "running" and not run.queue and run.location_index >= len(run.locations):
        run.status, run.finished_at, run.note = "done", now, None
        _log(run, now, "info", f"Finished: {run.checked} checked, {run.saved} saved")
    run.last_activity_at = now


async def work_once(session_factory: Any, now: datetime | None = None) -> int:
    """One step for each run that is running, or paused and due. Returns how many runs did a step."""
    now = now or datetime.now(UTC)
    async with session_factory() as session:
        # How GitHub answered through each proxy, counted in memory: saved for Sourcing -> Keys & Proxies.
        await proxies.save_stats(session)
        due = (
            (
                await session.execute(
                    select(DevSearchRun.id)
                    .where(
                        or_(
                            DevSearchRun.status == "running",
                            (DevSearchRun.status == "paused") & (DevSearchRun.resume_at <= now),
                        )
                    )
                    .order_by(DevSearchRun.last_activity_at.nulls_first())
                )
            )
            .scalars()
            .all()
        )
    done = 0
    for run_id in due:
        async with session_factory() as session:
            # Locked for the step: a Stop clicked meanwhile waits for it, then wins.
            run = await session.get(DevSearchRun, run_id, with_for_update=True)
            if run is None or run.status not in ACTIVE:
                continue
            try:
                await step(session, run, now)
                await session.commit()
                done += 1
            except Exception as exc:
                await session.rollback()
                log.exception("dev_search.step_failed", run_id=str(run_id))
                where = traceback.format_exc(limit=-4)[-1500:]
                async with session_factory() as s2:
                    failed = await s2.get(DevSearchRun, run_id)
                    if failed and failed.status in ACTIVE:
                        _pause(failed, now + TRANSIENT_RETRY, "Something went wrong; trying again shortly")
                        _log(failed, now, "error", f"Error in the search: {exc!r}", {"traceback": where})
                        await s2.commit()
    return done
