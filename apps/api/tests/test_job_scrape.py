"""Bidding -> Job scraper: the proxies it switches between, a run end to end (sites, database, sheet), and the page's
API. The job sites and the Google web app are replaced by fakes; nothing leaves the machine."""

import contextlib
import gzip
import io
import json
import threading
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.dev_search import api as dev_search
from app.modules.job_scrape import runner, service
from app.modules.job_scrape.engine import crawl, fetchers, filters, geolocation, net, sheet
from app.modules.job_scrape.engine.filters import clean_job_data
from app.modules.job_scrape.models import JobScrapeRun, ScrapedJob

API = "/api/v1/job-scrape"
SHEET_URL = "https://script.google.com/macros/s/fake/exec"


# ---- proxies -----------------------------------------------------------------------------------------------------


def _exit(label: str, answer: Any) -> net.Exit:
    e = net.Exit(label=label, url=f"http://{label}:8080")
    e.client = httpx.Client(transport=httpx.MockTransport(answer))
    return e


def _cloudflare() -> httpx.Response:
    return httpx.Response(403, text="<html>Just a moment...</html>", headers={"content-type": "text/html"})


def test_a_proxy_a_site_refuses_rests_for_that_site_and_the_request_goes_through_the_next() -> None:
    seen: list[str] = []

    def refuses_workday(request: httpx.Request) -> httpx.Response:
        seen.append(f"a {request.url.host}")
        return httpx.Response(429 if "myworkdayjobs" in request.url.host else 200, json={})

    def fine(request: httpx.Request) -> httpx.Response:
        seen.append(f"b {request.url.host}")
        return httpx.Response(200, json={})

    rested: list[tuple[str, str, str]] = []
    a, b = _exit("a", refuses_workday), _exit("b", fine)
    pool = net.Pool([a, b], on_rest=lambda *x: rested.append(x))
    while not a.requests:  # b works, so it's used first: a gets tried now and then
        assert pool.get("https://acme.wd1.myworkdayjobs.com/jobs").status_code == 200
    # It never worked for Workday: frozen there for days (counted for the run's log, not logged per proxy).
    assert rested == [] and pool.frozen == {"myworkdayjobs.com": 1}
    assert a.frozen_until["myworkdayjobs.com"] > datetime.now(UTC) + timedelta(days=2)
    # Frozen for Workday only: Workday goes to b every time, and a still carries Greenhouse.
    seen.clear()
    for _ in range(4):
        assert pool.get("https://other.wd5.myworkdayjobs.com/jobs").status_code == 200
    assert seen and all(s.startswith("b") for s in seen)
    b.rest_until["greenhouse.io"] = float("inf")  # b out of the way: Greenhouse can only go through a
    assert pool.get("https://boards-api.greenhouse.io/v1/boards/x/jobs").status_code == 200
    assert seen[-1] == "a boards-api.greenhouse.io"
    b.rest_until.pop("greenhouse.io")
    stats = {s["label"]: s for s in pool.stats()}
    assert stats["a"]["blocked"] == 1 and stats["a"]["resting_for"] == ["myworkdayjobs.com"]
    assert stats["b"]["blocked"] == 0 and stats["b"]["resting_for"] == []


def test_a_proxy_that_cant_be_reached_rests_and_when_all_refuse_the_last_answer_is_returned() -> None:
    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ProxyError("no route")

    a, b = _exit("a", unreachable), _exit("b", lambda r: httpx.Response(403, text="blocked"))
    pool = net.Pool([a, b])
    answer = pool.get("https://api.lever.co/v0/postings/acme")
    assert answer.status_code == 403  # the fetcher's own handling of 403 still applies
    assert (a.failed, b.blocked) == (1, 1)
    assert a.resting("lever.co", 1e18) is False and a.rest_until["lever.co"] > 0


def test_many_small_sites_are_spread_over_all_the_proxies() -> None:
    # Each site takes its turns from a random proxy: sites with one request each don't all go to the first one.
    exits = [_exit(str(i), lambda r: httpx.Response(200, json={})) for i in range(10)]
    pool = net.Pool(exits)
    for i in range(300):
        pool.get(f"https://careers.company{i}.com/jobs")
    counts = [e.requests for e in exits]
    assert sum(counts) == 300 and min(counts) > 0 and max(counts) < 100, counts


async def test_the_proxies_page_shows_what_the_job_scraper_sent_through_each(admin: httpx.AsyncClient) -> None:
    now = datetime.now(UTC)
    async with SessionLocal() as s:
        admin_id = admin.user_id  # type: ignore[attr-defined]
        used = await dev_search.create_proxy(s, actor_id=admin_id, label="Used", url="http://u:p@10.0.0.1:3128")
        idle = await dev_search.create_proxy(s, actor_id=admin_id, label="Idle", url="http://u:p@10.0.0.2:3128")

        def run(started: datetime, finished: datetime | None, requests: int) -> JobScrapeRun:
            exits = [
                {"id": str(used.id), "label": "Used", "requests": requests, "blocked": 1, "failed": 2},
                {"id": None, "label": "Direct", "requests": 50, "blocked": 0, "failed": 0},
            ]
            status = "done" if finished else "running"
            return JobScrapeRun(
                status=status, platforms=["lever"], started_at=started, finished_at=finished, proxies=exits
            )

        s.add_all(
            [
                run(now - timedelta(hours=3), now - timedelta(hours=2), 100),
                run(now - timedelta(minutes=5), None, 20),  # still running
                run(now - timedelta(days=3), now - timedelta(days=3), 999),  # too long ago
            ]
        )
        await s.commit()
    items = {p["label"]: p for p in (await admin.get("/api/v1/dev-search/proxies")).json()["items"]}
    assert items["Used"]["scraper"] == {"requests": 120, "blocked": 2, "failed": 4}
    assert items["Idle"]["scraper"] == {"requests": 0, "blocked": 0, "failed": 0}
    assert idle.id != used.id


# ---- a run, end to end -------------------------------------------------------------------------------------------

COMPANIES = {"greenhouse": ["acme", "gone", "slowco"], "lever": ["beta"]}


def _job(company: str, title: str, url: str, location: str = "Remote, US", ats: str = "Greenhouse") -> fetchers.Job:
    return fetchers._job(company, company, title, location, url, ats)


def fake_greenhouse(slug: str) -> fetchers.Result:
    if slug == "gone":
        return slug, [], 404
    if slug == "slowco":
        return slug, [], None  # no answer
    return (
        slug,
        [
            _job("acme", "Senior Software Engineer", "https://boards.greenhouse.io/acme/jobs/1"),
            _job("acme", "Machine Learning Engineer", "https://boards.greenhouse.io/acme/jobs/2"),
            _job("acme", "Office Manager", "https://boards.greenhouse.io/acme/jobs/3"),  # no role: dropped
        ],
        200,
    )


