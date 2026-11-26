"""Talking to the mail server. Blocking (imaplib / smtplib underneath): callers run it in a thread.

`ImapMailbox` and `smtp_send` are the real thing (Namecheap Private Email by default, see core/config.py);
`FakeServer` is an in-memory stand-in for tests and browser tests (ERP_MAIL_BACKEND=fake).
"""

import contextlib
import re
import smtplib
import ssl
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import format_datetime, make_msgid
from typing import Protocol

from imap_tools import MailBox
from imap_tools.errors import MailboxLoginError

from app.core.config import get_settings

SEEN, FLAGGED, ANSWERED, DELETED, DRAFT = "\\Seen", "\\Flagged", "\\Answered", "\\Deleted", "\\Draft"

ROLE_FLAGS = {
    "\\sent": "sent",
    "\\drafts": "drafts",
    "\\trash": "trash",
    "\\junk": "junk",
    "\\archive": "archive",
    "\\all": None,
}
ROLE_NAMES = {
    "inbox": "inbox",
    "sent": "sent",
    "sent items": "sent",
    "sent messages": "sent",
    "sent mail": "sent",
    "drafts": "drafts",
    "draft": "drafts",
    "trash": "trash",
    "deleted items": "trash",
    "deleted messages": "trash",
    "bin": "trash",
    "junk": "junk",
    "spam": "junk",
    "junk e-mail": "junk",
    "bulk mail": "junk",
    "archive": "archive",
    "archives": "archive",
}


class LoginFailed(Exception):
    """The mail server refused the address or password."""


class MailServerError(Exception):
    """The mail server couldn't be reached or answered with an error."""


@dataclass
class Folder:
    path: str
    name: str
    role: str | None
    selectable: bool = True


@dataclass
class Fetched:
    uid: int
    flags: set[str]
    raw: bytes


def folder_role(path: str, delim: str | None, flags: Iterable[str]) -> str | None:
    for f in flags:
        role = ROLE_FLAGS.get(f.lower())
        if role:
            return role
    leaf = path.split(delim)[-1] if delim else path
    if path.upper() == "INBOX":
        return "inbox"
    return ROLE_NAMES.get(leaf.strip().lower())


class Mailbox(Protocol):
    def folders(self) -> list[Folder]: ...
    def uidvalidity(self, path: str) -> int: ...
    def uids(self, path: str, criteria: str = "ALL") -> list[int]: ...
    def sizes(self, path: str, uids: list[int]) -> dict[int, int]: ...
    def fetch(self, path: str, uids: list[int]) -> list[Fetched]: ...
    def set_flag(self, path: str, uids: list[int], flag: str, value: bool) -> None: ...
    def move(self, path: str, uids: list[int], destination: str) -> None: ...
    def delete(self, path: str, uids: list[int]) -> None: ...
    def append(self, path: str, raw: bytes, flags: Iterable[str]) -> None: ...
    def wait_for_change(self, path: str, timeout: float) -> bool: ...
    def close(self) -> None: ...


# ---- the real server -------------------------------------------------------------------------------


