"""Clean, enrich and filter scraped jobs, and their identity across runs. From job-scraper's scrape.py, unchanged in
what it keeps."""

import functools
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.modules.job_scrape.engine.geolocation import REGION_COUNTRIES, location_places

Job = dict[str, Any]
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def clean_job_data(jobs: list[Job]) -> list[Job]:
    """Keep entries with a usable title, URL and company, and give each its ``key``."""
    cleaned = []
    for job in jobs:
        if (
            (job.get("title") or "").strip().lower() in ("", "not specified", "n/a", "unknown")
            or not job.get("url")
            or not (job.get("company") or job.get("company_slug"))
        ):
            continue
        job["key"] = get_dedup_key(job)
        if job["key"]:
            cleaned.append(job)
    return cleaned


@functools.cache
def _salary_lookup() -> tuple[dict[str, Any], dict[str, Any]]:
    path = DATA_DIR / "salary_lookup.json"
    if not path.exists():
        return {}, {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("primary", {}), data.get("fallback", {})


def enrich_salary(jobs: list[Job]) -> None:
    """Median salary from the static lookup (company|title|level, then title|level)."""
    primary, fallback = _salary_lookup()
    for job in jobs:
        company = (job.get("company") or "").lower().strip()
        title = (job.get("title") or "").lower().strip()
        level = job.get("skill_level", "mid")
        salary = primary.get(f"{company}|{title}|{level}") or fallback.get(f"{title}|{level}")
        job["salary"] = salary.get("median") if salary else None


def parse_date(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def expand_countries(names: list[str]) -> set[str]:
    """ISO codes and region names ("EU", "Europe", "North America") -> set of ISO codes."""
    codes: set[str] = set()
    for name in names:
        region = REGION_COUNTRIES.get(name.strip().lower())
        codes |= region if region else {name.strip().upper()}
    return codes


def _in_countries(job: Job, countries: set[str], keep_unplaced: bool = True) -> bool:
    """On-site jobs need a parsed country in the list. Remote jobs pass if their location names an allowed country or
    region ("Remote, US", "North America"), or names no place at all ("Remote", "Anywhere") when ``keep_unplaced``.
    Remote jobs tied to other countries ("Remote - LATAM", "Brazil") or to unrecognized places are dropped. A job
    in several places ("New York, NY; London, UK") goes to every tab one of them is in."""
    placed = job.get("countries") or ([job["country"]] if job.get("country") else [])
    if placed:
        return bool(set(placed) & countries)
    if not job.get("remote"):
        return False
    codes, unknown = location_places(job.get("location"))
    if codes:
        return bool(codes & countries)
    return keep_unplaced and not unknown


def classify_role(title: str | None, roles: list[dict[str, Any]]) -> str | None:
    """Name of the first role whose title_include patterns match, or None. Order decides overlaps: "Software Engineer,
    ML Infrastructure" goes to whichever of ML/AI, DevOps/SRE or Software is listed first."""
    for role in roles:
        if any(re.search(p, title or "", re.I) for p in role.get("title_include", [])):
            return str(role["name"])
    return None


def title_wanted(tab_filters: list[dict[str, Any]]) -> Callable[[str], bool]:
    """True for a title that some tab's title checks (title_include, title_exclude, roles, role) accept. Lets a
    source with a huge number of jobs (the Workable feed) keep only those, before it builds the rest of each job."""
    groups: dict[str, tuple[list[re.Pattern[str]], list[re.Pattern[str]], list[dict[str, Any]], set[str | None]]] = {}
    for f in tab_filters:
        sig = json.dumps([f.get("title_include") or [], f.get("title_exclude") or [], f.get("roles") or []])
        if sig not in groups:
            groups[sig] = (
                [re.compile(p, re.I) for p in f.get("title_include") or []],
                [re.compile(p, re.I) for p in f.get("title_exclude") or []],
                f.get("roles") or [],
                set(),
            )
        groups[sig][3].add(f.get("role"))  # None: any role

    def wanted(title: str) -> bool:
        for include, exclude, roles, tab_roles in groups.values():
            if include and not any(p.search(title) for p in include):
                continue
            if any(p.search(title) for p in exclude):
                continue
            if roles:
                role = classify_role(title, roles)
                if role is None or (None not in tab_roles and role not in tab_roles):
                    continue
            return True
        return False

    return wanted


def apply_filters(jobs: list[Job], filters: dict[str, Any]) -> list[Job]:
    """Keep only jobs matching the filters. Empty or missing options are ignored. With ``roles`` set, a job must fall
    into some role, or into exactly ``role`` when that is set too (one tab per role)."""
    roles = filters.get("roles") or []
    role = filters.get("role")
    if role and role not in {r["name"] for r in roles}:
        raise ValueError(f"Unknown role {role!r}")
    include = [re.compile(p, re.I) for p in filters.get("title_include", [])]
    exclude = [re.compile(p, re.I) for p in filters.get("title_exclude", [])]
    levels = set(filters.get("skill_levels", []))
    countries = expand_countries(filters.get("countries", []))
    keep_unplaced = filters.get("keep_unplaced_remote", True)
    remote_only = filters.get("remote_only", False)
    exclude_recruiters = filters.get("exclude_recruiters", False)
    max_age_days = filters.get("max_age_days")
    cutoff = datetime.now(UTC) - timedelta(days=max_age_days) if max_age_days else None

    kept = []
    for job in jobs:
        # Cheap field checks first: most jobs fail these and skip the regexes below.
        if remote_only and not job.get("remote"):
            continue
        if exclude_recruiters and job.get("is_recruiter"):
            continue
        if levels and job.get("skill_level") not in levels:
            continue
        title = job.get("title") or ""
        if include and not any(p.search(title) for p in include):
            continue
        if any(p.search(title) for p in exclude):
            continue
        if roles:
            job_role = classify_role(title, roles)
            if job_role is None or (role and job_role != role):
                continue
        if countries and not _in_countries(job, countries, keep_unplaced):
            continue
        if cutoff:
            posted = parse_date(job.get("updated_at"))
            if posted and posted < cutoff:  # jobs with no date (Ashby, BambooHR) are kept: their age is unknown
                continue
        kept.append(job)
    return kept


def get_dedup_key(job: Job) -> str:
    """Stable identity for a job across runs."""
    url = job.get("url", "") or ""
    ats = job.get("ats")
    if ats == "Workday":
        match = re.search(r"/jobs/(\d+)", url)
        if match:
            return f"workday:{job.get('company', '')}:{match.group(1)}"
    if ats == "Paylocity":
        jid = job.get("id")
        if jid:
            return f"paylocity:{jid}"
        # no job_id: key on company+title so they don't collapse to one listing URL
        return f"paylocity:{job.get('company', '')}:{job.get('title', '')}"
    return str(url)


COMPANY_SUFFIXES = re.compile(r"\b(inc|llc|ltd|limited|corp|corporation|co|gmbh|hq|careers|jobs)\b")


def job_identity(company: str | None, title: str | None) -> str:
    """Company + title, normalized, so the same opening matches across job boards and reposts: "Agile-Defense" /
    "agiledefense", "Senior Engineer (Remote)" / "senior engineer"."""
    c = (company or "").lower()
    c = COMPANY_SUFFIXES.sub(" ", re.sub(r"[-_.]", " ", c))
    c = re.sub(r"[^a-z0-9]", "", c)
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", (title or "").lower())
    t = re.sub(r"\b(remote|hybrid)\b", " ", t)
    t = " ".join(re.sub(r"[^a-z0-9+#]+", " ", t).split())
    return f"{c}|{t}"
