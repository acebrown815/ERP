"""Rich text from the web app's editor (HTML), cleaned before it is stored.

The editor sends a small set of formatting; anything else (scripts, styles, event handlers, unknown tags, javascript:
links) is removed here, so the HTML can be shown to other people as it is. Plain text, such as an older report or an
API client, is turned into paragraphs.
"""

import html
import re
from html.parser import HTMLParser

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


class _Outline(HTMLParser):
    BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "blockquote", "hr", "ul", "ol"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.current = ""
        self.depth = 0  # list nesting
        self.heading = False

    def _has_words(self) -> bool:
        return bool(self.current.strip(" \t\xa0-#"))

    def _end_line(self) -> None:
        indent = self.current[: len(self.current) - len(self.current.lstrip(" "))]
        text = indent + re.sub(r"[ \t\xa0]+", " ", self.current.lstrip(" ")).rstrip()
        if text.strip(" -#"):
            self.lines.append(text)
        self.current = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("ul", "ol"):
            self._end_line()
            self.depth += 1
        elif tag == "li":
            self._end_line()
            self.current = "  " * max(self.depth - 1, 0) + "- "
        elif tag == "br":
            if self._has_words():
                self._end_line()
                self.current = "## " if self.heading else ""
        elif tag in self.BLOCKS:
            # A paragraph opening a list item keeps the item's "- ".
            if self._has_words():
                self._end_line()
            if tag[0] == "h" and tag[1:].isdigit():
                self.heading = True
                if "## " not in self.current:
                    self.current += "## "

    def handle_endtag(self, tag: str) -> None:
        if tag in ("ul", "ol"):
            self._end_line()
            self.depth = max(self.depth - 1, 0)
        elif tag == "li" or tag in self.BLOCKS:
            self._end_line()
            self.heading = False

    def handle_data(self, data: str) -> None:
        self.current += data.replace("\n", " ")


def outline_of(value: str) -> str:
    """The text with its shape kept: one line per paragraph, line break or list item, headings marked "## " and list
    items "- " (indented when nested). So a reader (or AI) still sees which lines sit under which heading."""
    if not is_html(value):
        return value.strip()
    parser = _Outline()
    parser.feed(value)
    parser.close()
    parser._end_line()
    return "\n".join(line for line in parser.lines if line.strip("#- "))