class ImapMailbox:
    def __init__(self, username: str, password: str) -> None:
        s = get_settings()
        try:
            self.box = MailBox(
                s.mail_imap_host,
                s.mail_imap_port,
                timeout=s.mail_timeout_seconds,
                ssl_context=ssl.create_default_context(),
            ).login(username, password, initial_folder=None)
        except MailboxLoginError as exc:
            raise LoginFailed("The mail server refused this address or password") from exc
        except (OSError, ssl.SSLError) as exc:
            raise MailServerError(f"Couldn't reach the mail server: {exc}") from exc
        self._selected: str | None = None

    def _select(self, path: str) -> None:
        if self._selected != path:
            self.box.folder.set(path)
            self._selected = path

    def folders(self) -> list[Folder]:
        out = []
        for f in self.box.folder.list():
            flags = {x.lower() for x in f.flags}
            name = f.name.split(f.delim)[-1] if f.delim else f.name
            out.append(
                Folder(
                    path=f.name,
                    name="Inbox" if f.name.upper() == "INBOX" else name,
                    role=folder_role(f.name, f.delim, f.flags),
                    selectable="\\noselect" not in flags and "\\nonexistent" not in flags,
                )
            )
        return out

    def uidvalidity(self, path: str) -> int:
        return int(self.box.folder.status(path, ["UIDVALIDITY"])["UIDVALIDITY"])

    def uids(self, path: str, criteria: str = "ALL") -> list[int]:
        self._select(path)
        return sorted(int(u) for u in self.box.uids(criteria))

    def sizes(self, path: str, uids: list[int]) -> dict[int, int]:
        """Each message's size in bytes, without downloading it."""
        self._select(path)
        out: dict[int, int] = {}
        for i in range(0, len(uids), 200):
            chunk = ",".join(str(u) for u in uids[i : i + 200])
            status, data = self.box.client.uid("FETCH", chunk, "(RFC822.SIZE)")
            if status != "OK":
                raise MailServerError(f"The mail server didn't give message sizes: {status}")
            for line in data:
                text = line if isinstance(line, bytes) else line[0] if isinstance(line, tuple) else b""
                uid, size = re.search(rb"UID (\d+)", text), re.search(rb"RFC822\.SIZE (\d+)", text)
                if uid and size:
                    out[int(uid.group(1))] = int(size.group(1))
        return out

    def fetch(self, path: str, uids: list[int]) -> list[Fetched]:
        if not uids:
            return []
        self._select(path)
        return [
            Fetched(uid=int(m.uid or 0), flags=set(m.flags), raw=m.obj.as_bytes())
            for m in self.box.fetch(uid_list=[str(u) for u in uids], mark_seen=False, bulk=True)
        ]

    def set_flag(self, path: str, uids: list[int], flag: str, value: bool) -> None:
        self._select(path)
        self.box.flag([str(u) for u in uids], flag, value)

    def move(self, path: str, uids: list[int], destination: str) -> None:
        self._select(path)
        self.box.move([str(u) for u in uids], destination)

    def delete(self, path: str, uids: list[int]) -> None:
        self._select(path)
        self.box.delete([str(u) for u in uids])

    def append(self, path: str, raw: bytes, flags: Iterable[str]) -> None:
        self.box.append(raw, path, dt=datetime.now(UTC), flag_set=list(flags))

    def wait_for_change(self, path: str, timeout: float) -> bool:
        """IMAP IDLE: wait until the server says this folder changed (new mail, flags, removals), or the timeout."""
        self._select(path)
        try:
            return bool(self.box.idle.wait(timeout=timeout))
        except (OSError, ssl.SSLError) as exc:
            raise MailServerError(f"Lost the mail server: {exc}") from exc

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self.box.logout()


def smtp_send(username: str, password: str, message: EmailMessage, recipients: list[str]) -> None:
    s = get_settings()
    try:
        with smtplib.SMTP_SSL(
            s.mail_smtp_host, s.mail_smtp_port, timeout=s.mail_timeout_seconds, context=ssl.create_default_context()
        ) as smtp:
            smtp.login(username, password)
            smtp.send_message(message, to_addrs=recipients)
    except smtplib.SMTPAuthenticationError as exc:
        raise LoginFailed("The mail server refused this address or password for sending") from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise MailServerError(f"The mail server refused the recipients: {', '.join(exc.recipients)}") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise MailServerError(f"Couldn't send: {exc}") from exc


def smtp_check(username: str, password: str) -> None:
    s = get_settings()
    try:
        with smtplib.SMTP_SSL(
            s.mail_smtp_host, s.mail_smtp_port, timeout=s.mail_timeout_seconds, context=ssl.create_default_context()
        ) as smtp:
            smtp.login(username, password)
    except smtplib.SMTPAuthenticationError as exc:
        raise LoginFailed("The mail server refused this address or password for sending") from exc
    except (smtplib.SMTPException, OSError) as exc:
        raise MailServerError(f"Couldn't reach the mail server for sending: {exc}") from exc


# ---- an in-memory server for tests -----------------------------------------------------------------


@dataclass
class _FakeFolder:
    role: str | None
    uidvalidity: int = 1
    next_uid: int = 1
    messages: dict[int, tuple[set[str], bytes]] = field(default_factory=dict)


@dataclass
class _FakeUser:
    password: str
    folders: dict[str, _FakeFolder]


def sample_message(to: str, subject: str, body: str, sender: str = "Chonryong Team <team@chonryong.com>") -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = format_datetime(datetime.now(UTC))
    msg["Message-ID"] = make_msgid(domain="chonryong.com")
    msg.set_content(body)
    msg.add_alternative(f"<p>{body}</p>", subtype="html")
    return msg.as_bytes()


