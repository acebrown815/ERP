"""One fetcher per job site (ATS). From job-scraper's fetchers.py; requests go through net (the proxies).

Every fetcher takes a company slug and returns ``(slug, jobs, status_code)``. ``status_code`` is ``None`` on network
errors; 404/410 mark the slug as dead. Jobs are normalized to a common dict shape (see ``_job``).
"""

import html
import json
import random
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote

import httpx

from app.modules.job_scrape.engine import net
from app.modules.job_scrape.engine.geolocation import parse_job_location

Job = dict[str, Any]
Result = tuple[str, list[Job], int | None]

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 "
    "Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:147.0) Gecko/20100101 Firefox/147.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:147.0) Gecko/20100101 Firefox/147.0",
    "Mozilla/5.0 (X11; Linux x86_64; rv:147.0) Gecko/20100101 Firefox/147.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 "
    "Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36 "
    "Edg/144.0.0.0",
]

RECRUITER_TERMS = [
    "recruit",
    "recruiting",
    "recruiter",
    "staffing",
    "staff",
    "talent",
    "talenthub",
    "talentgroup",
    "solutions",
    "consulting",
    "placement",
    "search",
    "resources",
    "agency",
]

# guid -> company name, filled by load_paylocity()
PAYLOCITY_NAMES: dict[str, str] = {}

PAGEDATA_RE = re.compile(r"window\.pageData\s*=\s*(\{.*?\});\s*</script>", re.DOTALL)
RETRY_STATUSES = (429, 503, 502)

# Waits between retries; tests set it to a no-op.
sleep: Callable[[float], None] = time.sleep


def _jitter(low: float, high: float) -> None:
    sleep(random.uniform(low, high))


# ---- classification ----------------------------------------------------------------------------------------------


def is_recruiter_company(slug: str) -> bool:
    slug = slug.lower()
    return any(term in slug for term in RECRUITER_TERMS)


_TIER_PATTERNS = [
    (re.compile(r"\b(?:chief|cto|ceo|cfo|vp|vice president|director)\b"), 50),
    (re.compile(r"\b(?:principal|distinguished|fellow)\b"), 40),
    (re.compile(r"\b(?:staff|lead|head of)\b"), 30),
    (re.compile(r"\b(?:senior|sr\.?)\b"), 20),
    (re.compile(r"\b(?:architect|manager)\b"), 15),
    (re.compile(r"\b(?:iii|iv|v|vi)\b"), 15),
    (re.compile(r"\blevel\s*[4-9]\b"), 15),
    (re.compile(r"\bengr?\s*[4-6]\b"), 15),
    (re.compile(r"\b(?:counsel|of\s*counsel)\b"), 20),
    (re.compile(r"\b(?:attending|charge)\b"), 20),
    (re.compile(r"\b(?:ii|2)\b"), 5),
    (re.compile(r"\blevel\s*3\b"), 5),
    (re.compile(r"\b(?:associate)\b"), -10),
    (re.compile(r"\b(?:junior|jr\.?)\b"), -20),
    (re.compile(r"\bentry[\s-]?level\b"), -25),
    (re.compile(r"\b(?:i|1)\b(?!\s*-|\d)"), -15),
    (re.compile(r"\b(?:trainee|graduate|new\s*grad)\b"), -25),
    (re.compile(r"\b(?:paralegal|clerk)\b"), -15),
    (re.compile(r"\b(?:resident|clinical\s*fellow)\b"), -15),
    (re.compile(r"\b(?:aide|assistant|tech)\b"), -10),
    (re.compile(r"\bintern(?:ship)?\b"), -100),
]


def job_tier_classification(title: str | None) -> str:
    title_lower = (title or "").lower()
    score = sum(weight for pattern, weight in _TIER_PATTERNS if pattern.search(title_lower))
    if score <= -50:
        return "intern"
    if score <= -5:
        return "entry"
    if score >= 15:
        return "senior"
    return "mid"


def _job(
    company: str,
    slug: str,
    title: str | None,
    location: str,
    url: str | None,
    ats: str,
    *,
    updated_at: str | None = None,
    remote: Any = False,
    job_id: Any = None,
    departments: list[Any] | None = None,
    recruiter_name: str | None = None,
) -> Job:
    """The normalized job record shared by every fetcher."""
    parsed = parse_job_location(location)
    return {
        "company": company,
        "company_slug": slug,
        "title": title,
        "location": location,
        "remote": bool(remote) or parsed["remote"],
        "country": parsed["country"],
        "countries": parsed["countries"],
        "url": url,
        "id": job_id,
        "departments": departments or [],
        "updated_at": updated_at,
        "is_recruiter": is_recruiter_company(recruiter_name or company),
        "ats": ats,
        "skill_level": job_tier_classification(title),
        "scraped_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
    }