def fake_lever(slug: str) -> fetchers.Result:
    return (
        slug,
        [
            _job("beta", "Backend Engineer", "https://jobs.lever.co/beta/9", ats="Lever"),
            # the same job as acme's #1 under another link: kept once
            _job("acme", "Senior Software Engineer (Remote)", "https://jobs.lever.co/acme/1", ats="Lever"),
        ],
        200,
    )


class FakeSheet:
    """job-scraper's Code.gs, in memory: read_columns, set_header, insert_rows, delete_keys, trim."""

    def __init__(self) -> None:
        self.tabs: dict[str, dict[str, Any]] = {}
        self.calls: list[str] = []

    def tab(self, name: str) -> dict[str, Any]:
        return self.tabs.setdefault(name, {"header": [], "rows": []})

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["token"] == "sheet-token"
        t, action = self.tab(body["sheet"]), body["action"]
        self.calls.append(f"{body['sheet']}:{action}")
        if action == "read_columns":
            rows = t["rows"][body["offset"] : body["offset"] + body["limit"]]
            cols = {c: [r.get(c, "") for r in rows] for c in body["columns"]}
            return httpx.Response(
                200, json={"ok": True, "header": t["header"], "columns": cols, "total_rows": len(t["rows"])}
            )
        if action == "set_header":
            t["header"] = body["header"]
        elif action == "insert_rows":
            known = {r.get("key") for r in t["rows"]}
            fresh = [dict(zip(t["header"], v, strict=True)) for v in body["values"]]
            fresh = [r for r in fresh if r["key"].lstrip("'") not in known]
            for r in fresh:
                r["key"] = r["key"].lstrip("'")
            t["rows"] = fresh + t["rows"]
            return httpx.Response(200, json={"ok": True, "inserted": len(fresh)})
        elif action == "delete_keys":
            before = len(t["rows"])
            t["rows"] = [r for r in t["rows"] if r.get("key") not in set(body["keys"])]
            return httpx.Response(200, json={"ok": True, "deleted": before - len(t["rows"])})
        elif action == "trim":
            return httpx.Response(200, json={"ok": True, "deleted": 0})
        return httpx.Response(200, json={"ok": True})


@pytest.fixture
def sites(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSheet]:
    monkeypatch.setitem(crawl.FETCHERS, "greenhouse", fake_greenhouse)
    monkeypatch.setitem(crawl.FETCHERS, "lever", fake_lever)
    monkeypatch.setattr(crawl, "load_companies", lambda p: list(COMPANIES.get(p, [])))
    monkeypatch.setattr(runner, "REPORT_SECONDS", 0.05)
    fake = FakeSheet()
    sheet.transport = httpx.MockTransport(fake.handler)
    monkeypatch.setattr(sheet, "sleep", lambda s: None)
    yield fake
    sheet.transport = None


async def _connect_sheet(admin: httpx.AsyncClient) -> None:
    res = await admin.put(
        "/api/v1/bidding/settings", json={"version": 0, "jobs_webapp_url": SHEET_URL, "jobs_token": "sheet-token"}
    )
    assert res.status_code == 200, res.text


async def _settings(admin: httpx.AsyncClient, **changes: Any) -> None:
    version = (await admin.get(f"{API}/overview")).json()["settings"]["version"]
    res = await admin.put(f"{API}/settings", json={"version": version, **changes})
    assert res.status_code == 200, res.text


async def _saved() -> dict[str, list[str]]:
    async with SessionLocal() as s:
        rows = (await s.execute(select(ScrapedJob.tab, ScrapedJob.title).order_by(ScrapedJob.title))).all()
    out: dict[str, list[str]] = {}
    for tab, title in rows:
        out.setdefault(tab, []).append(title)
    return out


async def test_a_run_saves_new_jobs_to_the_database_and_the_sheet_and_bidding_reads_them(
    admin: httpx.AsyncClient, sites: FakeSheet
) -> None:
    await _connect_sheet(admin)
    await _settings(admin, platforms=["greenhouse", "lever"])
    # Already in the sheet from job-scraper's own runs: copied into the database with its first_seen.
    sites.tab("US - Software")["header"] = [*sheet.COLUMNS, "notes"]
    old = (date.today() - timedelta(days=3)).isoformat()
    sites.tab("US - Software")["rows"] = [
        {"key": "https://x.io/old", "title": "'Old Developer", "company": "'oldco", "first_seen": old, "notes": "mine"}
    ]
    assert (await admin.get(f"{API}/overview")).json()["current"] is None

    started = await admin.post(f"{API}/runs")
    assert started.status_code == 201, started.text
    assert (await admin.post(f"{API}/runs")).status_code == 409  # one at a time
    assert await runner.tick(SessionLocal) is True

    run = (await admin.get(f"{API}/runs/{started.json()['id']}")).json()
    assert run["status"] == "done", run
    saved = await _saved()
    # The same job on two sites is kept once: whichever site answered first.
    software = [t.removesuffix(" (Remote)") for t in saved["US - Software"]]
    assert software == ["Backend Engineer", "Old Developer", "Senior Software Engineer"]
    assert saved["US - ML/AI"] == ["Machine Learning Engineer"]
    assert run["tabs"]["US - Software"]["imported"] == 1 and run["tabs"]["US - Software"]["saved"] == 2
    # The sheet got the same new rows, at the top; its own column (notes) left alone.
    rows = sites.tab("US - Software")["rows"]
    assert sorted(r["title"].removesuffix(" (Remote)") for r in rows[:2]) == [
        "'Backend Engineer",
        "'Senior Software Engineer",
    ]
    assert rows[2]["title"] == "'Old Developer" and len(rows) == 3
    assert rows[-1]["notes"] == "mine"
    assert run["progress"]["greenhouse"]["newly_dead"] == 1 and run["progress"]["greenhouse"]["errors"] == 1
    texts = [e["text"] for e in run["log"]]
    assert any("No proxies saved" in t for t in texts) and texts[0].startswith("Finished: 3 new jobs saved")
    assert any('Copied 1 jobs already in the sheet\'s "US - Software" tab' in t for t in texts)

    async with SessionLocal() as s:
        by_tab = await service.jobs_by_tab(s)
    assert by_tab is not None and {r["title"] for r in by_tab["US - Software"]} >= {"Old Developer", "Backend Engineer"}
    assert next(r for r in by_tab["US - Software"] if r["title"] == "Old Developer")[
        "first_seen"
    ] == date.fromisoformat(old)

    # Again: nothing new, the gone company is skipped, the sheet isn't read in full a second time.
    sites.calls.clear()
    await admin.post(f"{API}/runs")
    await runner.tick(SessionLocal)
    again = (await admin.get(f"{API}/runs")).json()["items"][0]
    assert again["status"] == "done" and again["saved"] == 0
    assert again["progress"]["greenhouse"]["skipped_dead"] == 1
    overview = (await admin.get(f"{API}/overview")).json()
    assert overview["jobs"] == 4 and overview["latest"]["id"] == again["id"]
    assert next(p for p in overview["platforms"] if p["key"] == "greenhouse")["dead"] == 1


