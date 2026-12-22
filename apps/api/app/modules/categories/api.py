"""Public facade of the categories module, used by every module that classifies records."""

from app.modules.categories.groups import GROUPS
from app.modules.categories.service import (
    by_system_key,
    canonical_id,
    find,
    flagged_ids,
    get,
    list_categories,
    seed,
    set_config_default,
    validate_choice,
)
from app.modules.categories.sorting import name_sql

__all__ = [
    "GROUPS",
    "by_system_key",
    "canonical_id",
    "find",
    "flagged_ids",
    "get",
    "list_categories",
    "name_sql",
    "seed",
    "set_config_default",
    "validate_choice",
]