# ---- fetchers ----------------------------------------------------------------------------------------------------


def fetch_company_jobs_greenhouse(slug: str) -> Result:
    """https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"""
    try:
        response = net.pool().get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=30)
        if response.status_code != 200:
            return slug, [], response.status_code
        normalized = [
            _job(
                slug,
                slug,
                job.get("title"),
                (job.get("location") or {}).get("name") or "Not specified",
                job.get("absolute_url"),
                "Greenhouse",
                updated_at=job.get("updated_at"),
                job_id=job.get("id"),
                departments=[d.get("name") for d in job.get("departments", [])],
            )
            for job in response.json().get("jobs", [])
        ]
        return slug, normalized, response.status_code
    except Exception:
        return slug, [], None


ASHBY_QUERY = (
    "query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) { jobBoard: "
    "jobBoardWithTeams(organizationHostedJobsPageName: $organizationHostedJobsPageName) "
    "{ jobPostings { id title locationName } } }"
)


def fetch_company_jobs_ashby(slug: str) -> Result:
    try:
        url = "https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobBoardWithTeams"
        payload = {
            "operationName": "ApiJobBoardWithTeams",
            "variables": {"organizationHostedJobsPageName": slug},
            "query": ASHBY_QUERY,
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": random.choice(USER_AGENTS),
        }
        _jitter(0.5, 2.0)  # spreads out concurrent workers
        max_retries = 2
        for attempt in range(max_retries + 1):
            response = net.pool().post(url, json=payload, headers=headers, timeout=30)
            if response.status_code == 200:
                break
            if response.status_code in RETRY_STATUSES and attempt < max_retries:
                _jitter(2**attempt + 0.5, 2**attempt + 1.5)
                headers["User-Agent"] = random.choice(USER_AGENTS)
                continue
            return slug, [], response.status_code
        data = response.json()
        jobs = ((data.get("data") or {}).get("jobBoard") or {}).get("jobPostings") or []
        normalized = [
            _job(
                slug,
                slug,
                job.get("title", ""),
                (job.get("locationName") or "Not specified")[:50],
                f"https://jobs.ashbyhq.com/{slug}/{job.get('id')}",
                "Ashby",
                job_id=job.get("id"),
            )
            for job in jobs
        ]
        return slug, normalized, response.status_code
    except Exception:
        return slug, [], None


def fetch_company_jobs_bamboohr(slug: str) -> Result:
    """https://{slug}.bamboohr.com/careers/list"""
    url = f"https://{slug}.bamboohr.com/careers/list"
    _jitter(0.5, 2.0)
    max_retries = 2
    for attempt in range(max_retries + 1):
        headers = {"Accept": "application/json", "User-Agent": random.choice(USER_AGENTS)}
        try:
            response = net.pool().get(url, timeout=30, headers=headers)
            if response.status_code == 200:
                if "application/json" not in response.headers.get("Content-Type", ""):
                    return slug, [], 404
                normalized = []
                for job in response.json().get("result", []):
                    loc = job.get("location") or {}
                    if isinstance(loc, dict):
                        location = (
                            ", ".join(filter(None, [loc.get("city", ""), loc.get("state", "")])) or "Not specified"
                        )
                    else:
                        location = str(loc) if loc else "Not specified"
                    normalized.append(
                        _job(
                            slug,
                            slug,
                            job.get("jobOpeningName"),
                            location[:50],
                            f"https://{slug}.bamboohr.com/careers/{job.get('id')}",
                            "BambooHR",
                            job_id=job.get("id"),
                        )
                    )
                return slug, normalized, response.status_code
            if response.status_code in RETRY_STATUSES and attempt < max_retries:
                _jitter(2**attempt + 0.5, 2**attempt + 1.5)
                continue
            return slug, [], response.status_code
        except httpx.ConnectError:  # TLS problems included
            if attempt < max_retries:
                _jitter(2**attempt + 0.5, 2**attempt + 1.5)
                continue
            return slug, [], None
        except Exception:
            return slug, [], None
    return slug, [], None


