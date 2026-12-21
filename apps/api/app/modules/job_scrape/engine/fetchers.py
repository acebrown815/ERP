"""One fetcher per job site (ATS). From job-scraper's fetchers.py; requests go through net (the proxies).

Every fetcher takes a company slug and returns ``(slug, jobs, status_code)``. ``status_code`` is ``None`` on network
errors; 404/410 mark the slug as dead. Jobs are normalized to a common dict shape (see ``_job``).
"""

import html
import json
import random
import re
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import IO, Any, Protocol
from urllib.parse import unquote

import httpx

from app.modules.job_scrape.engine import net
from app.modules.job_scrape.engine.geolocation import COUNTRY_ALIASES, parse_job_location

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
    if "yesterday" in t:
        return (today - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s+day", t)  # "Posted 30+ Days Ago": Workday says no more than that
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


def _workday_closed(response: Any) -> bool:
    """Workday's own refusal: {"errorCode": "S22", "message": "permission denied"}, for a career site that isn't
    public any more. A JSON answer from Workday, not Cloudflare refusing the proxy (net.refused)."""
    return response.status_code == 403 and "json" in response.headers.get("content-type", "")


_NOT_ONLY_REMOTE = ("hybrid", "onsite", "on-site", "on site", "office", "in-person")
WORKDAY_REMOTE_PAGES = 25  # at most this many pages (20 jobs each) of a company's remote jobs


def _remote_word(text: Any) -> bool:
    """ "Remote", "Fully Remote", "Remote - Texas", "Remote, US": remote and nothing else ("Hybrid: Remote and Office"
    isn't)."""
    t = text.lower() if isinstance(text, str) else ""
    return "remote" in t and not any(w in t for w in _NOT_ONLY_REMOTE)


def _remote_facets(facets: Any) -> dict[str, list[str]]:
    """{facet parameter: ids of its remote values}, from a Workday job search's facets: "remoteType" (Remote, Fully
    Remote) or a place ("locations": "Remote - US", "Remote, Texas"). Workday groups some facets in another level."""
    found: dict[str, list[str]] = {}

    def walk(param: Any, values: Any) -> None:
        for v in values if isinstance(values, list) else []:
            if not isinstance(v, dict):
                continue
            if "facetParameter" in v:
                walk(v["facetParameter"], v.get("values"))
            elif isinstance(param, str) and isinstance(v.get("id"), str) and _remote_word(v.get("descriptor")):
                found.setdefault(param, []).append(v["id"])

    for f in facets if isinstance(facets, list) else []:
        if isinstance(f, dict):
            walk(f.get("facetParameter"), f.get("values"))
    return found


def _workday_pages(
    api_url: str, headers: dict[str, str], applied: dict[str, list[str]], max_pages: int | None = None
) -> tuple[list[dict[str, Any]], Any, int | None, Any]:
    """(postings, first page's facets, last status, last response) of a Workday job search, page by page."""
    postings: list[dict[str, Any]] = []
    facets: Any = None
    offset, limit, retries, max_retries, pages = 0, 20, 0, 2, 0
    observed_total = None
    status: int | None = None
    response: Any = None
    while max_pages is None or pages < max_pages:
        payload = {"appliedFacets": applied, "limit": limit, "offset": offset, "searchText": ""}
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
        if facets is None:
            facets = data.get("facets")
        # Workday sometimes lies about the total mid-pagination when blocking
        if observed_total is None:
            observed_total = total
        elif total != observed_total:
            break
        if not jobs:
            break
        postings.extend(jobs)
        pages += 1
        offset += limit
        if offset >= total:
            break
        _jitter(0.3, 1.0)  # between pages (critical)
    return postings, facets, status, response


def _workday_detail(job: Job, api_base: str, external_path: str) -> Job:
    """The job with its places, country, remote type and posted date from its own page, for a job whose list entry
    names no country: "3 Locations", a campus ("Coppin State University"), a city alone ("Sevilla"). That's about half
    of Workday's jobs, and without a country a job is in no tab. Unchanged if the page can't be read."""
    try:
        response = net.pool().get(f"{api_base}{external_path}", headers={"Accept": "application/json"}, timeout=30)
        if response.status_code != 200:
            return job
        info = response.json().get("jobPostingInfo") or {}
    except Exception:
        return job
    places = [p for p in [info.get("location"), *(info.get("additionalLocations") or [])] if isinstance(p, str) and p]
    code = ((info.get("jobRequisitionLocation") or {}).get("country") or {}).get("alpha2Code")
    parsed = parse_job_location("; ".join(places)) if places else {"country": None, "countries": [], "remote": False}
    countries = parsed["countries"] or ([code] if isinstance(code, str) and len(code) == 2 else [])
    return {
        **job,
        "location": ("; ".join(places) or job["location"])[:50],
        "remote": job["remote"] or parsed["remote"] or _remote_word(info.get("remoteType")),
        "country": parsed["country"] or (countries[0] if countries else None),
        "countries": countries,
        "updated_at": info.get("startDate") or job["updated_at"],
    }


def fetch_company_jobs_workday(slug: str, wanted: Callable[[str], bool] | None = None) -> Result:
    """slug "company|wd#|site_id", e.g. "kohls|wd1|kohlscareers":
    https://{company}.wd{num}.myworkdayjobs.com/wday/cxs/{company}/{site_id}/jobs

    Workday's list seldom says a job is remote ("2 Locations", "US, TX, Austin"). Where the company's search has a
    remote facet value (Remote Type: Remote; Locations: "Remote - US"), the jobs under it are asked for too and marked
    remote. A job whose title some tab wants (``wanted``) and whose entry names no country is read from its own page
    (_workday_detail); without ``wanted``, none is."""
    try:
        parts = slug.split("|")
        if len(parts) != 3:
            return slug, [], None
        company, wd, site_id = parts
        base_url = f"https://{company}.wd{wd.replace('wd', '')}.myworkdayjobs.com"
        api_base = f"{base_url}/wday/cxs/{company}/{site_id}"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": random.choice(USER_AGENTS),
            "Origin": base_url,
            "Referer": f"{base_url}/{site_id}",
        }
        postings, facets, status, response = _workday_pages(f"{api_base}/jobs", headers, {})
        if (status == 422 or (status == 403 and _workday_closed(response))) and not postings:
            # No such company or career site (422), or one that isn't public any more (403 "permission denied"):
            # Workday says so every time. Reported as gone (404), so it's skipped for 12 hours like a gone board, not
            # asked again by every run.
            return slug, [], 404
        remote_paths: set[str] = set()
        if postings:
            for param, ids in _remote_facets(facets).items():
                found, _, _, _ = _workday_pages(f"{api_base}/jobs", headers, {param: ids}, WORKDAY_REMOTE_PAGES)
                remote_paths.update(p.get("externalPath") or "" for p in found)
        normalized: list[Job] = []
        for posting in postings:
            path = posting.get("externalPath") or ""
            job = _job(
                company,
                slug,
                posting.get("title"),
                (posting.get("locationsText") or "Not specified")[:50],
                f"{base_url}/{site_id}{path}",
                "Workday",
                updated_at=_parse_workday_posted_on(posting.get("postedOn")),
                remote=path in remote_paths or _remote_word(posting.get("remoteType")),
            )
            if wanted and path and not job["countries"] and wanted(job["title"] or ""):
                job = _workday_detail(job, api_base, path)
            normalized.append(job)
        return slug, normalized, status
    except Exception:
        return slug, [], None