async def test_without_the_sheet_jobs_go_to_the_database_only_and_a_failing_sheet_doesnt_stop_the_run(
    admin: httpx.AsyncClient, sites: FakeSheet
) -> None:
    await _settings(admin, platforms=["lever"])
    await admin.post(f"{API}/runs")
    await runner.tick(SessionLocal)
    run = (await admin.get(f"{API}/runs")).json()["items"][0]
    assert run["status"] == "done" and (await _saved())["US - Software"] == [
        "Backend Engineer",
        "Senior Software Engineer (Remote)",
    ]
    detail = (await admin.get(f"{API}/runs/{run['id']}")).json()
    assert any("job-list sheet isn't set" in e["text"] for e in detail["log"])

    await _connect_sheet(admin)
    sheet.transport = httpx.MockTransport(lambda r: httpx.Response(500))
    await admin.post(f"{API}/runs")
    await runner.tick(SessionLocal)
    failed_sheet = (await admin.get(f"{API}/runs")).json()["items"][0]
    assert failed_sheet["status"] == "done" and failed_sheet["problems"] >= 1
    log = (await admin.get(f"{API}/runs/{failed_sheet['id']}")).json()["log"]
    assert any("couldn't be opened" in e["text"] and "HTTP 500" in e["detail"]["error"] for e in log)