def fetch_company_jobs_lever(slug: str) -> Result:
    """https://api.lever.co/v0/postings/{slug}"""
    try:
        response = net.pool().get(f"https://api.lever.co/v0/postings/{slug}", timeout=30)
        if response.status_code != 200:
            return slug, [], response.status_code
        normalized = []
        for job in response.json() or []:
            categories = job.get("categories") or {}
            created = job.get("createdAt")  # epoch millis
            updated_at = (
                datetime.fromtimestamp(created / 1000, UTC).isoformat().replace("+00:00", "Z")
                if isinstance(created, int | float)
                else None
            )
            normalized.append(
                _job(
                    slug,
                    slug,
                    job.get("text"),
                    (categories.get("location") or "Not specified")[:50],
                    job.get("hostedUrl"),
                    "Lever",
                    updated_at=updated_at,
                    remote=job.get("workplaceType") == "remote",
                    job_id=job.get("id"),
                    departments=[categories["team"]] if categories.get("team") else [],
                )
            )
        return slug, normalized, response.status_code
    except Exception:
        return slug, [], None


def _parse_workday_posted_on(text: Any) -> str | None:
    """Workday's relative string (e.g. 'Posted 2 Days Ago') as an ISO date."""
    if not text or not isinstance(text, str):
        return None
    t = text.strip().lower()
    today = datetime.now(UTC).date()
    if "today" in t:
        return today.isoformat()
    m = re.search(r"(\d+)\s+day", t)
    if m:
        return (today - timedelta(days=int(m.group(1)))).isoformat()
    m = re.search(r"(\d+)\s+week", t)
    if m:
        return (today - timedelta(weeks=int(m.group(1)))).isoformat()
    m = re.search(r"(\d+)\s+month", t)
    if m:
        return (today - timedelta(days=int(m.group(1)) * 30)).isoformat()
    return None


def workday_slug_ok(slug: str) -> bool:
    """ "company|wd#|site_id" with a real company. About half the list has "wd1", "wd102", ... as the company (career
    sites on wdN.myworkdaysite.com imported without their company): Workday answers those with 422, every time."""
    parts = slug.split("|")
    return len(parts) == 3 and all(parts) and re.fullmatch(r"wd\d+", parts[0]) is None


def fetch_company_jobs_workday(slug: str) -> Result:
    """slug "company|wd#|site_id", e.g. "kohls|wd1|kohlscareers":
    https://{company}.wd{num}.myworkdayjobs.com/wday/cxs/{company}/{site_id}/jobs"""
    try:
        parts = slug.split("|")
        if len(parts) != 3:
            return slug, [], None
        company, wd, site_id = parts
        base_url = f"https://{company}.wd{wd.replace('wd', '')}.myworkdayjobs.com"
        api_url = f"{base_url}/wday/cxs/{company}/{site_id}/jobs"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": random.choice(USER_AGENTS),
            "Origin": base_url,
            "Referer": f"{base_url}/{site_id}",
        }
        normalized: list[Job] = []
        offset, limit, retries, max_retries = 0, 20, 0, 2
        observed_total = None
        status: int | None = None
        while True:
            payload = {"appliedFacets": {}, "limit": limit, "offset": offset, "searchText": ""}
            response = net.pool().post(api_url, json=payload, headers=headers, timeout=30)
            status = response.status_code
            if status != 200:
                # 4xx is final: 403/429 were already tried through other proxies by net.Pool, and 404/422 mean the
                # company or site isn't there. Trying again only rests more proxies for every Workday site.
                if status < 500 and status != 408:
                    break
                if retries < max_retries:
                    retries += 1
                    _jitter(2.0, 4.0)
                    continue
                break
            data = response.json()
            jobs = data.get("jobPostings", [])
            total = data.get("total", 0)
            # Workday sometimes lies about the total mid-pagination when blocking
            if observed_total is None:
                observed_total = total
            elif total != observed_total:
                break
            if not jobs:
                break
            normalized.extend(
                _job(
                    company,
                    slug,
                    job.get("title"),
                    (job.get("locationsText") or "Not specified")[:50],
                    f"{base_url}/{site_id}{job.get('externalPath', '')}",
                    "Workday",
                    updated_at=_parse_workday_posted_on(job.get("postedOn")),
                )
                for job in jobs
            )
            offset += limit
            if offset >= total:
                break
            _jitter(0.3, 1.0)  # between pages (critical)
        return slug, normalized, status
    except Exception:
        return slug, [], None


