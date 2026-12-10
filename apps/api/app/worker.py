"""Background worker. Run with `python -m app.worker`.

- processes the transactional outbox continuously
- every ERP_MAIL_SYNC_SECONDS (2 minutes): everyone's connected mailbox is copied from the mail server, alongside
  everything else so a slow mail server holds nothing up
- alongside, in its own loop: each connected mailbox's Inbox is watched (IMAP IDLE), so new mail is copied the
  moment it arrives
- every minute: calendar reminders, "due today" task notices, and weekly reports (Friday's reminder, Monday's
  missing reports to their managers); then notifications still unread after 10 minutes go out by email too
  (Settings -> Notifications)
- nightly (after 02:00 company time): consistency checks, the Watchlist (new serious findings notify finance and
  administrators), on Monday the weekly Company Brief (AI; tells finance and administrators), customers with no
  payment, open project or edit for the set period marked inactive (Settings → Company), then an automatic backup
  (Settings → Backups), removing automatic ones older than ERP_BACKUPS_KEEP_DAYS; administrators are notified in
  the app if either fails
- alongside, in its own loop: developer searches (GitHub), one request at a time for each active search, until each
  has been through all its locations and keywords
"""

import asyncio
import contextlib
import signal
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import checks, clock
from app.core.config import get_settings
from app.core.db import SessionLocal, engine
from app.core.errors import NotFound
from app.core.logging import configure_logging
from app.core.outbox import process_batch
from app.models import import_all_models
from app.modules.backups import api as backups

log = structlog.get_logger()

REMINDER_EVERY_SECONDS = 60
NIGHTLY_HOUR = 2
DEV_SEARCH_DELAY_SECONDS = 1.0  # between GitHub requests while a search is active
DEV_SEARCH_IDLE_SECONDS = 5.0  # between looks for a search to work on


async def dev_search_loop(stop: asyncio.Event) -> None:
    from app.modules.dev_search import api as dev_search

    while not stop.is_set():
        try:
            worked = await dev_search.work_once(SessionLocal)
        except Exception:
            log.exception("worker.dev_search_failed")
            worked = 0
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=DEV_SEARCH_DELAY_SECONDS if worked else DEV_SEARCH_IDLE_SECONDS)


async def sheet_export_loop(stop: asyncio.Event) -> None:
    """Sends developers to people's Google Sheets, a batch at a time. Its own loop: a sheet can take half a minute
    to answer, and searches shouldn't wait for it."""
    from app.modules.dev_search import api as dev_search

    while not stop.is_set():
        try:
            worked = await dev_search.export_once(SessionLocal)
        except Exception:
            log.exception("worker.sheet_export_failed")
            worked = 0
        if not worked:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=DEV_SEARCH_IDLE_SECONDS)


async def reminders_job() -> int:
    from app.modules.calendar import api as calendar
    from app.modules.work_reports import api as work_reports

    async with SessionLocal() as session:
        now = datetime.now(UTC)
        sent = await calendar.send_reminders(session, now)
        sent += await work_reports.send_reminders(session, now)
        await session.commit()
    return sent


async def notification_email_job() -> int:
    """Notifications still unread after 10 minutes, by email too (Settings -> Notifications)."""
    from app.modules.mail import api as mail

    async with SessionLocal() as session:
        sent = await mail.email_due(session)
        await session.commit()
    return sent


async def mail_job() -> int:
    from app.modules.mail import api as mail

    return await mail.sync_all()


async def mail_watch_loop(stop: asyncio.Event) -> None:
    from app.modules.mail import api as mail

    try:
        await mail.watch_loop(stop)
    except Exception:
        log.exception("worker.mail_watch_failed")


async def notify_admins(session: AsyncSession, *, kind: str, title: str, body: str, link: str) -> None:
    """The bell icon of every administrator, at most once a day per kind."""
    from app.modules.calendar import api as calendar
    from app.modules.rbac import api as rbac

    today = clock.today()
    for admin in await rbac.admin_user_ids(session):
        await calendar.notify(
            session,
            user_id=admin,
            kind=kind,
            title=title,
            body=body[:2000],
            link=link,
            dedupe_key=f"{kind}:{today}:{admin}",
        )


async def nightly_checks_job() -> bool:
    async with SessionLocal() as session:
        results = await checks.run_all(session)
        failed = [r for r in results if not r.ok]
        for r in results:
            (log.warning if not r.ok else log.info)("check.result", check=r.key, ok=r.ok, detail=r.detail)
        if failed:
            await notify_admins(
                session,
                kind="system_check_failed",
                title=f"{len(failed)} consistency check(s) failed",
                body="; ".join(f"{r.label}: {r.detail}" for r in failed),
                link="/settings/system",
            )
        await session.commit()
    return not failed


