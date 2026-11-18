"""Matching names of companies and people as people write them: "Acme Logistics LLC", "acme logistics", "ACME".

Used to tell whether a client named in a weekly report or on a bid is a customer in the app. Deliberately strict: a
name matches when, after dropping case, punctuation and company suffixes, it is the same, or one is the other with
words added ("Acme" and "Acme Logistics"), and the shorter one is long enough not to match by chance.
"""

import re

SUFFIXES = {"inc", "llc", "ltd", "limited", "co", "corp", "corporation", "company", "gmbh", "plc", "pty", "sa", "bv"}
MIN_LENGTH = 4  # shorter names ("AB", "Joe") only match exactly


def key(name: str) -> str:
    words = re.sub(r"[^\w]+", " ", name.lower()).split()
    while len(words) > 1 and words[-1] in SUFFIXES:
        words.pop()
    return " ".join(words)


def same(a: str, b: str) -> bool:
    ka, kb = key(a), key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    short, long = sorted((ka, kb), key=len)
    return len(short) >= MIN_LENGTH and re.search(rf"(^| ){re.escape(short)}( |$)", long) is not None


def named_in(text: str, name: str, min_length: int = MIN_LENGTH) -> bool:
    """Whether `text` names `name` as whole words (case-insensitive). Short names don't count by default: too many
    false hits. Names a person gave on purpose (a project's other names, like "EDF") can pass a lower `min_length`."""
    k = key(name)
    if len(k) < min_length:
        return False
    pattern = r"\W+".join(re.escape(w) for w in k.split())
    return re.search(rf"(?<!\w){pattern}(?!\w)", text, re.IGNORECASE) is not None


def quote_around(text: str, name: str, width: int = 160) -> str:
    """The sentence-ish stretch of `text` around `name`, for showing why it counted."""
    k = key(name)
    pattern = r"\W+".join(re.escape(w) for w in k.split())
    m = re.search(rf"(?<!\w){pattern}(?!\w)", text, re.IGNORECASE)
    if not m:
        return ""
    start = max(0, m.start() - width // 2)
    end = min(len(text), m.end() + width // 2)
    return ("…" if start else "") + text[start:end].strip() + ("…" if end < len(text) else "")