SITEMAP_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def fetch_company_jobs_icims(slug: str) -> Result:
    """https://careers-{slug}.icims.com/sitemap.xml. The title comes from the job's link; no location there."""
    headers = {"Accept": "application/xml", "User-Agent": random.choice(USER_AGENTS)}
    try:
        resp = net.pool().get(f"https://careers-{slug}.icims.com/sitemap.xml", headers=headers, timeout=10)
        if resp.status_code != 200:
            return slug, [], resp.status_code
        root = ET.fromstring(resp.content)
        normalized = []
        for url_el in root.findall(".//s:url", SITEMAP_NS):
            loc_el = url_el.find("s:loc", SITEMAP_NS)
            if loc_el is None:
                continue
            job_url = loc_el.text.strip() if loc_el.text else ""
            if not job_url or "/jobs/" not in job_url or job_url.endswith("/jobs/intro"):
                continue
            parts = job_url.split("/jobs/")[-1].split("/")
            if len(parts) < 2:
                continue
            title = unquote(parts[1]).replace("-", " ").strip().title()
            lastmod_el = url_el.find("s:lastmod", SITEMAP_NS)
            updated_at = lastmod_el.text.strip() if lastmod_el is not None and lastmod_el.text else None
            normalized.append(
                _job(slug, slug, title, "Not specified", job_url, "iCIMS", updated_at=updated_at, job_id=parts[0])
            )
        return slug, normalized, resp.status_code
    except Exception:
        return slug, [], None


def load_paylocity(rows: list[dict[str, Any]]) -> set[str]:
    """The Paylocity list is [{guid, name, jobs}, ...], not a list of slugs. Returns the GUIDs and fills
    PAYLOCITY_NAMES (guid -> name)."""
    guids = set()
    for r in rows:
        g = r.get("guid")
        if not g:
            continue
        guids.add(g)
        PAYLOCITY_NAMES[g] = html.unescape(r.get("name") or g)
    return guids


def _paylocity_location(j: dict[str, Any]) -> str:
    """JobLocation carries the real city/state. LocationName is an internal label ('Main', 'AVI'): a last resort."""
    loc = j.get("JobLocation") or {}
    city, state = loc.get("City"), loc.get("State")
    if city and state:
        return html.unescape(f"{city}, {state}")
    if city:
        return html.unescape(city)
    return html.unescape(j.get("LocationName") or "Not specified")


def fetch_company_jobs_paylocity(slug: str) -> Result:
    """slug is the Paylocity tenant GUID. Jobs come from window.pageData in the page's HTML, not a JSON API."""
    url = f"https://recruiting.paylocity.com/recruiting/jobs/All/{slug}/"
    _jitter(0.5, 2.0)  # so concurrent workers don't fire in lockstep
    max_retries = 3
    for attempt in range(max_retries + 1):
        headers = {"User-Agent": random.choice(USER_AGENTS)}
        try:
            response = net.pool().get(url, timeout=30, headers=headers)
        except httpx.HTTPError:
            # reset/abort = throttling: back off and try again
            if attempt < max_retries:
                _jitter(2**attempt + 1.0, 2**attempt + 2.0)
                continue
            return slug, [], None
        if response.status_code in RETRY_STATUSES:
            if attempt < max_retries:
                _jitter(2**attempt + 1.0, 2**attempt + 2.0)
                continue
            return slug, [], response.status_code
        if response.status_code != 200:
            return slug, [], response.status_code
        m = PAGEDATA_RE.search(response.text)
        if not m:
            # page loaded but the data is missing: a soft block or a new layout. 200 so it's tried again next run,
            # never cached as dead.
            return slug, [], 200
        try:
            data = json.loads(m.group(1))
        except ValueError:
            return slug, [], 200
        company = PAYLOCITY_NAMES.get(slug, slug)
        normalized = []
        for job in data.get("Jobs") or []:
            job_id = job.get("JobId")
            dept = job.get("HiringDepartment")  # almost always null on Paylocity
            detail = f"https://recruiting.paylocity.com/recruiting/Jobs/Details/{job_id}" if job_id else url
            normalized.append(
                _job(
                    company,
                    slug,
                    html.unescape(job.get("JobTitle") or ""),
                    _paylocity_location(job),
                    detail,
                    "Paylocity",
                    updated_at=job.get("PublishedDate"),
                    remote=job.get("IsRemote"),
                    job_id=job_id,
                    departments=[html.unescape(dept)] if dept else [],
                )
            )
        return slug, normalized, response.status_code
    return slug, [], None


FETCHERS: dict[str, Callable[[str], Result]] = {
    "greenhouse": fetch_company_jobs_greenhouse,
    "lever": fetch_company_jobs_lever,
    "ashby": fetch_company_jobs_ashby,
    "bamboohr": fetch_company_jobs_bamboohr,
    "workday": fetch_company_jobs_workday,
    "icims": fetch_company_jobs_icims,
    "paylocity": fetch_company_jobs_paylocity,
}

# Parallel requests per site, tuned to each one's rate limits.
MAX_WORKERS = {
    "bamboohr": 10,
    "greenhouse": 30,
    "ashby": 5,
    "lever": 30,
    "workday": 50,
    "icims": 30,
    "paylocity": 5,
}
