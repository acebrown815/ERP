"""Writes the scraped jobs to the Google Sheet too, through job-scraper's Apps Script web app (apps_script/Code.gs,
the one Bidding -> Bidding Sheets reads as the job list). From job-scraper's sheets.py.

The web app applies changes addressed by the ``key`` column; what to change is decided here. On each run:
  * only jobs not in the sheet yet are added, at the top, first_seen = today. A job is already there if its key or
    its company + title (filters.job_identity) matches a row, so reposts and the same job on another board aren't
    added twice
  * jobs already in the sheet are left alone, even if scraped again
  * rows are removed ``prune_after_days`` after their first_seen date
  * the sheet is capped at ``max_rows`` by dropping the oldest (bottom) rows
Columns people add by hand (status, notes, ...) are never touched. Google is reached directly, never through the
proxies (they're for the job sites).
"""

import re
import time
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from typing import Any

import httpx

from app.modules.job_scrape.engine.filters import Job, job_identity

# Columns this tool owns. Anything else in the header row is people's own data and is kept as-is.
COLUMNS = [
    "key",
    "title",
    "company",
    "location",
    "country",
    "remote",
    "skill_level",
    "salary",
    "ats",
    "is_recruiter",
    "posted_at",
    "first_seen",
    "url",
]
READ_CHUNK_ROWS = 5_000
WRITE_CHUNK_ROWS = 2_000
KEY_CHUNK = 20_000
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Tests replace it with an httpx.MockTransport; `sleep` with a no-op.
transport: httpx.BaseTransport | None = None
sleep: Callable[[float], None] = time.sleep


class SheetError(Exception):
    """The web app couldn't be reached or answered with an error."""


def job_fields(job: Job) -> dict[str, Any]:
    return {
        "key": job["key"],
        "title": job.get("title") or "",
        "company": job.get("company") or "",
        "location": job.get("location") or "",
        "country": job.get("country") or "",
        "remote": bool(job.get("remote")),
        "skill_level": job.get("skill_level") or "",
        "salary": job.get("salary") if job.get("salary") is not None else "",
        "ats": job.get("ats") or "",
        "is_recruiter": bool(job.get("is_recruiter")),
        "posted_at": (job.get("updated_at") or "")[:10],
        "url": job.get("url") or "",
    }


def _to_cell(value: Any) -> Any:
    """Sheets parses written strings like typed input. A leading apostrophe forces text, which keeps titles like
    "=foo" or "+1 555" from turning into formulas or numbers. ISO dates are left bare so they become real dates."""
    if value is None:
        return ""
    if isinstance(value, str) and value and not ISO_DATE_RE.match(value):
        return "'" + value
    return value


