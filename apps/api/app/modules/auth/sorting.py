"""User names for other modules' list sorting (core/sorting.py)."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.sql.elements import ColumnElement

from app.modules.auth.models import User


def user_name_sql(user_id: Any) -> ColumnElement[Any]:
    """The lowercased name of the user `user_id` points at, as a column to order by."""
    return select(func.lower(User.full_name)).where(User.id == user_id).scalar_subquery()
