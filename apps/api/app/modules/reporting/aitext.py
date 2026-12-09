"""What the AI reads about people: their names replaced by labels ("Person 3") on the way out, and put back in the
answer on the way in. The same rule as the weekly-report analyses (work_reports/company.py): the AI service never
gets a person's name."""

import re
import uuid
from collections.abc import Iterable
from typing import Any

_LABEL = re.compile(r"\bPerson (\d+)\b")
# "Persons 3, 5 and 6": the AI sometimes groups labels; each is put back on its own.
_GROUP = re.compile(r"\bPersons (\d+(?:, \d+)*(?:,? and \d+)?)\b")


class Masker:
    """People's names ↔ labels, for one request. Longer names are replaced first, so "Ann Lee" isn't cut to
    "Person 2 Lee" by an employee called "Ann".

    Only labels the AI was actually shown are turned back into names: one it makes up ("Person 7, the account
    owner") would otherwise name whoever happens to be Person 7, so it becomes "someone" instead."""

    def __init__(self, people: Iterable[tuple[uuid.UUID, str]]) -> None:
        self.label_of: dict[uuid.UUID, str] = {}
        self.name_of: dict[str, str] = {}
        self.id_of: dict[str, uuid.UUID] = {}
        names: dict[str, str] = {}
        for i, (pid, name) in enumerate(people, start=1):
            label = f"Person {i}"
            self.label_of[pid] = label
            self.name_of[label] = name
            self.id_of[label] = pid
            if name.strip():
                names[name.strip()] = label
        ordered = sorted(names, key=len, reverse=True)
        self._names = names
        self._pattern = (
            re.compile(r"\b(" + "|".join(re.escape(n) for n in ordered) + r")\b", re.IGNORECASE) if ordered else None
        )
        self._lower = {n.lower(): label for n, label in names.items()}
        self.shown: set[str] = set()  # labels that went out, in mask() or label()

    def label(self, person_id: uuid.UUID | None) -> str:
        label = self.label_of.get(person_id, "someone") if person_id else "someone"
        if label != "someone":
            self.shown.add(label)
        return label

    def mask(self, text: str) -> str:
        if self._pattern is None:
            return text
        masked = self._pattern.sub(lambda m: self._lower.get(m.group(0).lower(), m.group(0)), text)
        self.shown.update(m.group(0) for m in _LABEL.finditer(masked) if m.group(0) in self.name_of)
        return masked

    def unmask(self, text: str) -> str:
        text = _GROUP.sub(self._group, text)
        return _LABEL.sub(lambda m: self._name(m.group(0)), text)

    def _name(self, label: str) -> str:
        return self.name_of[label] if label in self.shown else "someone"

    def _group(self, m: re.Match[str]) -> str:
        names = [self._name(f"Person {n}") for n in re.findall(r"\d+", m.group(1))]
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]

    def unmask_all(self, value: Any) -> Any:
        """Every string in an answer (dicts and lists included) with names put back."""
        if isinstance(value, str):
            return self.unmask(value)
        if isinstance(value, list):
            return [self.unmask_all(v) for v in value]
        if isinstance(value, dict):
            return {k: self.unmask_all(v) for k, v in value.items()}
        return value


def clip(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]
