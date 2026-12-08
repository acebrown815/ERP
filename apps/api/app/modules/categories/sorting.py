"""Category names for other modules' list sorting (core/sorting.py)."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.sql.elements import ColumnElement

from app.modules.categories.models import Category


def name_sql(category_id: Any) -> ColumnElement[Any]:
    """The lowercased name of the category `category_id` points at, as a column to order by."""
    return select(func.lower(Category.name)).where(Category.id == category_id).scalar_subquery()
