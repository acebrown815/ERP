"""New mail the moment it arrives, like Gmail: the worker keeps a connection to each connected mailbox waiting on its
Inbox (IMAP IDLE), and when the server says the Inbox changed, the Inbox is copied right away.

One thread per mailbox, since waiting blocks. The regular sync (every ERP_MAIL_SYNC_SECONDS) still runs: it brings
the other folders and anything missed (a dropped connection, say) in line.
"""

import asyncio
import contextlib
import threading
import uuid
from collections.abc import Coroutine
from typing import Any

import structlog
from sqlalchemy import select

from app.core.db import SessionLocal
from app.modules.mail import crypto, transport
from app.modules.mail.models import MailAccount
from app.modules.mail.service import folder_by_role, sync_account

log = structlog.get_logger()

WAIT_SECONDS = 120.0  # one IDLE at a time, well inside the 29 minutes servers allow; also how soon a watcher stops
RECONCILE_SECONDS = 30.0  # how soon a newly connected mailbox is watched
BACKOFF_SECONDS = (5.0, 30.0, 120.0, 300.0)  # after failures in a row (a changed password waits for the next sign-in)
INBOX = "INBOX"


async def _credentials(account_id: uuid.UUID) -> tuple[str, str] | None:
    async with SessionLocal() as session:
        account = await session.get(MailAccount, account_id)
        if account is None:
            return None
        return account.username, crypto.decrypt(account.password_encrypted)


async def sync_inbox(account_id: uuid.UUID, connection: transport.Mailbox | None = None) -> bool:
    """Copy the Inbox now (over `connection` when given: no signing in again). If a sync of this mailbox is already
    running, try again shortly: it may have looked at the Inbox before the new mail came."""
    for _ in range(15):
        async with SessionLocal() as session:
            account = await session.get(MailAccount, account_id)
            if account is None:
                return False
            inbox = await folder_by_role(session, account, "inbox")
            done = await sync_account(session, account_id, only=[inbox.path] if inbox else None, connection=connection)
            await session.commit()
        if done:
            return True
        await asyncio.sleep(2)
    return False


class Watcher(threading.Thread):
    """Waits on one mailbox's Inbox. When it changes, the Inbox is copied over this same connection (already signed
    in, the Inbox open), which saves seconds; the copy runs on the worker's loop while this thread waits for it."""

    def __init__(self, account_id: uuid.UUID, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__(name=f"mail-watch-{account_id}", daemon=True)
        self.account_id = account_id
        self.loop = loop
        self.stopping = threading.Event()

    def stop(self) -> None:
        self.stopping.set()

    def _on_loop[T](self, coro: Coroutine[Any, Any, T], timeout: float) -> T:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout=timeout)

    def run(self) -> None:
        failures = 0
        while not self.stopping.is_set():
            try:
                creds = self._on_loop(_credentials(self.account_id), 60)
                if creds is None:
                    return  # the mailbox was removed from the ERP
                mailbox = transport.connect(*creds)
                try:
                    # Connected: anything that arrived while we weren't watching comes in now.
                    self._on_loop(sync_inbox(self.account_id, mailbox), 300)
                    failures = 0
                    while not self.stopping.is_set():
                        if mailbox.wait_for_change(INBOX, WAIT_SECONDS) and not self.stopping.is_set():
                            self._on_loop(sync_inbox(self.account_id, mailbox), 300)
                finally:
                    mailbox.close()
            except Exception as exc:  # the server went away, a changed password, ...: wait, then try again
                failures += 1
                delay = BACKOFF_SECONDS[min(failures, len(BACKOFF_SECONDS)) - 1]
                log.info("mail.watch_retry", account=str(self.account_id), error=type(exc).__name__, seconds=delay)
                self.stopping.wait(delay)


class Watchers:
    """One watcher per connected mailbox: started when a mailbox is connected, stopped when it's removed."""

    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        self.threads: dict[uuid.UUID, Watcher] = {}

    async def reconcile(self) -> None:
        async with SessionLocal() as session:
            ids = set((await session.execute(select(MailAccount.id))).scalars())
        for account_id, thread in list(self.threads.items()):
            if account_id not in ids or not thread.is_alive():
                thread.stop()
                del self.threads[account_id]
        for account_id in ids - self.threads.keys():
            thread = Watcher(account_id, self.loop)
            self.threads[account_id] = thread
            thread.start()

    def stop(self) -> None:
        for thread in self.threads.values():
            thread.stop()


async def watch_loop(stop: asyncio.Event) -> None:
    """Worker loop: keep one watcher per connected mailbox until the worker stops."""
    watchers = Watchers(asyncio.get_running_loop())
    try:
        while not stop.is_set():
            try:
                await watchers.reconcile()
            except Exception:
                log.exception("mail.watch_reconcile_failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=RECONCILE_SECONDS)
    finally:
        watchers.stop()