def _chunks[T](items: list[T], size: int) -> Iterator[list[T]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


class WebAppClient:
    """Every action is idempotent, so retries are safe."""

    def __init__(self, url: str, token: str, retries: int = 8, timeout: float = 360) -> None:
        self.url, self.token, self.retries = url, token, retries
        self.client = httpx.Client(timeout=timeout, transport=transport, follow_redirects=False)

    def _post(self, body: dict[str, Any]) -> httpx.Response:
        """POST, then fetch the result, following redirects by hand. Apps Script answers a POST with a 302 to a
        googleusercontent.com/macros/echo URL holding the result: that one is fetched with GET; any other redirect
        gets the POST again (a GET reaching the script would run doGet and lose the action). Google regularly loses
        the result (404 on the echo URL, or a redirect elsewhere): that raises, and call() sends it again."""
        resp = self.client.post(self.url, json=body)
        for _ in range(5):
            if not resp.is_redirect:
                return resp
            location = resp.headers["Location"]
            if "/macros/echo" not in location:
                resp = self.client.post(location, json=body)
                continue
            resp = self.client.get(location)
            if resp.status_code == 404 or resp.is_redirect:
                raise SheetError(f"Google lost the result (HTTP {resp.status_code})")
            return resp
        raise SheetError("too many redirects")

    def call(self, sheet: str, action: str, **params: Any) -> dict[str, Any]:
        body = {"token": self.token, "sheet": sheet, "action": action, **params}
        for attempt in range(self.retries + 1):
            try:
                resp = self._post(body)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise SheetError(f"HTTP {resp.status_code}")
                if resp.status_code >= 400:
                    raise SheetError(f"HTTP {resp.status_code}: {resp.text[:200]}")
                try:
                    data = resp.json()
                except ValueError:
                    raise SheetError(
                        "the web app didn't answer with JSON (check the URL ends in /exec and its access is "
                        f"'Anyone'): {resp.text[:200]!r}"
                    ) from None
                if "service" in data:  # doGet's health-check reply: the request reached the script as a GET
                    raise SheetError("the request reached doGet instead of doPost")
            except (SheetError, httpx.HTTPError) as e:
                if attempt == self.retries:
                    raise SheetError(f"{sheet}: {action} kept failing: {e}") from e
                sleep(min(5 * 2**attempt, 30))
                continue
            if not data.get("ok"):
                raise SheetError(f"{sheet}: {action}: {data.get('error')}")
            return data
        raise SheetError(f"{sheet}: {action} kept failing")

    def read_columns(self, sheet: str, columns: list[str]) -> tuple[list[str], dict[str, list[Any]]]:
        """The header and the given columns for every data row."""
        header: list[str] = []
        values: dict[str, list[Any]] = {c: [] for c in columns}
        offset = 0
        while True:
            data = self.call(sheet, "read_columns", columns=columns, offset=offset, limit=READ_CHUNK_ROWS)
            if "columns" not in data or "total_rows" not in data:
                raise SheetError(f"{sheet}: the web app's answer isn't what job-scraper's Code.gs sends")
            header = [str(h) for h in data["header"]]
            got = max((len(data["columns"].get(c) or []) for c in columns), default=0)
            for c in columns:
                col = list(data["columns"].get(c) or [])
                values[c].extend(col + [""] * (got - len(col)))
            offset += got
            if not got or offset >= int(data["total_rows"]):
                return header, values

    def close(self) -> None:
        self.client.close()


class SheetTab:
    """One tab: read once when opened (old rows pruned, the header completed); then ``add`` inserts only jobs not
    already there or in an earlier batch. ``rows``: every row's own columns when opened with ``full``."""

    def __init__(
        self,
        client: WebAppClient,
        worksheet: str,
        *,
        today: date,
        prune_after_days: int = 30,
        max_rows: int | None = None,
        full: bool = False,
    ) -> None:
        self.client, self.worksheet, self.max_rows = client, worksheet, max_rows
        self.today_s = today.isoformat()
        wanted = COLUMNS if full else ["key", "first_seen", "company", "title"]
        header, cols = client.read_columns(worksheet, wanted)
        n = len(cols["key"])
        self.rows: list[dict[str, Any]] = [{c: cols[c][i] for c in wanted} for i in range(n)] if full else []
        full_header = list(header) + [c for c in COLUMNS if c not in header]
        if full_header != header:
            client.call(worksheet, "set_header", header=full_header)
        self.header = full_header
        existing = {str(k): str(fs or "") for k, fs in zip(cols["key"], cols["first_seen"], strict=True) if k}
        # Pruned rows stay known, so a job removed today isn't added again in the same run.
        self.known_keys = set(existing)
        self.known_idents = {job_identity(c, t) for c, t in zip(cols["company"], cols["title"], strict=True) if c or t}
        self.existing_rows = len(existing)
        self.inserted = self.deleted = 0
        if prune_after_days:
            cutoff = (today - timedelta(days=prune_after_days)).isoformat()
            # ISO dates compare correctly as strings; rows without a date are kept.
            prune = [k for k, fs in existing.items() if fs and fs[:10] < cutoff]
            for chunk in _chunks(prune, KEY_CHUNK):
                self.deleted += int(client.call(worksheet, "delete_keys", keys=chunk)["deleted"])

    def new_rows(self, jobs: list[Job]) -> list[list[Any]]:
        idx = {col: self.header.index(col) for col in COLUMNS}
        fresh = []
        for job in jobs:  # first arrival wins among duplicates
            ident = job_identity(job.get("company"), job.get("title"))
            if job["key"] in self.known_keys or ident in self.known_idents:
                continue
            self.known_keys.add(job["key"])
            self.known_idents.add(ident)
            fresh.append(job)
        rows = []
        for job in sorted(fresh, key=lambda j: ((j.get("company") or "").lower(), (j.get("title") or "").lower())):
            row: list[Any] = [""] * len(self.header)
            for col, value in job_fields(job).items():
                row[idx[col]] = value
            row[idx["first_seen"]] = self.today_s
            rows.append([_to_cell(v) for v in row])
        return rows

    def add(self, jobs: list[Job]) -> int:
        """Insert the jobs new to this tab, at the top. Returns how many."""
        inserted = 0
        # Each chunk goes in at the top, so the last chunk is sent first to keep the order.
        for chunk in reversed(list(_chunks(self.new_rows(jobs), WRITE_CHUNK_ROWS))):
            inserted += int(self.client.call(self.worksheet, "insert_rows", values=chunk)["inserted"])
        self.inserted += inserted
        return inserted

    def finish(self) -> None:
        if self.max_rows:
            self.deleted += int(self.client.call(self.worksheet, "trim", max_rows=self.max_rows)["deleted"])


class SheetWriter:
    """The Writer (stream.Writer) for the Google Sheet: one SheetTab per tab, opened up front with ``open``."""

    name = "sheet"

    def __init__(self, client: WebAppClient) -> None:
        self.client = client
        self.tabs: dict[str, SheetTab] = {}

    def open(self, worksheet: str, **kwargs: Any) -> SheetTab:
        self.tabs[worksheet] = SheetTab(self.client, worksheet, **kwargs)
        return self.tabs[worksheet]

    def add(self, tab: str, jobs: list[Job]) -> int:
        return self.tabs[tab].add(jobs)

    def finish(self) -> None:
        for t in self.tabs.values():
            t.finish()
        self.client.close()
