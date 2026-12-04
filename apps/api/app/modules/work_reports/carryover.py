"""Tasks carried over from week to week, counted from the plans rather than guessed by AI.

Each week's report holds a plan for the next week, and the next week's report marks each item done, partly done or not
done. An item planned again the week after (the same task, worded about the same) without having been done carries
on: a chain. A chain planned two weeks or more is a carried task: still open (in the latest plan, or not marked),
done in the end, or dropped (not done, and not planned again).

Matching is by wording: lower case, without punctuation or numbering, then either near the same text or mostly the
same words. A task reworded completely starts a new chain; that undercounts rather than links unrelated tasks.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from difflib import SequenceMatcher

from app.core import rich_text

SAME_TEXT = 0.72  # SequenceMatcher ratio
SAME_WORDS = 0.6  # share of words in common (of the shorter one's)
_NUMBERING = re.compile(r"^\s*(?:[-*•]|\(?\d+[.)]|[a-z][.)])\s+")
_PUNCT = re.compile(r"[^\w\s]")


def _norm(text: str) -> str:
    plain = _NUMBERING.sub("", rich_text.text_of(text).lower())
    return " ".join(_PUNCT.sub(" ", plain).split())


def same_task(a: str, b: str) -> bool:
    """Whether two normalised plan items are the same task, reworded a little."""
    if not a or not b:
        return False
    if a == b or SequenceMatcher(None, a, b).ratio() >= SAME_TEXT:
        return True
    wa, wb = set(a.split()), set(b.split())
    small = min(len(wa), len(wb))
    return small >= 3 and len(wa & wb) / small >= SAME_WORDS


@dataclass
class Item:
    """One plan item: planned in `week`'s report, for the week after."""

    week: date
    text: str  # as written (inline rich text)
    outcome: str | None  # done, partly, not_done; None: not marked (yet)


@dataclass
class Carried:
    text: str  # the latest wording, plain
    first_week: date  # the report it was first planned in
    last_week: date
    weeks: int  # how many weekly plans it appeared in, one after the other
    outcomes: list[str | None] = field(default_factory=list)  # each time, oldest first
    state: str = "open"  # open, done, dropped


def chains(items: Sequence[Item], latest_week: date | None = None) -> list[Carried]:
    """Every item's chain, oldest first (one-week chains included). `latest_week`: the newest report's week, whose
    plan isn't marked yet; defaults to the newest week among the items."""
    by_week: dict[date, list[Item]] = {}
    for it in items:
        by_week.setdefault(it.week, []).append(it)
    newest = latest_week or max(by_week, default=None)
    done: list[Carried] = []
    open_: list[tuple[Carried, str]] = []  # chains whose last item was in the previous week's plan, normalised
    for week in sorted(by_week):
        nxt: list[tuple[Carried, str]] = []
        taken: set[int] = set()
        for it in by_week[week]:
            norm = _norm(it.text)
            if not norm:
                continue
            match = None
            for i, (c, last) in enumerate(open_):
                # Carried on only from the week just before, and only if it wasn't done then.
                if i in taken or c.last_week != week - timedelta(days=7) or c.outcomes[-1] == "done":
                    continue
                if same_task(norm, last):
                    match = i
                    break
            if match is None:
                c = Carried(_plain(it.text), week, week, 1, [it.outcome])
            else:
                taken.add(match)
                c = open_[match][0]
                c.text, c.last_week, c.weeks = _plain(it.text), week, c.weeks + 1
                c.outcomes.append(it.outcome)
            nxt.append((c, norm))
        done += [c for i, (c, _) in enumerate(open_) if i not in taken]
        open_ = nxt
    out = done + [c for c, _ in open_]
    for c in out:
        final = c.outcomes[-1]
        if final == "done":
            c.state = "done"
        elif c.last_week == newest or final is None:
            c.state = "open"
        else:
            c.state = "dropped"
    return sorted(out, key=lambda c: (c.first_week, c.text.lower()))


def carried(items: Sequence[Item], latest_week: date | None = None) -> list[Carried]:
    """The chains planned two weeks or more, the longest first."""
    return sorted((c for c in chains(items, latest_week) if c.weeks >= 2), key=lambda c: (-c.weeks, c.first_week))


def _plain(text: str) -> str:
    return " ".join(rich_text.text_of(text).split())[:300]


OUTCOME = {"done": "done", "partly": "partly done", "not_done": "not done", None: "not marked"}


def describe(c: Carried) -> str:
    """One line for the AI: the task, since when, how often, and how it went each time."""
    went = ", ".join(OUTCOME.get(o, "not marked") for o in c.outcomes)
    state = {"open": "still open", "done": "done in the end", "dropped": "dropped (not done, not planned again)"}
    return (
        f'"{c.text}": planned {c.weeks} weeks running from the week of {c.first_week.isoformat()} '
        f"({went}); {state[c.state]}"
    )
