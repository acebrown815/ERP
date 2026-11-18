"""Public facade of the compensation (salary formulas) module."""

from app.modules.compensation.engine import FormulaDefinition, Result, calculate
from app.modules.compensation.service import (
    create_assignment,
    default_formula,
    has_assignments,
    list_assignments,
    lock_versions,
    register_closed_through,
    resolve,
    seed,
)

__all__ = [
    "FormulaDefinition",
    "Result",
    "calculate",
    "create_assignment",
    "default_formula",
    "has_assignments",
    "list_assignments",
    "lock_versions",
    "register_closed_through",
    "resolve",
    "seed",
]