SITEMAP_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def fetch_company_jobs_icims(slug: str) -> Result:
    """https://careers-{slug}.icims.com/sitemap.xml. The title comes from the job's link; no location there."""
    headers = {"Accept": "application/xml", "User-Agent": random.choice(USER_AGENTS)}
    try:  # the pool's 30s timeout: iCIMS can take 15s+ to answer, even with an error
        resp = net.pool().get(f"https://careers-{slug}.icims.com/sitemap.xml", headers=headers)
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


# ---- Workable: one feed, no company list -------------------------------------------------------------------------
# From job-board-aggregator's scraper.py. Workable publishes one XML feed with every customer's postings, rebuilt
# hourly for job boards (https://help.workable.com/hc/en-us/articles/4420464031767):
#   <source><job><title/><date/><referencenumber/><url/><company/><city/><state/><country/><remote/>
#     <description/>...</job>...</source>
# It is about 870 MB of XML (sent gzipped). Workable answers a second download within the hour with 429 and blocks
# the address for a day, failed downloads included: so it is fetched at most once per run and once per FEED_EVERY
# (the runner checks the earlier runs), with If-Modified-Since, straight from this server (one request: no proxy
# traffic). It goes to a temporary file first: reading straight from the socket ties the download to the parser,
# and Workable drops a reader that falls behind.
# The file is then read one <job> at a time, keeping only titles some tab wants (``wanted``).
# A posting in several places has one <job> per place, all with the same <url>: they're folded into one job that
# keeps every country. Workable asks that the <url> is not changed: it uses it to attribute candidates.

