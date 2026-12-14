"""The job scraper process. Run with `python -m app.job_scraper` (the `scraper` service in infra/docker-compose.yml).

Every few seconds it looks for a scrape to run: one queued from Bidding -> Job scraper (Run now), or the daily one
when it's due. A scrape takes from minutes to hours, so it runs here rather than in the API or the worker. Stopped
(e.g. by a deploy), it ends the scrape it was on and starts it again when it comes back.
"""

import asyncio
import contextlib
import signal
import sys
import threading

import structlog

from app.core.db import SessionLocal, engine
from app.core.logging import configure_logging
from app.models import import_all_models

log = structlog.get_logger()

LOOK_EVERY_SECONDS = 10.0


async def run() -> None:
    from app.modules.job_scrape import runner

    stop = asyncio.Event()
    shutdown = threading.Event()  # seen by a scrape's threads

    def on_signal() -> None:
        stop.set()
        shutdown.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows: rely on KeyboardInterrupt
            loop.add_signal_handler(sig, on_signal)
    log.info("job_scraper.started")
    try:
        await runner.recover(SessionLocal)
    except Exception:
        log.exception("job_scraper.recover_failed")
    while not stop.is_set():
        try:
            ran = await runner.tick(SessionLocal, shutdown=shutdown)
        except Exception:
            log.exception("job_scraper.tick_failed")
            ran = False
        if not ran:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=LOOK_EVERY_SECONDS)
    await engine.dispose()
    log.info("job_scraper.stopped")


OPEN_FILES_WANTED = 65536


def _raise_open_files_limit() -> None:
    """A crawl holds a connection pool per proxy plus ~160 requests at once: far past Docker's default soft limit of
    1,024 open files, at which point anything that opens a file or socket fails (EMFILE). Raise the soft limit as far
    as the hard limit allows (infra/docker-compose.yml raises the hard limit too)."""
    if sys.platform == "win32":  # no such limit
        return
    import resource

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    wanted = OPEN_FILES_WANTED if hard == resource.RLIM_INFINITY else min(OPEN_FILES_WANTED, hard)
    if soft == resource.RLIM_INFINITY or soft >= wanted:
        return
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (wanted, hard))
        log.info("job_scraper.open_files_limit", before=soft, now=wanted, hard=hard)
    except (ValueError, OSError) as exc:
        log.warning("job_scraper.open_files_limit_unchanged", soft=soft, hard=hard, error=str(exc))


def main() -> None:
    configure_logging()
    _raise_open_files_limit()
    import_all_models()
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run())


if __name__ == "__main__":
    main()
