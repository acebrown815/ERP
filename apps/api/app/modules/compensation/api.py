"""Public facade of the compensation (salary formulas) module."""

from app.modules.compensation.engine import Component, FormulaDefinition, Result, calculate
from app.modules.compensation.service import (
    create_assignment,
    default_formula,
    get_formula,
    has_assignments,
    list_assignments,
    lock_versions,
    register_closed_through,
    resolve,
    resolve_formulas,
    seed,
)

__all__ = [
    "Component",
    "FormulaDefinition",
    "Result",
    "calculate",
    "create_assignment",
    "default_formula",
    "get_formula",
    "has_assignments",
    "list_assignments",
    "lock_versions",
    "register_closed_through",
    "resolve",
    "resolve_formulas",
    "seed",
]
