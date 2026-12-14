"""Crawl the job sites company by company, in parallel. From job-scraper's scrape.py, without Indeed / Glassdoor.

Each company's jobs go to ``on_jobs`` as soon as they arrive (from worker threads). Companies whose board is gone
(HTTP 404 / 410) are reported through ``Progress.dead`` and skipped on later runs (``dead`` given to ``crawl``).
"""

import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

from app.modules.job_scrape.engine.fetchers import FETCHERS, MAX_WORKERS, load_paylocity, workday_slug_ok
from app.modules.job_scrape.engine.filters import DATA_DIR, Job

PLATFORMS = tuple(FETCHERS)
COMPANY_FILES = {
    "greenhouse": "greenhouse_companies.json",
    "ashby": "ashby_companies.json",
    "bamboohr": "bamboohr_companies.json",
    "lever": "lever_companies.json",
    "workday": "workday_companies.json",
    "icims": "icims_companies.json",
    "paylocity": "paylocity_companies_clean.json",
}


class Stopped(Exception):
    """The run was stopped (by a person, or because writing the jobs failed)."""


def load_companies(platform: str) -> list[str]:
    path = DATA_DIR / COMPANY_FILES[platform]
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    companies = load_paylocity(data) if platform == "paylocity" else {str(s) for s in data}
    if platform == "workday":
        companies = {s for s in companies if workday_slug_ok(s)}
    return sorted(companies)


def company_counts() -> dict[str, int]:
    return {p: len(load_companies(p)) for p in PLATFORMS}


@dataclass
class PlatformProgress:
    companies: int = 0  # to check this run (known dead ones, and those checked before a restart, left out)
    skipped_dead: int = 0
    resumed: int = 0  # checked before the restart that interrupted the scrape: not again
    checked: int = 0
    active: int = 0  # companies with at least one job
    jobs: int = 0
    errors: int = 0  # no answer (network), or an unexpected status
    newly_dead: int = 0
    done: bool = False


@dataclass
class Progress:
    platforms: dict[str, PlatformProgress] = field(default_factory=dict)
    dead: dict[str, set[str]] = field(default_factory=dict)  # platform -> slugs found gone this run
    checked: dict[str, set[str]] = field(default_factory=dict)  # platform -> slugs checked this run
    lock: threading.Lock = field(default_factory=threading.Lock)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self.lock:
            return {p: dict(vars(v)) for p, v in self.platforms.items()}


def crawl_platform(
    platform: str,
    companies: list[str],
    on_jobs: Callable[[list[Job]], None],
    progress: Progress,
    stop: threading.Event,
) -> int:
    fetcher = FETCHERS[platform]
    state = progress.platforms[platform]
    total = 0
    executor = ThreadPoolExecutor(max_workers=MAX_WORKERS.get(platform, 30), thread_name_prefix=f"scrape-{platform}")
    try:
        futures = [executor.submit(fetcher, slug) for slug in companies]
        for future in as_completed(futures):
            if stop.is_set():
                raise Stopped()
            slug, jobs, status_code = future.result()
            if jobs:
                on_jobs(jobs)
                total += len(jobs)
            with progress.lock:
                state.checked += 1
                progress.checked.setdefault(platform, set()).add(slug)
                if jobs:
                    state.active += 1
                    state.jobs += len(jobs)
                elif status_code in (404, 410):  # only permanent failures are remembered
                    progress.dead.setdefault(platform, set()).add(slug)
                    state.newly_dead += 1
                elif status_code is None or status_code >= 400:
                    state.errors += 1
    finally:
        # Stopped, or on_jobs failed: don't keep fetching the remaining companies.
        executor.shutdown(wait=False, cancel_futures=True)
    with progress.lock:
        state.done = True
    return total


def crawl(
    platforms: list[str],
    on_jobs: Callable[[list[Job]], None],
    *,
    progress: Progress,
    stop: threading.Event,
    dead: dict[str, set[str]] | None = None,
    max_companies: int | None = None,
    skip: dict[str, set[str]] | None = None,
) -> int:
    """Crawl the platforms at the same time. Returns the number of jobs fetched; raises Stopped when stopped.
    `skip`: companies already checked (before a restart), by platform."""
    work = []
    for platform in platforms:
        all_companies = load_companies(platform)
        if max_companies:
            all_companies = all_companies[:max_companies]
        gone = (dead or {}).get(platform, set())
        alive = [s for s in all_companies if s not in gone]
        before = (skip or {}).get(platform, set())
        live = [s for s in alive if s not in before]
        progress.platforms[platform] = PlatformProgress(
            companies=len(live), skipped_dead=len(all_companies) - len(alive), resumed=len(alive) - len(live)
        )
        if live:
            work.append((platform, live))
        else:
            progress.platforms[platform].done = True
    total = 0
    with ThreadPoolExecutor(max_workers=max(len(work), 1), thread_name_prefix="scrape") as executor:
        futures = [executor.submit(crawl_platform, p, c, on_jobs, progress, stop) for p, c in work]
        try:
            for future in as_completed(futures):
                total += future.result()
        except BaseException:
            stop.set()  # one platform failed: the others stop too
            raise
    if stop.is_set():
        raise Stopped()
    return total
