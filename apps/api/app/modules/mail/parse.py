"""Turning a raw email (RFC 5322 bytes) into what the ERP stores and shows.

Incoming HTML is untrusted: it is cleaned here (no scripts, event handlers, forms, frames or javascript: links) and
the web app shows it in a sandboxed frame that also blocks scripts and, until the reader allows it, remote images.
"""

import base64
import html
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage, Message
from email.parser import BytesParser
from email.utils import getaddresses
from typing import Any

import nh3

MAX_TEXT = 200_000
MAX_HTML = 1_000_000
MAX_INLINE_IMAGE = 1_000_000  # inline (cid:) images up to this size are embedded in the HTML

_TAGS = set(nh3.ALLOWED_TAGS) | {"style", "font", "center", "big"}
_ATTRS: dict[str, set[str]] = {
    "*": {"style", "class", "align", "valign", "width", "height", "bgcolor", "color", "dir", "title", "border"},
    "a": {"href", "name"},
    "img": {"src", "alt"},
    "font": {"face", "size"},
    "table": {"cellpadding", "cellspacing"},
    "td": {"colspan", "rowspan", "nowrap"},
    "th": {"colspan", "rowspan", "nowrap"},
    "ol": {"start", "type"},
}
_SCHEMES = {"http", "https", "mailto", "tel", "data", "cid"}


@dataclass
class Address:
    name: str
    email: str

    def as_dict(self) -> dict[str, str]:
        return {"name": self.name, "email": self.email}


@dataclass
class Parsed:
    message_id: str | None
    in_reply_to: str | None
    references: str | None
    subject: str
    sender: Address | None
    to: list[Address]
    cc: list[Address]
    bcc: list[Address]  # only in your own copies: Sent and Drafts
    reply_to: list[Address]
    sent_at: datetime | None
    text: str
    html: str  # cleaned
    snippet: str
    attachments: list[dict[str, Any]] = field(default_factory=list)  # index, filename, content_type, size, inline

    @property
    def thread_key(self) -> str:
        """The first message of the conversation, as far as the headers tell."""
        refs = (self.references or "").split()
        return (
            (refs[0] if refs else None)
            or self.in_reply_to
            or self.message_id
            or f"subject:{_base_subject(self.subject)}"
        )


def _base_subject(subject: str) -> str:
    return re.sub(r"^((re|fw|fwd|aw|tr)\s*:\s*)+", "", subject.strip(), flags=re.I).lower()


def clean_html(raw: str) -> str:
    return nh3.clean(
        raw,
        tags=_TAGS,
        clean_content_tags={"script", "title", "noscript", "template", "iframe", "object", "embed", "svg", "math"},
        attributes=_ATTRS,
        url_schemes=_SCHEMES,
        link_rel="noopener noreferrer nofollow",
        strip_comments=True,
    )


def html_to_text(raw: str) -> str:
    stripped = nh3.clean(raw, tags=set(), clean_content_tags={"script", "style", "title", "head"})
    return re.sub(r"\s+", " ", html.unescape(stripped)).strip()


def _addresses(msg: Message, header: str) -> list[Address]:
    try:
        values = msg.get_all(header) or []
        return [Address(name=n.strip(), email=a.strip()) for n, a in getaddresses([str(v) for v in values]) if a]
    except Exception:  # a malformed header shouldn't lose the message
        return []


def _header(msg: Message, name: str) -> str | None:
    try:
        value = msg.get(name)
    except Exception:
        return None
    return " ".join(str(value).split())[:998] if value else None


def _content(part: Message) -> str:
    try:
        content = part.get_content()  # type: ignore[attr-defined]
        if isinstance(content, str):
            return content
    except Exception:
        pass
    payload = part.get_payload(decode=True)
    if isinstance(payload, bytes):
        return payload.decode(part.get_content_charset() or "utf-8", errors="replace")
    return ""


def _date(msg: Message) -> datetime | None:
    try:
        header = msg.get("date")
        value = getattr(header, "datetime", None) if header else None
    except Exception:
        return None
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _parts(msg: Message) -> list[Message]:
    """Leaf parts in a stable order: attachment indexes refer to positions in this list."""
    return [p for p in msg.walk() if not p.is_multipart()]


def parse(raw: bytes) -> Parsed:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    body_html = body_text = None
    if isinstance(msg, EmailMessage):
        try:
            body_html = msg.get_body(preferencelist=("html",))
            body_text = msg.get_body(preferencelist=("plain",))
        except Exception:
            body_html = body_text = None
    html_raw = _content(body_html) if body_html is not None else ""
    text = _content(body_text) if body_text is not None else ""

    attachments: list[dict[str, Any]] = []
    for index, part in enumerate(_parts(msg)):
        if part is body_html or part is body_text:
            continue
        filename = part.get_filename()
        disposition = part.get_content_disposition()
        content_id = (part.get("content-id") or "").strip().strip("<>")
        is_image = part.get_content_maintype() == "image"
        if not (filename or disposition == "attachment" or (content_id and is_image)):
            continue
        decoded = part.get_payload(decode=True)
        payload = decoded if isinstance(decoded, bytes) else b""
        inline = bool(content_id) and is_image and disposition != "attachment"
        if inline and html_raw and len(payload) <= MAX_INLINE_IMAGE and f"cid:{content_id}" in html_raw:
            uri = f"data:{part.get_content_type()};base64,{base64.b64encode(payload).decode()}"
            html_raw = html_raw.replace(f"cid:{content_id}", uri)
        attachments.append(
            {
                "index": index,
                "filename": (filename or f"attachment-{index}")[:255],
                "content_type": part.get_content_type(),
                "size": len(payload),
                "inline": inline,
            }
        )

    cleaned = clean_html(html_raw)[:MAX_HTML] if html_raw else ""
    if not text and html_raw:
        text = html_to_text(html_raw)
    text = text[:MAX_TEXT]
    senders = _addresses(msg, "from")
    return Parsed(
        message_id=_header(msg, "message-id"),
        in_reply_to=_header(msg, "in-reply-to"),
        references=_header(msg, "references"),
        subject=(_header(msg, "subject") or "")[:998],
        sender=senders[0] if senders else None,
        to=_addresses(msg, "to"),
        cc=_addresses(msg, "cc"),
        bcc=_addresses(msg, "bcc"),
        reply_to=_addresses(msg, "reply-to"),
        sent_at=_date(msg),
        text=text,
        html=cleaned,
        snippet=" ".join(text.split())[:200],
        attachments=attachments,
    )


def attachment(raw: bytes, index: int) -> tuple[str, str, bytes] | None:
    """(filename, content type, content) of the part at `index`, as listed by parse()."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    parts = _parts(msg)
    if not 0 <= index < len(parts):
        return None
    part = parts[index]
    payload = part.get_payload(decode=True)
    if not isinstance(payload, bytes):
        return None
    return part.get_filename() or f"attachment-{index}", part.get_content_type(), payload
