"""Rich text from the web app's editor (HTML), cleaned before it is stored.

The editor sends a small set of formatting; anything else (scripts, styles, event handlers, unknown tags, javascript:
links) is removed here, so the HTML can be shown to other people as it is. Plain text, such as an older report or an
API client, is turned into paragraphs.
"""

import html
import re

import nh3

TAGS = {"p", "br", "strong", "em", "u", "s", "code", "pre", "blockquote", "ul", "ol", "li", "h3", "h4", "a", "hr"}
ATTRIBUTES = {"a": {"href"}}
SCHEMES = {"http", "https", "mailto"}

_TAG = re.compile(r"<[a-zA-Z/][^>]*>")


def is_html(value: str) -> bool:
    return bool(_TAG.search(value))


def clean(value: str) -> str:
    """Safe HTML to store: the editor's formatting only, links opening without access to this page."""
    value = value.strip()
    if not value:
        return ""
    if not is_html(value):
        paragraphs = [p for p in re.split(r"\n\s*\n", value) if p.strip()]
        return "".join(f"<p>{html.escape(p.strip()).replace(chr(10), '<br>')}</p>" for p in paragraphs)
    cleaned = nh3.clean(
        value,
        tags=TAGS,
        attributes=ATTRIBUTES,
        url_schemes=SCHEMES,
        link_rel="noopener noreferrer nofollow",
    )
    return cleaned if text_of(cleaned) else ""


INLINE_TAGS = {"strong", "em", "u", "s", "code", "a"}


def clean_inline(value: str, limit: int) -> str:
    """One line of rich text, such as a plan item: text formatting and links only, no paragraphs or lists. Empty
    when there are no words. Longer than `limit`: the plain words, cut to fit (a tag is never cut in half)."""
    value = value.strip()
    if not value:
        return ""
    if not is_html(value):
        return _escaped_within(value, limit)
    cleaned = nh3.clean(
        value,
        tags=INLINE_TAGS,
        attributes=ATTRIBUTES,
        url_schemes=SCHEMES,
        link_rel="noopener noreferrer nofollow",
    ).strip()
    if not text_of(cleaned):
        return ""
    return cleaned if len(cleaned) <= limit else _escaped_within(text_of(cleaned), limit)


def _escaped_within(text: str, limit: int) -> str:
    """Plain text, escaped for HTML, cut so the escaped form fits in `limit` characters."""
    while len(html.escape(text)) > limit:
        text = text[: max(0, len(text) - max(1, len(html.escape(text)) - limit))]
    return html.escape(text)


def text_of(value: str) -> str:
    """The words without the formatting: to tell an empty editor ("<p></p>") from a real answer."""
    text = nh3.clean(value, tags=set()) if is_html(value) else value
    return html.unescape(text).replace("\xa0", " ").strip()
