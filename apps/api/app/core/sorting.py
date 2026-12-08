"""Sorting a paginated list on the server, by a column the page's header was clicked on (`?sort=<key>&desc=true`).

Each list names the keys it can sort by and what they sort on (`Sorts`); an unknown key is a 422. Empty values come
last either way, and the list's own order breaks ties, so paging through a sorted list never skips or repeats a row.
"""

from collections.abc import Callable, Mapping
from typing import Annotated, Any

from fastapi import Query
from sqlalchemy import Select

from app.core.errors import ValidationFailed, field_error

# Columns, expressions or mapped attributes: whatever SQLAlchemy can order by.
Sorts = Mapping[str, Any]
SortParam = Annotated[str | None, Query(max_length=40, description="Column to sort by (the list's own keys)")]
DescParam = Annotated[bool, Query(description="Sort the column descending")]


def apply_sort(stmt: Select[Any], sort: str | None, desc: bool, sorts: Sorts, *, unique: Any = None) -> Select[Any]:
    """The statement ordered by the chosen column first, then by its own order, then by `unique` (the row's id) so
    equal values keep one order from page to page. No `sort`: unchanged."""
    if not sort:
        return stmt
    column = sorts.get(sort)
    if column is None:
        raise ValidationFailed(
            "Invalid sort", errors=[field_error("sort", f"Can't sort by {sort!r}; one of: {', '.join(sorts)}")]
        )
    first = column.desc().nulls_last() if desc else column.asc().nulls_last()
    own = list(stmt._order_by_clauses)
    last = [unique] if unique is not None else []
    return stmt.order_by(None).order_by(first, *own, *last)


def sort_items[T](items: list[T], sort: str | None, desc: bool, keys: Mapping[str, Callable[[T], Any]]) -> list[T]:
    """The same for a list built in Python (merged from several sources) before it is paged: by the chosen key,
    empty values last, ties in the list's own order. No `sort`: unchanged."""
    if not sort:
        return items
    get = keys.get(sort)
    if get is None:
        raise ValidationFailed(
            "Invalid sort", errors=[field_error("sort", f"Can't sort by {sort!r}; one of: {', '.join(keys)}")]
        )
    present = [i for i in items if get(i) not in (None, "")]
    empty = [i for i in items if get(i) in (None, "")]

    def key(item: T) -> Any:
        v = get(item)
        return v.lower() if isinstance(v, str) else v

    return sorted(present, key=key, reverse=desc) + empty
