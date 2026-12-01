"""Jobs go to their tabs while the crawl runs, instead of after it finishes. From job-scraper's stream.py.

Crawl threads hand each company's jobs to ``Streamer.put``. One background thread filters them per tab and hands a
tab's matches to its writers (the database, the Google Sheet) every ``batch_size`` jobs, or every ``flush_seconds``
when fewer arrive. Jobs that match no tab are dropped right away, so memory stays small however many companies are
crawled. If a writer fails, the crawl stops (``put`` raises) rather than carry on without it.
"""

import queue
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

from app.modules.job_scrape.engine.filters import Job, apply_filters, clean_job_data, enrich_salary, job_identity


class Writer(Protocol):
    name: str

    def add(self, tab: str, jobs: list[Job]) -> int:
        """Saves the jobs new to this tab; returns how many were new."""
        ...


class Tab:
    """One output tab: its filters, and how many jobs it got this run."""

    def __init__(self, name: str, filters: dict[str, Any]) -> None:
        self.name, self.filters = name, filters
        self.matched = 0
        self.added: dict[str, int] = {}  # writer name -> new jobs it saved
        self.pending: list[Job] = []
        self._keys: set[str] = set()
        self._idents: set[str] = set()

    def offer(self, jobs: list[Job]) -> None:
        """Queue the jobs that pass this tab's filters. A job whose key or company + title was already kept this run
        (a repost, or the same job on another board) is skipped."""
        for job in apply_filters(jobs, self.filters):
            ident = job_identity(job.get("company"), job.get("title"))
            if job["key"] in self._keys or ident in self._idents:
                continue
            self._keys.add(job["key"])
            self._idents.add(ident)
            self.pending.append(job)

    def flush(self, writers: list[Writer]) -> None:
        if not self.pending:
            return
        batch, self.pending = self.pending, []
        enrich_salary(batch)
        self.matched += len(batch)
        for w in writers:
            self.added[w.name] = self.added.get(w.name, 0) + w.add(self.name, batch)


class Streamer:
    def __init__(
        self,
        tabs: list[Tab],
        writers: list[Writer],
        *,
        batch_size: int = 100,
        flush_seconds: float = 60,
        on_flush: Callable[[], None] | None = None,
    ) -> None:
        self.tabs, self.writers = tabs, writers
        self.batch_size, self.flush_seconds, self.on_flush = batch_size, flush_seconds, on_flush
        # Bounded, so crawl threads wait instead of piling up jobs while a writer is slow.
        self._queue: queue.Queue[list[Job] | None] = queue.Queue(maxsize=500)
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, name="job-scrape-writer", daemon=True)
        self._thread.start()

    @property
    def error(self) -> BaseException | None:
        return self._error

    def put(self, jobs: list[Job]) -> None:
        """Called from crawl threads with one company's jobs."""
        while True:
            if self._error:
                raise RuntimeError("saving the jobs failed; stopping the scrape") from self._error
            try:
                self._queue.put(jobs, timeout=1)
                return
            except queue.Full:
                continue

    def close(self) -> None:
        """Hand over whatever is left and stop the thread. Raises if saving failed."""
        if not self._error:
            self._queue.put(None)
        self._thread.join()
        if self._error:
            raise self._error

    def _run(self) -> None:
        last_flush = time.monotonic()
        try:
            while True:
                try:
                    jobs = self._queue.get(timeout=1)
                except queue.Empty:
                    jobs = []
                if jobs is None:
                    break
                if jobs:
                    cleaned = clean_job_data(jobs)
                    for tab in self.tabs:
                        tab.offer(cleaned)
                due = time.monotonic() - last_flush >= self.flush_seconds
                flushed = False
                for tab in self.tabs:
                    if len(tab.pending) >= self.batch_size or (due and tab.pending):
                        tab.flush(self.writers)
                        flushed = True
                if due:
                    last_flush = time.monotonic()
                if (flushed or due) and self.on_flush:
                    self.on_flush()
            for tab in self.tabs:
                tab.flush(self.writers)
            if self.on_flush:
                self.on_flush()
        except BaseException as e:  # surfaced to crawl threads by put() and to the runner by close()
            self._error = e
