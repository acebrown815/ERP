"""The public website's contact form: each inquiry goes to ERP_CONTACT_EMAIL (contact@chonryong.com).

It uses the notification sender's mailbox (Settings -> Notifications), so it needs no mailbox of its own: From is
that sender, Reply-To is the visitor, and replying in any mail app answers them. With ERP_CONTACT_DELIVERY=inbox
(the default) it's put straight into that mailbox's Inbox over IMAP, since contact@ is an alias of the same mailbox
and mail from a mailbox to itself may never reach the Inbox; with "email" it's sent over SMTP.
Nothing is stored in the ERP. Without a working sender the form says so and offers the visitor's own email app instead.
"""

import asyncio
import html
from dataclasses import dataclass
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, make_msgid

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import ServiceUnavailable
from app.modules.mail import alerts, transport

log = structlog.get_logger()

UNAVAILABLE = "We couldn't send your message right now."


@dataclass(frozen=True)
class Inquiry:
    name: str
    email: str
    service: str
    budget: str
    message: str


def _one_line(value: str) -> str:
    """Header-safe: no line breaks, so a visitor can't add headers through the subject or name."""
    return " ".join(value.split())


def message(s: alerts.Sender, to: str, inquiry: Inquiry, *, ip: str | None) -> EmailMessage:
    name, service = _one_line(inquiry.name), _one_line(inquiry.service)
    budget = _one_line(inquiry.budget) or "Not specified"
    msg = EmailMessage()
    # The visitor's own address can't be From: the mail server only sends as our addresses, and theirs would fail
    # SPF/DKIM/DMARC at the receiving end. So From shows their name, and Reply-To is their address.
    msg["From"] = formataddr((f"{name} via website", s.from_address))
    msg["To"] = to
    msg["Reply-To"] = formataddr((name, inquiry.email))
    subject = "Partnership inquiry" if service.startswith("Partnership") else f"Project inquiry: {service}"
    msg["Subject"] = f"{subject} from {name}"
    msg["Date"] = format_datetime(datetime.now(UTC))
    msg["Message-ID"] = make_msgid(domain=s.from_address.split("@", 1)[1])

    fields = [("Name", name), ("Email", inquiry.email), ("Service", service), ("Budget", budget)]
    footer = f"Sent from the contact form on the website. Reply to this email to answer them at {inquiry.email}."
    if ip:
        footer += f" Visitor IP: {ip}."
    text = "\n".join(f"{k}: {v}" for k, v in fields)
    msg.set_content(f"{text}\n\nProject details:\n{inquiry.message}\n\n--\n{footer}\n")
    label = "padding:4px 16px 4px 0;color:#6b7280"
    rows = "".join(f'<tr><td style="{label}">{k}</td><td>{html.escape(v)}</td></tr>' for k, v in fields)
    body = html.escape(inquiry.message)
    msg.add_alternative(
        '<div style="font-family:system-ui,-apple-system,Segoe UI,sans-serif;font-size:14px;color:#111827;'
        f'max-width:600px"><table style="border-collapse:collapse">{rows}</table>'
        '<div style="margin-top:16px;font-weight:600">Project details</div>'
        f'<div style="margin-top:4px;white-space:pre-line">{body}</div>'
        f'<p style="margin-top:24px;font-size:12px;color:#6b7280">{html.escape(footer)}</p></div>',
        subtype="html",
    )
    return msg


def _put_in_inbox(username: str, password: str, msg: EmailMessage) -> None:
    """Blocking: the message straight into the mailbox's Inbox, unread, as if it had been delivered."""
    mailbox = transport.connect(username, password)
    try:
        mailbox.append("INBOX", msg.as_bytes(policy=policy.SMTP), ())  # IMAP wants CRLF line endings
    finally:
        mailbox.close()


async def send(session: AsyncSession, inquiry: Inquiry, *, ip: str | None) -> None:
    """Delivers the inquiry (ERP_CONTACT_DELIVERY); ServiceUnavailable when there's no sender or the server fails."""
    s = await alerts.sender(session)
    if s is None:
        log.warning("contact_form_no_sender")
        raise ServiceUnavailable(UNAVAILABLE)
    settings = get_settings()
    to, how = settings.contact_email, settings.contact_delivery
    msg = message(s, to, inquiry, ip=ip)
    try:
        if how == "inbox":
            await asyncio.to_thread(_put_in_inbox, s.username, s.password, msg)
        else:
            await asyncio.to_thread(transport.send, s.username, s.password, msg, [to])
    except Exception as exc:  # login refused, server down, an IMAP or SMTP error: the visitor gets the fallback
        log.error("contact_form_send_failed", delivery=how, error=f"{exc.__class__.__name__}: {exc}")
        raise ServiceUnavailable(UNAVAILABLE) from exc
    log.info("contact_form_sent", delivery=how, to=to, mailbox=s.username)