async def test_the_saved_proxies_are_used_and_the_schedule_runs_every_n_hours(
    admin: httpx.AsyncClient, sites: FakeSheet, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with SessionLocal() as s:
        admin_id = admin.user_id  # type: ignore[attr-defined]
        await dev_search.create_proxy(s, actor_id=admin_id, label="Office", url="http://u:p@10.0.0.1:3128")
        await s.commit()
    await _settings(admin, platforms=["lever"], scheduled=True, every_hours=6)
    used: list[list[str | None]] = []
    real_pool = net.Pool

    def spy(exits: list[net.Exit], on_rest: Any = None) -> net.Pool:
        used.append([e.url for e in exits])
        return real_pool(exits, on_rest)

    monkeypatch.setattr(net, "Pool", spy)
    assert await runner.tick(SessionLocal) is True  # due: no scrape has ever run
    assert used == [["http://u:p@10.0.0.1:3128"]]  # the proxy only; not the server's own address
    assert await runner.tick(SessionLocal) is False  # not again until 6 hours after it started
    run = (await admin.get(f"{API}/runs")).json()["items"][0]
    next_at = datetime.fromisoformat((await admin.get(f"{API}/overview")).json()["next_scheduled_at"])
    assert next_at == datetime.fromisoformat(run["started_at"]) + timedelta(hours=6)
    later = next_at + timedelta(minutes=1)
    assert await runner.tick(SessionLocal, now=lambda: later - timedelta(minutes=2)) is False
    assert await runner.tick(SessionLocal, now=lambda: later) is True  # 6 hours on: the next one
    assert len((await admin.get(f"{API}/runs")).json()["items"]) == 2
    assert run["trigger"] == "schedule" and run["started_by_name"] is None
    detail = (await admin.get(f"{API}/runs/{run['id']}")).json()
    assert "u:p" not in json.dumps(detail)  # the proxy's password is never shown
    assert detail["proxies"][0]["label"] == "Office"


async def test_a_run_left_running_by_a_restart_is_started_again(admin: httpx.AsyncClient, sites: FakeSheet) -> None:
    await _settings(admin, platforms=["lever"])
    run_id = (await admin.post(f"{API}/runs")).json()["id"]
    async with SessionLocal() as s:
        run = await s.get(JobScrapeRun, run_id)
        assert run is not None
        run.status, run.started_at = "running", datetime.now(UTC)
        await s.commit()
    await runner.recover(SessionLocal)
    runs = (await admin.get(f"{API}/runs")).json()["items"]
    assert [r["status"] for r in runs] == ["queued", "failed"]
    assert "restarted" in runs[1]["error"]
    assert await runner.tick(SessionLocal) is True
    assert (await admin.get(f"{API}/runs")).json()["items"][0]["status"] == "done"


async def test_a_scrape_a_deploy_interrupts_goes_on_where_it_was(
    admin: httpx.AsyncClient, sites: FakeSheet, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading
    import time

    shutdown = threading.Event()
    fetched: list[str] = []

    returned: set[str] = set()

    def greenhouse(slug: str) -> fetchers.Result:
        fetched.append(slug)
        if slug == "slowco" and not shutdown.is_set():
            # The others are done meanwhile: waited for, not guessed (a busy machine, e.g. running the whole suite,
            # can take longer than any fixed pause), then a moment for the scrape to count them.
            deadline = time.monotonic() + 10
            while not {"acme", "gone"} <= returned and time.monotonic() < deadline:
                time.sleep(0.02)
            time.sleep(1)
            shutdown.set()  # the server shuts down (a deploy)
            time.sleep(0.3)  # long enough for the scrape to notice
        result = fake_greenhouse(slug)
        returned.add(slug)
        return result

    monkeypatch.setitem(crawl.FETCHERS, "greenhouse", greenhouse)
    await _settings(admin, platforms=["greenhouse"], write_sheet=False)
    await admin.post(f"{API}/runs")
    assert await runner.tick(SessionLocal, shutdown=shutdown) is True
    runs = (await admin.get(f"{API}/runs")).json()["items"]
    assert [r["status"] for r in runs] == ["queued", "failed"]
    async with SessionLocal() as s:
        again = await s.get(JobScrapeRun, runs[0]["id"])
        assert again is not None and again.resume == {"greenhouse": ["acme", "gone"]}

    fetched.clear()
    assert await runner.tick(SessionLocal, shutdown=threading.Event()) is True
    assert fetched == ["slowco"]  # only the one it hadn't got through
    done = (await admin.get(f"{API}/runs/{runs[0]['id']}")).json()
    assert done["status"] == "done"
    assert (done["progress"]["greenhouse"]["resumed"], done["progress"]["greenhouse"]["skipped_dead"]) == (1, 1)
    assert any("the 2 companies it had checked are skipped" in e["text"] for e in done["log"])


async def test_stop_and_settings_need_bidding_manage_and_are_checked(admin: httpx.AsyncClient, client_as: Any) -> None:
    run = (await admin.post(f"{API}/runs")).json()
    stopped = (await admin.post(f"{API}/runs/{run['id']}/stop")).json()
    assert stopped["status"] == "stopped"
    version = (await admin.get(f"{API}/overview")).json()["settings"]["version"]
    bad = await admin.put(f"{API}/settings", json={"version": version, "platforms": ["indeed"]})
    assert bad.status_code == 422  # Indeed / Glassdoor aren't there any more
    ok = await admin.put(f"{API}/settings", json={"version": version, "max_companies": 50})
    assert ok.json()["max_companies"] == 50
    cleared = await admin.put(f"{API}/settings", json={"version": ok.json()["version"], "max_companies": None})
    assert cleared.json()["max_companies"] is None

    viewer = await client_as("employee")
    seen = await viewer.get(f"{API}/overview")
    if seen.status_code == 200:  # employees see the job list (bidding.read) but can't run the scraper
        assert seen.json()["can_manage"] is False
        assert (await viewer.post(f"{API}/runs")).status_code == 403
    else:
        assert seen.status_code == 403


async def test_bidding_reads_the_job_list_from_the_database_once_the_scraper_saved_jobs() -> None:
    from app.modules.bidding.cache import SnapshotCache
    from app.modules.bidding.sheets import JobTab

    from_sheet = [JobTab("US - Software", ["key"], [{"key": "https://sheet/1", "title": "From the sheet"}])]
    saved: list[JobTab] | None = None

    async def database() -> list[JobTab] | None:
        return saved

    cache = SnapshotCache(bids_reader=None, jobs_reader=lambda: from_sheet, ttl_seconds=0, jobs_sources=[database])
    snap = await cache.get(force=True)
    assert [j.title for j in snap.jobs] == ["From the sheet"] and snap.jobs_source.origin == "sheet"
    saved = [JobTab("US - Data", ["key"], [{"key": "https://db/1", "title": "From the database"}])]
    cache.invalidate()
    snap = await cache.get(force=True)
    assert [j.title for j in snap.jobs] == ["From the database"] and snap.jobs_source.origin == "database"


async def test_gone_companies_are_checked_again_after_twelve_hours(
    admin: httpx.AsyncClient, sites: FakeSheet, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.job_scrape.models import DeadCompany

    fetched: list[str] = []

    def greenhouse(slug: str) -> fetchers.Result:
        fetched.append(slug)
        return fake_greenhouse(slug)

    monkeypatch.setitem(crawl.FETCHERS, "greenhouse", greenhouse)
    now = datetime.now(UTC)
    async with SessionLocal() as s:
        # acme and gone were found gone yesterday; slowco an hour ago.
        for slug, at in (("acme", now - timedelta(hours=20)), ("gone", now - timedelta(hours=20)), ("slowco", now)):
            s.add(DeadCompany(platform="greenhouse", slug=slug, found_at=at))
        await s.commit()
    await _settings(admin, platforms=["greenhouse"], write_sheet=False)
    await admin.post(f"{API}/runs")
    assert await runner.tick(SessionLocal) is True
    run_id = (await admin.get(f"{API}/runs")).json()["items"][0]["id"]
    run = (await admin.get(f"{API}/runs/{run_id}")).json()
    assert run["status"] == "done"
    assert sorted(fetched) == ["acme", "gone"]  # slowco is still skipped
    assert run["progress"]["greenhouse"]["skipped_dead"] == 1
    assert any("1 companies whose job board was gone answer again" in e["text"] for e in run["log"])
    async with SessionLocal() as s:
        rows = {d.slug: d.found_at for d in (await s.execute(select(DeadCompany))).scalars()}
    assert set(rows) == {"gone", "slowco"}  # acme answers again: off the list
    assert rows["gone"] > now - timedelta(minutes=5)  # gone again: skipped for the next 12 hours


def test_a_run_logs_its_peak_open_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each run says how many files and connections it held at most, and how many were left once it closed them."""
    from app.modules.job_scrape import runner

    monkeypatch.setattr(runner, "_open_files_limit", lambda: 65536)
    monkeypatch.setattr(runner, "_memory", lambda: None)  # not readable here: no memory line
    counts = iter([40, 900, 600])
    monkeypatch.setattr(runner, "_open_files", lambda: next(counts))
    tracker, events = runner.OpenFiles(), runner.Events()
    for _ in range(3):
        tracker.sample()
    tracker.report(events, 35)
    [(level, text, detail)] = events.take()
    assert level == "info"
    assert text == "Open files and connections: at most 900 during the crawl, 35 once it ended (limit 65,536)"
    assert detail == {"peak": 900, "after": 35, "limit": 65536}

    # Close to the limit: a warning.
    monkeypatch.setattr(runner, "_open_files_limit", lambda: 1024)
    tracker.report(events, 35)
    assert events.take()[0][0] == "warn"


def test_workday_entries_without_a_company_are_left_out() -> None:
    """About half the Workday list has "wd1", "wd102", ... where the company belongs: Workday always answers 422."""
    assert fetchers.workday_slug_ok("cat|wd5|caterpillarcareers")
    assert not fetchers.workday_slug_ok("wd1|wd1|reacareers")
    assert not fetchers.workday_slug_ok("wd102|wd1|external")
    assert not fetchers.workday_slug_ok("cat|wd5")
    assert not fetchers.workday_slug_ok("|wd5|site")
    listed = crawl.load_companies("workday")
    assert listed and all(fetchers.workday_slug_ok(s) for s in listed)


@pytest.mark.parametrize(
    ("status", "json_body", "tries", "reported"),
    [(403, False, 4, 403), (429, True, 4, 429), (422, True, 1, 404), (403, True, 1, 404), (503, True, 3, 503)],
)
def test_workday_retries_only_server_errors(
    monkeypatch: pytest.MonkeyPatch, status: int, json_body: bool, tries: int, reported: int
) -> None:
    """403 (a Cloudflare page) / 429: the pool already tried 4 proxies; the fetcher trying again would rest more of
    them for every Workday site. 422: no such company or site. Workday's own JSON 403 ("permission denied"): a career
    site that isn't public any more, the same through every proxy. Both are reported as gone (404), skipped for 12
    hours. Only a server error is tried again, twice (by the fetcher, not the pool)."""
    monkeypatch.setattr(fetchers, "_jitter", lambda *_: None)
    calls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if json_body:
            return httpx.Response(status, json={"errorCode": "S22", "message": "permission denied"})
        return httpx.Response(status, text="<html>Just a moment...</html>", headers={"content-type": "text/html"})

    pool = net.Pool([_exit(f"p{i}", answer) for i in range(6)])
    net.use(pool)
    try:
        slug, jobs, got = fetchers.fetch_company_jobs_workday("cat|wd5|caterpillarcareers")
    finally:
        pool.close()
        net.use(net.Pool([]))
    assert (slug, jobs, got) == ("cat|wd5|caterpillarcareers", [], reported)
    assert len(calls) == tries


def test_a_run_logs_the_scrapers_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.job_scrape import runner

    monkeypatch.setattr(runner, "_open_files_limit", lambda: 65536)
    monkeypatch.setattr(runner, "_memory", lambda: (int(1.25 * 1024**3), int(6.8 * 1024**3)))
    monkeypatch.setattr(runner, "_open_files", lambda: 500)
    tracker, events = runner.OpenFiles(), runner.Events()
    tracker.sample()
    tracker.report(events, 30)
    lines = [text for _, text, _ in events.take()]
    assert lines[1] == "Scraper memory: 1.2 GB now, 6.8 GB at most since the scraper started"


def test_every_proxy_shares_one_tls_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each client loading its own trusted certificates cost gigabytes with thousands of proxies."""
    monkeypatch.setattr(net, "transport", None)
    pool = net.Pool([net.Exit(label=f"p{i}", url=f"http://p{i}:8080") for i in range(3)])
    try:
        routes = []
        for e in pool.exits:
            client = pool._client(e)
            routes.append(client._transport)  # direct
            routes.extend(m for m in client._mounts.values() if m is not None)  # through the proxy
        shared = [r._pool._ssl_context is net._ssl_context() for r in routes]  # type: ignore[attr-defined]
    finally:
        pool.close()
    assert len(shared) == 6 and all(shared)


def _regions(location: str) -> list[str]:
    """The regions whose Software tab keeps a remote Software Engineer job at this location."""
    job = fetchers._job("acme", "acme", "Software Engineer", location, "https://x/1", "Greenhouse", remote=True)
    tabs = [(n, f) for n, f in service.tab_filters() if n.endswith(" - Software")]
    return [n.split(" - ")[0] for n, f in tabs if filters.apply_filters([dict(job)], f)]


@pytest.mark.parametrize(
    ("location", "regions"),
    [
        ("Remote", ["US"]),  # no place named: a US company hiring in the US, not EU / APAC
        ("Anywhere in the world", ["US"]),
        ("Remote - US", ["US"]),
        ("Remote - EMEA", ["EU"]),
        ("Remote - Krakow", ["EU"]),  # a known city, not an unknown place
        ("Remote - Munich", ["EU"]),
        ("Tokyo", ["APAC"]),
        ("Remote - Bangalore", []),  # India has no tab
        ("New York, NY; London, UK", ["US", "EU"]),
        ("Austin, TX | Singapore", ["US", "APAC"]),
        ("Paris or Berlin", ["EU"]),
    ],
)
def test_a_job_goes_to_the_regions_its_location_names(location: str, regions: list[str]) -> None:
    assert _regions(location) == regions


@pytest.mark.parametrize(
    ("location", "country", "countries"),
    [
        ("New York, NY; London, UK", "US", ["US", "GB"]),
        ("Portland, OR", "US", ["US"]),  # "OR" is Oregon, not "or"
        ("Melbourne, FL", "US", ["US"]),  # the state wins over the famous city
        ("Melbourne", "AU", ["AU"]),
        ("Remote - US; Remote - UK", None, []),  # remote: the tabs read every place named
    ],
)
def test_location_countries(location: str, country: str | None, countries: list[str]) -> None:
    parsed = geolocation.parse_job_location(location)
    assert (parsed["country"], parsed["countries"]) == (country, countries)


WORKABLE_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<source>
  <job><title>Senior Software Engineer</title><date>Tue, 08 Dec 2026 10:00:00 UTC</date>
    <referencenumber>A1</referencenumber><url>https://apply.workable.com/acme/j/A1/</url><company>Acme</company>
    <city>Berlin</city><state></state><country>DE</country><remote>true</remote><description>long text</description>
  </job>
  <job><title>Office Manager</title><date>Tue, 08 Dec 2026 10:00:00 UTC</date>
    <url>https://apply.workable.com/acme/j/B2/</url><company>Acme</company><country>US</country></job>
  <job><title>Senior Software Engineer</title><date>Mon, 07 Dec 2026 09:00:00 UTC</date>
    <referencenumber>A1</referencenumber><url>https://apply.workable.com/acme/j/A1/</url><company>Acme</company>
    <city>Paris</city><country>FR</country><remote>false</remote></job>
  <job><title>Backend Developer</title><date>Wed, 09 Dec 2026 08:00:00 UTC</date>
    <url>https://apply.workable.com/beta/j/C3/</url><company>Beta</company><remote>true</remote></job>
  <job><title>Data Engineer</title><url>http://example.com/not-https</url><company>Gamma</company></job>
  <job><title>Platform Engineer</title><url>https://apply.workable.com/delta/j/D4/</url><company>Delta</company>
    <city>London</city><country>UK</country><remote>true</remote></job>
</source>"""


def _wanted() -> Any:
    return filters.title_wanted([f for _, f in service.tab_filters()])


def test_workable_feed_keeps_wanted_titles_and_folds_a_posting_in_several_places() -> None:
    jobs = {j["url"]: j for j in fetchers.parse_workable_feed(io.BytesIO(WORKABLE_FEED), _wanted())}
    # "Office Manager" is no tab's role; the http:// link is not kept
    assert sorted(jobs) == [
        "https://apply.workable.com/acme/j/A1/",
        "https://apply.workable.com/beta/j/C3/",
        "https://apply.workable.com/delta/j/D4/",
    ]
    acme = jobs["https://apply.workable.com/acme/j/A1/"]
    # the oldest row (Paris) leads; every country is kept, and remote if any place is
    assert acme["location"] == "Paris, France (+1 more)"
    assert (acme["country"], acme["countries"], acme["remote"]) == ("FR", ["FR", "DE"], True)
    assert (acme["updated_at"], acme["id"], acme["ats"]) == ("2026-12-07T09:00:00Z", "A1", "Workable")
    beta = jobs["https://apply.workable.com/beta/j/C3/"]
    assert (beta["location"], beta["country"], beta["countries"], beta["remote"]) == ("Remote", None, [], True)
    assert jobs["https://apply.workable.com/delta/j/D4/"]["countries"] == ["GB"]  # "UK" is GB


def test_workable_jobs_go_to_their_regions() -> None:
    tabs = [(n, f) for n, f in service.tab_filters() if n.endswith(" - Software")]
    jobs = clean_job_data(fetchers.parse_workable_feed(io.BytesIO(WORKABLE_FEED)))
    regions = {
        j["title"]: [n.split(" - ")[0] for n, f in tabs if filters.apply_filters([j], f)]
        for j in jobs
        if j["company"] in ("Acme", "Beta") and j["title"] != "Office Manager"
    }
    # France / Germany goes to EU; a plain "Remote" to the US
    assert regions == {"Senior Software Engineer": ["EU"], "Backend Developer": ["US"]}


def test_a_workable_feed_cut_short_gives_no_jobs(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ET.ParseError):
        fetchers.parse_workable_feed(io.BytesIO(WORKABLE_FEED[:700]))

    def stream(body: bytes, status: int = 200) -> Any:
        response = httpx.Response(status, content=gzip.compress(body), headers={"Content-Encoding": "gzip"})
        return lambda *a, **k: contextlib.nullcontext(response)

    monkeypatch.setattr(fetchers.httpx, "stream", stream(WORKABLE_FEED[:700]))
    assert fetchers.fetch_workable_feed("workable") == ("workable", [], None)
    monkeypatch.setattr(fetchers.httpx, "stream", stream(b"", 429))  # a second download within the hour
    assert fetchers.fetch_workable_feed("workable") == ("workable", [], 429)
    monkeypatch.setattr(fetchers.httpx, "stream", stream(b"", 404))  # not "gone": the next run tries again
    assert fetchers.fetch_workable_feed("workable") == ("workable", [], None)
    monkeypatch.setattr(fetchers.httpx, "stream", stream(WORKABLE_FEED))  # gzipped, as Workable sends it
    slug, jobs, status = fetchers.fetch_workable_feed("workable", _wanted())
    assert (slug, len(jobs), status) == ("workable", 3, 200)


class FakeFeed:
    """The Workable feed, by call: what each download says."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.answer: tuple[int, str | None, int | None] = (200, "Wed, 16 Dec 2026 10:00:00 GMT", None)

    def __call__(
        self,
        slug: str,
        wanted: Any = None,
        since: str | None = None,
        note: fetchers.FeedNote | None = None,
        stop: threading.Event | None = None,
    ) -> fetchers.Result:
        wanted_ok = wanted("Senior Software Engineer") and not wanted("Office Manager")
        self.calls.append({"since": since, "wanted": wanted_ok})
        assert note is not None
        status, note.last_modified, note.retry_after = self.answer
        note.ok, note.text = status == 200, f"answered {status}"
        jobs = [_job("acme", "Software Engineer", "https://apply.workable.com/acme/j/1/", ats="Workable")]
        return slug, jobs if status == 200 else [], status


def test_the_crawl_reads_workable_as_one_feed_with_the_tabs_titles(monkeypatch: pytest.MonkeyPatch) -> None:
    feed = FakeFeed()
    monkeypatch.setitem(crawl.FEEDS, "workable", feed)
    got: list[fetchers.Job] = []
    notes: list[Any] = []
    progress = crawl.Progress()
    total = crawl.crawl(
        ["workable"],
        got.extend,
        progress=progress,
        stop=threading.Event(),
        wanted_title=_wanted(),
        feed_state={"workable": {"last_modified": "Tue, 15 Dec 2026 10:00:00 GMT", "note": "not carried"}},
        on_note=lambda *a: notes.append(a),
    )
    assert (total, feed.calls) == (1, [{"since": "Tue, 15 Dec 2026 10:00:00 GMT", "wanted": True}])
    state = progress.snapshot()["workable"]
    assert (state["companies"], state["last_modified"], state["note"]) == (1, feed.answer[1], "answered 200")
    assert state["tried_at"] and state["wait_until"] is None
    assert notes == [("workable", True, "answered 200")]


def test_workable_sends_if_modified_since_and_keeps_away_when_told(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[Any] = []

    def stream(status: int, headers: dict[str, str]) -> Any:
        def call(*a: Any, **k: Any) -> Any:
            sent.append(k["headers"])
            return contextlib.nullcontext(httpx.Response(status, headers=headers))

        return call

    monkeypatch.setattr(fetchers.httpx, "stream", stream(304, {}))
    note = fetchers.FeedNote()
    assert fetchers.fetch_workable_feed("workable", since="Tue, 15 Dec 2026 10:00:00 GMT", note=note)[2] == 304
    assert sent[-1]["If-Modified-Since"] == "Tue, 15 Dec 2026 10:00:00 GMT" and sent[-1]["Accept-Encoding"] == "gzip"
    assert (note.ok, note.last_modified) == (True, "Tue, 15 Dec 2026 10:00:00 GMT")  # still the feed we have

    monkeypatch.setattr(fetchers.httpx, "stream", stream(429, {"Retry-After": "86400"}))
    note = fetchers.FeedNote()
    assert fetchers.fetch_workable_feed("workable", note=note)[2] == 429
    assert (note.ok, note.retry_after) == (False, 86400)
    assert "not downloaded again for 24 hours" in note.text
    assert fetchers._retry_after(None) == 24 * 3600  # unknown: as long as Workable's block


def test_stopping_the_run_stops_reading_the_workable_feed() -> None:
    stop = threading.Event()
    stop.set()
    with pytest.raises(fetchers.FeedStopped):
        fetchers.parse_workable_feed(io.BytesIO(WORKABLE_FEED), stop=stop)


async def _workable_run(admin: httpx.AsyncClient) -> dict[str, Any]:
    started = await admin.post(f"{API}/runs")
    assert started.status_code == 201, started.text
    assert await runner.tick(SessionLocal) is True
    return dict((await admin.get(f"{API}/runs/{started.json()['id']}")).json())


async def test_workable_is_downloaded_at_most_once_an_hour_and_not_while_it_says_to_wait(
    admin: httpx.AsyncClient, sites: FakeSheet, monkeypatch: pytest.MonkeyPatch
) -> None:
    feed = FakeFeed()
    monkeypatch.setitem(crawl.FEEDS, "workable", feed)
    monkeypatch.setattr(crawl, "load_companies", lambda p: ["workable"] if p == "workable" else [])
    await _settings(admin, platforms=["workable"], write_sheet=False)

    first = await _workable_run(admin)
    assert len(feed.calls) == 1 and (await _saved())["US - Software"] == ["Software Engineer"]
    assert any(e["text"] == "Workable: answered 200" for e in first["log"])

    second = await _workable_run(admin)  # minutes later: not again
    assert len(feed.calls) == 1
    assert any("Workable skipped this time" in e["text"] for e in second["log"])

    async def tried(hours_ago: float, **extra: Any) -> None:  # move every earlier try back in time
        async with SessionLocal() as s:
            for run in (await s.execute(select(JobScrapeRun))).scalars():
                if (run.progress or {}).get("workable", {}).get("tried_at"):
                    at = (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()
                    run.progress = {"workable": {**run.progress["workable"], "tried_at": at, **extra}}
            await s.commit()

    await tried(2)
    feed.answer = (429, None, 86400)
    third = await _workable_run(admin)  # over an hour on: asked again, with the Last-Modified it had
    assert feed.calls[-1]["since"] == "Wed, 16 Dec 2026 10:00:00 GMT"
    assert any(e["text"] == "Workable: answered 429" and e["level"] == "warn" for e in third["log"])

    await tried(2)  # an hour on, but Workable asked for a day
    await _workable_run(admin)
    assert len(feed.calls) == 2
    await tried(2, wait_until=(datetime.now(UTC) - timedelta(minutes=1)).isoformat())
    await _workable_run(admin)  # the day is over
    assert len(feed.calls) == 3


def test_a_site_that_is_down_is_left_for_the_next_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """iCIMS's servers behind its CDN answered every request with 504: not 10,000 companies' worth of waiting."""

    def run(answer: Callable[[int], int | None]) -> tuple[crawl.PlatformProgress, list[Any], set[str]]:
        monkeypatch.setitem(crawl.FETCHERS, "icims", lambda slug: (slug, [], answer(int(slug[1:]))))
        monkeypatch.setattr(crawl, "load_companies", lambda p: [f"c{i:04}" for i in range(1000)])
        notes: list[Any] = []
        progress = crawl.Progress()
        crawl.crawl(
            ["icims"], lambda jobs: None, progress=progress, stop=threading.Event(), on_note=lambda *a: notes.append(a)
        )
        return progress.platforms["icims"], notes, progress.checked["icims"]

    state, notes, checked = run(lambda i: 504 if i % 2 else None)  # down: no answer, or the CDN's 504
    assert (state.checked, state.done, len(checked)) == (100, True, 100)  # the other 900: the next run
    assert notes[0][:2] == ("icims", False) and "other 900 companies wait for the next run" in notes[0][2]

    state, notes, checked = run(lambda i: 504 if i % 2 else 404)  # a gone board is an answer: the site is up
    assert (state.checked, notes) == (1000, [])


def test_proxies_that_worked_for_a_site_go_first_and_one_refused_after_working_only_rests() -> None:
    now = datetime.now(UTC)
    # Three worked for Workday before; the others are refused (Cloudflare refuses most proxies' addresses).
    exits = [_exit(f"p{i}", lambda r, i=i: httpx.Response(200, json={}) if i < 3 else _cloudflare()) for i in range(20)]
    for e in exits[:3]:
        e.load("myworkdayjobs.com", now - timedelta(days=1), None, now)  # worked yesterday
    exits[3].load("myworkdayjobs.com", now - timedelta(days=30), None, now)  # too long ago: not known good
    exits[4].load("myworkdayjobs.com", None, now + timedelta(days=1), now)  # frozen
    exits[5].load("myworkdayjobs.com", None, now - timedelta(hours=1), now)  # its freeze is over
    pool = net.Pool(exits)
    pool.start()
    assert pool.known("myworkdayjobs.com") == (1, 3)
    for _ in range(500):
        assert pool.get("https://acme.wd1.myworkdayjobs.com/jobs").status_code == 200
    assert sum(e.requests for e in exits[:3]) == 500  # every request got through one that works
    # The others were each tried once now and then (1 in 5 requests), refused, and frozen: not tried again.
    assert all(e.requests <= 1 for e in exits[3:]) and exits[4].requests == 0  # 4 was frozen already
    assert pool.frozen["myworkdayjobs.com"] == sum(e.requests for e in exits[3:])
    assert pool.site_changes() == []  # no ids: only saved proxies are saved

    calls: list[str] = []

    def refuses(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(403)

    rested: list[Any] = []
    good = net.Exit(label="good", url="http://good:8080", id="1")
    good.client = httpx.Client(transport=httpx.MockTransport(refuses))
    good.load("myworkdayjobs.com", now - timedelta(hours=2), None, now)
    pool = net.Pool([good, _exit("other", lambda r: httpx.Response(200))], on_rest=lambda *x: rested.append(x))
    pool.start()
    for _ in range(3):
        pool.get("https://acme.wd1.myworkdayjobs.com/jobs")
    # Too many requests for now, not refused for good: rested in this run, not frozen for days
    assert rested and rested[0][:2] == ("good", "myworkdayjobs.com") and pool.frozen == {}
    assert "myworkdayjobs.com" not in good.frozen_until and pool.site_changes() == []


async def test_what_sites_think_of_proxies_is_kept_for_the_next_runs(
    admin: httpx.AsyncClient, sites: FakeSheet
) -> None:
    now = datetime.now(UTC)
    async with SessionLocal() as s:
        admin_id = admin.user_id  # type: ignore[attr-defined]
        a = await dev_search.create_proxy(s, actor_id=admin_id, label="A", url="http://u:p@10.0.0.1:3128")
        b = await dev_search.create_proxy(s, actor_id=admin_id, label="B", url="http://u:p@10.0.0.2:3128")
        gone = await dev_search.create_proxy(s, actor_id=admin_id, label="Gone", url="http://u:p@10.0.0.3:3128")
        await s.commit()
    later = now + timedelta(days=3)
    async with SessionLocal() as s:
        await service.save_proxy_sites(
            s,
            [
                (str(a.id), "myworkdayjobs.com", now - timedelta(days=1), None),
                (str(b.id), "myworkdayjobs.com", None, later),
                (str(uuid.uuid4()), "myworkdayjobs.com", None, later),  # deleted during the run: left out
            ],
        )
        await s.commit()
        # Frozen after it had worked: the worked_at saved before stays. Working again: unfrozen.
        await service.save_proxy_sites(
            s,
            [(str(a.id), "myworkdayjobs.com", None, later), (str(b.id), "myworkdayjobs.com", now, None)],
        )
        await s.commit()
        rows = {(pid, site): (w, f) for pid, site, w, f in await service.proxy_sites(s)}
    assert rows == {
        (str(a.id), "myworkdayjobs.com"): (now - timedelta(days=1), later),
        (str(b.id), "myworkdayjobs.com"): (now, None),
    }
    assert gone.id not in {pid for pid, _ in rows}

    # The next run starts with them, and says so
    await _settings(admin, platforms=["greenhouse"])
    started = await admin.post(f"{API}/runs")
    assert await runner.tick(SessionLocal) is True
    run = (await admin.get(f"{API}/runs/{started.json()['id']}")).json()
    assert any(
        e["text"].startswith("myworkdayjobs.com: 1 proxies known to work there (used first), 1 frozen there")
        for e in run["log"]
    ), [e["text"] for e in run["log"]]


def test_a_sites_own_json_403_isnt_a_refused_proxy() -> None:
    """Workday's "permission denied" (a career site that isn't public any more) is the same through every proxy:
    answered once, and no proxy rests or is frozen for it. A Cloudflare refusal still moves on to the next proxy."""
    calls: list[str] = []

    def closed(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(403, json={"errorCode": "S22", "message": "permission denied"})

    pool = net.Pool([_exit(f"p{i}", closed) for i in range(5)])
    assert pool.get("https://uta.wd5.myworkdayjobs.com/wday/cxs/uta/uta/jobs").status_code == 403
    assert len(calls) == 1 and pool.frozen == {}
    assert net.refused(_cloudflare())
    assert net.refused(httpx.Response(429, json={}))
    assert net.refused(httpx.Response(403, json={}, headers={"cf-mitigated": "challenge"}))
    assert not net.refused(httpx.Response(404, text="gone"))


def test_workday_marks_its_remote_jobs_and_reads_where_a_wanted_job_is(monkeypatch: pytest.MonkeyPatch) -> None:
    """Workday's list seldom says a job is remote, nor where a job in several places is ("2 Locations"). The jobs under
    the search's remote facet values are asked for and marked remote; a job whose title a tab wants and whose entry
    names no country is read from its own page. Only those: other jobs cost no request."""
    monkeypatch.setattr(fetchers, "_jitter", lambda *_: None)
    asked: list[str] = []
    postings = [
        {"title": "Senior Software Engineer", "externalPath": "/job/a", "locationsText": "2 Locations"},
        {"title": "Backend Engineer", "externalPath": "/job/b", "locationsText": "US, TX, Austin"},
        {"title": "Store Associate", "externalPath": "/job/c", "locationsText": "3 Locations"},
        {
            "title": "Data Engineer",
            "externalPath": "/job/d",
            "locationsText": "Omaha, NE",
            "postedOn": "Posted 30+ Days Ago",
        },
    ]
    facets = [
        {
            "facetParameter": "remoteType",
            "values": [
                {"descriptor": "Remote", "id": "r1", "count": 1},
                {"descriptor": "Hybrid: Remote and Office", "id": "h1", "count": 1},
            ],
        },
        {
            "facetParameter": "locationMainGroup",
            "values": [
                {
                    "facetParameter": "locations",
                    "values": [
                        {"descriptor": "Remote - US", "id": "l1", "count": 1},
                        {"descriptor": "Austin, TX", "id": "l2", "count": 3},
                    ],
                }
            ],
        },
    ]

    def answer(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            asked.append(request.url.path)
            return httpx.Response(
                200,
                json={
                    "jobPostingInfo": {
                        "location": "US, CA, San Jose",
                        "additionalLocations": ["Remote, USA"],
                        "startDate": "2026-12-01",
                        "jobRequisitionLocation": {"country": {"alpha2Code": "US"}},
                    }
                },
            )
        applied = json.loads(request.content)["appliedFacets"]
        asked.append(json.dumps(applied, sort_keys=True))
        if applied == {"remoteType": ["r1"]}:
            return httpx.Response(200, json={"total": 1, "jobPostings": [postings[1]]})
        if applied == {"locations": ["l1"]}:
            return httpx.Response(200, json={"total": 1, "jobPostings": [postings[0]]})
        return httpx.Response(200, json={"total": len(postings), "jobPostings": postings, "facets": facets})

    pool = net.Pool([_exit("p", answer)])
    net.use(pool)
    try:
        _, jobs, status = fetchers.fetch_company_jobs_workday("acme|wd1|careers", wanted=lambda t: "Engineer" in t)
    finally:
        pool.close()
        net.use(net.Pool([]))
    by_path = {j["url"].rsplit("/", 1)[-1]: j for j in jobs}
    assert status == 200 and len(jobs) == 4
    assert by_path["a"]["remote"] and by_path["b"]["remote"]  # under "Remote - US" and Remote Type: Remote
    assert not by_path["c"]["remote"] and not by_path["d"]["remote"]
    # "2 Locations", wanted: read from its page. Its places and the date it was posted.
    assert by_path["a"]["countries"] == ["US"] and by_path["a"]["updated_at"] == "2026-12-01"
    assert by_path["a"]["location"].startswith("US, CA, San Jose; Remote, USA")
    assert by_path["d"]["country"] == "US"  # Nebraska, not "northeast": no page needed
    assert by_path["d"]["updated_at"] is not None  # "30+ Days Ago"
    # One page each for the job list and the two remote values; one job page: the wanted job with no country.
    assert asked.count("/wday/cxs/acme/careers/job/a") == 1 and sum(p.startswith("/wday") for p in asked) == 1
    assert sorted(a for a in asked if a.startswith("{")) == ['{"locations": ["l1"]}', '{"remoteType": ["r1"]}', "{}"]


def test_workday_dates() -> None:
    today = datetime.now(UTC).date()
    assert fetchers._parse_workday_posted_on("Posted Today") == today.isoformat()
    assert fetchers._parse_workday_posted_on("Posted Yesterday") == (today - timedelta(days=1)).isoformat()
    assert fetchers._parse_workday_posted_on("Posted 30+ Days Ago") == (today - timedelta(days=30)).isoformat()
    assert fetchers._parse_workday_posted_on("Posted 3 Days Ago") == (today - timedelta(days=3)).isoformat()


@pytest.mark.parametrize(
    ("location", "country"),
    [
        ("Omaha, NE", "US"),  # Nebraska, not a direction
        ("Stockholm, SE", "SE"),
        ("N Main St, Austin, TX", "US"),
        ("Texas", "US"),
        ("Georgia", None),  # the state, or the country
        ("IN", None),
    ],
)
def test_state_codes_and_names_place_a_job(location: str, country: str | None) -> None:
    assert geolocation.parse_job_location(location)["country"] == country