async def nightly_watchlist_job() -> int:
    """Record today's Watchlist findings and tell finance and administrators about new serious ones."""
    from app.modules.reporting import api as reporting

    async with SessionLocal() as session:
        new = await reporting.nightly_watchlist(session)
        await session.commit()
    log.info("watchlist.checked", new_serious=new)
    return new


async def weekly_brief_job() -> bool:
    """Monday: the week's Company Brief, then each department manager's Group Brief, after the Watchlist so they
    read today's findings."""
    from app.modules.reporting import api as reporting

    made = await reporting.weekly_brief()
    groups = await reporting.weekly_group_briefs()  # each department manager's, after the company's
    log.info("brief.weekly", made=made, group_briefs=groups)
    return made


async def nightly_customers_job() -> int:
    """Mark inactive the customers with no payment, open project or edit for the company's set period."""
    from app.modules.parties import api as parties

    async with SessionLocal() as session:
        changed = await parties.deactivate_dormant_customers(session)
        await session.commit()
    log.info("customers.deactivated", count=len(changed), names=[p.name for p in changed])
    return len(changed)


async def nightly_backup_job() -> None:
    try:
        await backups.nightly()
    except Exception as exc:
        log.exception("worker.backup_failed")
        async with SessionLocal() as session:
            await notify_admins(
                session,
                kind="backup_failed",
                title="Last night's backup failed",
                body=str(exc),
                link="/settings/backups",
            )
            await session.commit()


async def company_timezone() -> ZoneInfo:
    from app.modules.settings import api as settings

    async with SessionLocal() as session:
        try:
            return ZoneInfo((await settings.get_company(session)).timezone)
        except NotFound:  # a first install, before the seed
            return ZoneInfo("UTC")


async def _logged(job: Any, event: str) -> int:
    try:
        return await job
    except Exception:
        log.exception(event)
        return 0


def nightly_due(now: datetime, last_run: date | None) -> bool:
    """`now` is in the company's time zone."""
    return now.hour >= NIGHTLY_HOUR and last_run != now.date()


def last_nightly_run(timezone: ZoneInfo) -> date | None:
    """Survives restarts: a deploy after 02:00 must not make another backup that night."""
    newest = backups.last_automatic()
    return newest.astimezone(timezone).date() if newest else None


async def run() -> None:
    settings = get_settings()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):  # Windows: rely on KeyboardInterrupt
            loop.add_signal_handler(sig, stop.set)
    log.info("worker.started")
    last_reminders = 0.0
    last_mail = 0.0
    mail_task: asyncio.Task[int] | None = None
    last_nightly = last_nightly_run(await company_timezone())
    searches = asyncio.create_task(dev_search_loop(stop))
    exports = asyncio.create_task(sheet_export_loop(stop))
    mail_watch = asyncio.create_task(mail_watch_loop(stop))
    while not stop.is_set():
        try:
            handled = await process_batch(SessionLocal, settings.worker_batch_size)
        except Exception:
            log.exception("worker.batch_failed")
            handled = 0
        now = loop.time()
        if now - last_mail >= settings.mail_sync_seconds and (mail_task is None or mail_task.done()):
            last_mail = now
            mail_task = asyncio.create_task(_logged(mail_job(), "worker.mail_failed"))
        if now - last_reminders >= REMINDER_EVERY_SECONDS:
            last_reminders = now
            try:
                await reminders_job()
            except Exception:
                log.exception("worker.reminders_failed")
            try:
                await notification_email_job()
            except Exception:
                log.exception("worker.notification_email_failed")
            try:
                local_now = datetime.now(await company_timezone())
                if nightly_due(local_now, last_nightly):
                    last_nightly = local_now.date()
                    try:
                        await nightly_checks_job()
                    except Exception:
                        log.exception("worker.checks_failed")
                    try:
                        await nightly_watchlist_job()
                    except Exception:
                        log.exception("worker.watchlist_failed")
                    if local_now.weekday() == 0:
                        try:
                            await weekly_brief_job()
                        except Exception:
                            log.exception("worker.brief_failed")
                    try:
                        await nightly_customers_job()
                    except Exception:
                        log.exception("worker.customers_failed")
                    await nightly_backup_job()
            except Exception:
                log.exception("worker.nightly_failed")
        if handled == 0:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=settings.worker_poll_seconds)
    if mail_task is not None and not mail_task.done():
        mail_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await mail_task
    await searches
    await exports
    await mail_watch
    await engine.dispose()
    log.info("worker.stopped")


def main() -> None:
    configure_logging()
    import_all_models()
    import app.main  # noqa: F401  (building the app runs every module's setup: checks, lookups)

    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run())


if __name__ == "__main__":
    main()