WORKABLE_FEED_URL = "https://www.workable.com/boards/workable.xml"
WORKABLE_TIMEOUT = httpx.Timeout(300, connect=30)  # read: between chunks

# ISO code -> English name ("DE" -> "Germany"), so a Workable location reads like the other sites' ones.
_COUNTRY_NAMES: dict[str, str] = {}
for _alias, _code in COUNTRY_ALIASES.items():
    if _code not in _COUNTRY_NAMES and len(_alias) > 3 and "." not in _alias:
        _COUNTRY_NAMES[_code] = _alias.title()


@dataclass(frozen=True)
class _WorkableRow:
    title: str
    company: str
    date: str | None
    id: str | None
    city: str
    state: str
    country: str
    remote: bool


def _workable_date(text: str | None) -> str | None:
    """'Wed, 28 Jul 2021 10:24:17 UTC' -> ISO 8601."""
    if not text:
        return None
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=UTC)).astimezone(UTC).isoformat().replace("+00:00", "Z")


def _workable_location(row: _WorkableRow) -> str:
    """'City, State, Country', or 'Remote, Country' for a remote posting with no city."""
    parts: list[str] = []
    for p in (row.city, row.state, _COUNTRY_NAMES.get(row.country, row.country)):
        if p and p not in parts:
            parts.append(p)
    text = ", ".join(parts)
    if row.remote and not row.city:
        text = f"Remote, {text}" if text else "Remote"
    return text or "Not specified"


class FeedStopped(Exception):
    """The run was stopped while a feed was being downloaded or read."""


def parse_workable_feed(
    stream: IO[bytes], wanted: Callable[[str], bool] | None = None, stop: threading.Event | None = None
) -> list[Job]:
    """The feed's jobs, one per posting URL. Raises ET.ParseError when the document is cut short or not the feed, so
    a partial feed is never used, and FeedStopped when ``stop`` is set."""
    rows_by_url: dict[str, list[_WorkableRow]] = {}
    root = None
    for n, (event, elem) in enumerate(ET.iterparse(stream, events=("start", "end"))):
        if stop is not None and n % 10000 == 0 and stop.is_set():
            raise FeedStopped()
        if event == "start":
            if root is None:
                if elem.tag != "source":
                    raise ET.ParseError(f"unexpected root element <{elem.tag}>")
                root = elem
            continue
        if elem.tag != "job" or root is None:
            continue
        f = {child.tag: (child.text or "").strip() for child in elem}
        elem.clear()  # the document is too large to keep: free each <job> once read
        root.remove(elem)
        url, title, company = f.get("url", ""), f.get("title", ""), f.get("company", "")
        if not url.startswith("https://") or not title or not company or (wanted and not wanted(title)):
            continue
        country = f.get("country", "").upper()
        rows_by_url.setdefault(url, []).append(
            _WorkableRow(
                title=title,
                company=company,
                date=_workable_date(f.get("date")),
                id=f.get("referencenumber") or None,
                city=f.get("city", ""),
                state=f.get("state", ""),
                country="GB" if country == "UK" else country,
                remote=f.get("remote", "").lower() == "true",
            )
        )

    jobs = []
    for url, rows in rows_by_url.items():
        rows.sort(key=lambda r: r.date or "9999")  # a posting's date is when it was first published
        first = rows[0]
        location = _workable_location(first)
        if len(rows) > 1:
            more = f" (+{len(rows) - 1} more)"  # cut the first place, not the count, to 50 characters
            location = location[: 50 - len(more)] + more
        job = _job(
            first.company,
            first.company,
            first.title,
            location[:50],
            url,
            "Workable",
            updated_at=first.date,
            remote=any(r.remote for r in rows),
            job_id=first.id,
        )
        # The feed's own ISO codes, for every place: surer than reading them back from the location text.
        codes = list(dict.fromkeys(r.country for r in rows if r.country))
        if codes:
            job["country"], job["countries"] = codes[0], codes
        jobs.append(job)
    return jobs