class FakeServer:
    """One process's pretend mail server. Any address can sign in on first use, except with the password
    "wrong-password"; its inbox starts with a welcome message. Mail sent to an address it knows lands in that inbox."""

    def __init__(self) -> None:
        self.users: dict[str, _FakeUser] = {}
        self.sent: list[tuple[str, list[str], bytes]] = []
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)  # any mailbox changed: for wait_for_change
        self.version = 0

    def reset(self) -> None:
        with self.lock:
            self.users.clear()
            self.sent.clear()

    def user(self, username: str, password: str | None = None) -> _FakeUser:
        with self.lock:
            if password == "wrong-password":
                raise LoginFailed("The mail server refused this address or password")
            u = self.users.get(username.lower())
            if u is None:
                if password is None:
                    raise KeyError(username)
                u = _FakeUser(
                    password=password,
                    folders={
                        "INBOX": _FakeFolder("inbox"),
                        "Sent": _FakeFolder("sent"),
                        "Drafts": _FakeFolder("drafts"),
                        "Trash": _FakeFolder("trash"),
                        "Spam": _FakeFolder("junk"),
                        "Archive": _FakeFolder("archive"),
                    },
                )
                self.users[username.lower()] = u
                self._add(
                    u.folders["INBOX"],
                    sample_message(username, "Welcome to your mailbox", "Mail now works in the ERP."),
                    set(),
                )
            elif password is not None and u.password != password:
                raise LoginFailed("The mail server refused this address or password")
            return u

    @staticmethod
    def _add(folder: _FakeFolder, raw: bytes, flags: set[str]) -> int:
        """With FAKE.lock held."""
        uid = folder.next_uid
        folder.next_uid += 1
        folder.messages[uid] = (set(flags), raw)
        FAKE.version += 1
        FAKE.changed.notify_all()
        return uid

    def deliver(self, username: str, raw: bytes, folder: str = "INBOX", flags: Iterable[str] = ()) -> int:
        u = self.user(username)
        with self.lock:
            return self._add(u.folders[folder], raw, set(flags))

    def send(self, username: str, password: str, message: EmailMessage, recipients: list[str]) -> None:
        self.user(username, password)
        copy = BytesParser(policy=policy.default).parsebytes(message.as_bytes())
        del copy["Bcc"]  # as SMTP does: Bcc recipients get the mail, nobody sees them listed
        raw = copy.as_bytes()
        self.sent.append((username, recipients, raw))
        for r in recipients:
            if r.lower() in self.users:
                self.deliver(r, raw)


FAKE = FakeServer()


class FakeMailbox:
    def __init__(self, username: str, password: str) -> None:
        self.u = FAKE.user(username, password)

    def _folder(self, path: str) -> _FakeFolder:
        try:
            return self.u.folders[path]
        except KeyError:
            raise MailServerError(f"No folder {path}") from None

    def folders(self) -> list[Folder]:
        return [Folder(path=p, name="Inbox" if p == "INBOX" else p, role=f.role) for p, f in self.u.folders.items()]

    def uidvalidity(self, path: str) -> int:
        return self._folder(path).uidvalidity

    def uids(self, path: str, criteria: str = "ALL") -> list[int]:
        msgs = self._folder(path).messages
        if criteria == "UNSEEN":
            return sorted(u for u, (f, _) in msgs.items() if SEEN not in f)
        if criteria == "FLAGGED":
            return sorted(u for u, (f, _) in msgs.items() if FLAGGED in f)
        return sorted(msgs)

    def sizes(self, path: str, uids: list[int]) -> dict[int, int]:
        msgs = self._folder(path).messages
        return {u: len(msgs[u][1]) for u in uids if u in msgs}

    def fetch(self, path: str, uids: list[int]) -> list[Fetched]:
        msgs = self._folder(path).messages
        return [Fetched(uid=u, flags=set(msgs[u][0]), raw=msgs[u][1]) for u in uids if u in msgs]

    def set_flag(self, path: str, uids: list[int], flag: str, value: bool) -> None:
        for u in uids:
            flags = self._folder(path).messages[u][0]
            (flags.add if value else flags.discard)(flag)

    def move(self, path: str, uids: list[int], destination: str) -> None:
        source, target = self._folder(path), self._folder(destination)
        with FAKE.lock:
            for u in uids:
                flags, raw = source.messages.pop(u)
                FakeServer._add(target, raw, flags)

    def delete(self, path: str, uids: list[int]) -> None:
        for u in uids:
            self._folder(path).messages.pop(u, None)

    def append(self, path: str, raw: bytes, flags: Iterable[str]) -> None:
        with FAKE.lock:
            FakeServer._add(self._folder(path), raw, set(flags))

    def wait_for_change(self, path: str, timeout: float) -> bool:
        with FAKE.changed:
            start = FAKE.version
            return FAKE.changed.wait_for(lambda: FAKE.version != start, timeout)

    def close(self) -> None:
        pass


# ---- choosing one ----------------------------------------------------------------------------------


def connect(username: str, password: str) -> Mailbox:
    if get_settings().mail_backend == "fake":
        return FakeMailbox(username, password)
    return ImapMailbox(username, password)


def send(username: str, password: str, message: EmailMessage, recipients: list[str]) -> None:
    if get_settings().mail_backend == "fake":
        FAKE.send(username, password, message, recipients)
    else:
        smtp_send(username, password, message, recipients)


def check(username: str, password: str) -> None:
    """Both halves work: reading (IMAP) and sending (SMTP)."""
    mailbox = connect(username, password)
    mailbox.close()
    if get_settings().mail_backend != "fake":
        smtp_check(username, password)