@dataclass
class FeedNote:
    """What a feed download said: for the run's log, and for the next run's guard (Workable blocks a site that
    downloads more than once an hour for a day, failed downloads included)."""

    text: str = ""
    ok: bool = True
    last_modified: str | None = None  # of the feed we have: sent as If-Modified-Since next time
    retry_after: int | None = None  # seconds the site asked us to stay away


def _retry_after(value: str | None) -> int:
    """Retry-After in seconds (a number or an HTTP date). Missing or unreadable: a day, as Workable's block lasts."""
    if value and value.strip().isdigit():
        return int(value.strip())
    try:
        return max(int((parsedate_to_datetime(value or "") - datetime.now(UTC)).total_seconds()), 0)
    except (TypeError, ValueError):
        return 24 * 3600


def fetch_workable_feed(
    slug: str,
    wanted: Callable[[str], bool] | None = None,
    since: str | None = None,
    note: FeedNote | None = None,
    stop: threading.Event | None = None,
) -> Result:
    """The whole feed, as one "company". No jobs on any failure, never a partial feed. ``since``: the Last-Modified
    of the last download; an unchanged feed answers 304 and isn't sent again. A missing feed (404) isn't reported as
    gone, or the next runs would skip it."""
    note = note if note is not None else FeedNote()
    received, started = 0, time.monotonic()
    headers = {"User-Agent": random.choice(USER_AGENTS), "Accept-Encoding": "gzip"}
    if since:
        headers["If-Modified-Since"] = since
    try:
        with tempfile.TemporaryFile() as feed:
            # The feed is served directly: a redirect is not the feed.
            with httpx.stream("GET", WORKABLE_FEED_URL, headers=headers, timeout=WORKABLE_TIMEOUT) as response:
                status = response.status_code
                if status == 304:
                    note.text, note.last_modified = "the feed hasn't changed since the last download", since
                    return slug, [], 304
                if status != 200:
                    note.ok = False
                    note.text = f"the feed answered HTTP {status}"
                    if status == 429:
                        note.retry_after = _retry_after(response.headers.get("Retry-After"))
                        note.text += f": not downloaded again for {note.retry_after / 3600:.0f} hours"
                    return slug, [], None if status in (404, 410) else status
                for chunk in response.iter_bytes(1 << 20):  # un-gzipped as it comes
                    if stop is not None and stop.is_set():
                        raise FeedStopped()
                    feed.write(chunk)
                    received += len(chunk)
                last_modified = response.headers.get("Last-Modified")
            feed.seek(0)
            jobs = parse_workable_feed(feed, wanted, stop)
    except FeedStopped:
        note.text = f"stopped after {received / 1e6:,.0f} MB, with the run"
        return slug, [], None
    except Exception as e:  # cut short (an httpx error) or ended early (ParseError)
        note.ok = False
        note.text = f"failed after {received / 1e6:,.0f} MB and {time.monotonic() - started:,.0f}s: {e!r}"[:500]
        return slug, [], None
    note.last_modified = last_modified
    note.text = (
        f"read {received / 1e6:,.0f} MB of XML in {time.monotonic() - started:,.0f}s: "
        f"{len(jobs):,} postings with a title some tab wants"
    )
    return slug, jobs, 200


class FeedFetcher(Protocol):
    def __call__(
        self,
        slug: str,
        wanted: Callable[[str], bool] | None = ...,
        since: str | None = ...,
        note: FeedNote | None = ...,
        stop: threading.Event | None = ...,
    ) -> Result: ...


FEEDS: dict[str, FeedFetcher] = {"workable": fetch_workable_feed}  # read from one feed, not company by company
# Fetchers that take ``wanted`` (the titles some tab wants), to look further into only those jobs.
WANT_TITLES: dict[str, Callable[..., Result]] = {"workday": fetch_company_jobs_workday}
FEED_EVERY = timedelta(minutes=65)  # Workable: "at most once per hour", with a margin


FETCHERS: dict[str, Callable[[str], Result]] = {
    "greenhouse": fetch_company_jobs_greenhouse,
    "lever": fetch_company_jobs_lever,
    "ashby": fetch_company_jobs_ashby,
    "bamboohr": fetch_company_jobs_bamboohr,
    "workday": fetch_company_jobs_workday,
    "icims": fetch_company_jobs_icims,
    "paylocity": fetch_company_jobs_paylocity,
    "workable": fetch_workable_feed,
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
    "workable": 1,
}
