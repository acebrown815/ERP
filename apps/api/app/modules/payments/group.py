"""Payments a department manager records for their group (docs/department-managers-plan.md): the finance form, but
only for payments about the people in the departments they manage. An admin runs the company's payments; a manager
runs their group's.

Everyone a payment is about must be in the group: the employees a receipt or expense is split between, the employee
an expense is tagged to, the employee a salary payment goes to, and the manager of the project whose hire is paid.
A manager's own salary is paid by finance.
"""

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, ValidationFailed, field_error
from app.modules.attribution import api as attribution
from app.modules.auth.api import CurrentUser
from app.modules.categories import api as categories
from app.modules.employees import api as employees
from app.modules.payments.models import PaymentEntry
from app.modules.projects import api as projects
from app.modules.rbac.api import Scope

HIRE_RULE = "P4"


def for_group(user: CurrentUser, permission: str = "payments.create") -> bool:
    """Granted for a group: a department manager, without a role that grants it for everyone."""
    return user.scope_for(permission) == Scope.DEPARTMENT


async def group_of(session: AsyncSession, user: CurrentUser) -> tuple[Any, set[uuid.UUID]]:
    """(the manager's employee record, everyone in their group including them)."""
    own = await employees.for_user(session, user.id)
    if own is None:
        raise NotFound("Your user is not linked to an employee record")
    return own, {own.id} | await employees.team_ids(session, own.id)


async def involved(session: AsyncSession, pe: PaymentEntry) -> set[uuid.UUID]:
    """The employees a payment is about."""
    ids = {a.employee_id for a in await attribution.for_payment(session, pe.id)}
    if pe.employee_id:
        ids.add(pe.employee_id)
    if pe.party_id:
        payee = await employees.by_party(session, pe.party_id)
        if payee is not None and not payee.is_hired_manager:
            ids.add(payee.id)
    if pe.direction == "pay" and pe.project_id and await _rule(session, pe) == HIRE_RULE:
        project = await projects.get(session, pe.project_id)
        if project.manager_employee_id:
            ids.add(project.manager_employee_id)
    return ids


async def ensure_in_group(session: AsyncSession, user: CurrentUser, pe: PaymentEntry) -> None:
    """A payment outside the group looks like it doesn't exist."""
    _, group = await group_of(session, user)
    people = await involved(session, pe)
    if not people or not people <= group:
        raise NotFound("Payment entry not found")


async def check(session: AsyncSession, user: CurrentUser, pe: PaymentEntry) -> None:
    """Whether a draft is one this manager may save or submit. Raises with field errors."""
    own, group = await group_of(session, user)
    errors: list[dict[str, Any]] = []
    if pe.direction == "internal_transfer":
        errors.append(field_error("direction", "Transfers between the company's accounts are recorded by finance"))
        raise ValidationFailed("This payment can't be recorded by you", errors=errors)
    people = await involved(session, pe)
    outside = people - group
    if outside:
        names = ", ".join(sorted((await employees.names(session, list(outside))).values()))
        errors.append(field_error("allocations", f"Not in your group: {names}"))
    elif not people:
        errors.append(
            field_error(
                "allocations" if pe.direction == "receive" else "employee_id",
                "Split it between people in your group"
                if pe.direction == "receive"
                else "Tag it to someone in your group",
                "required",
            )
        )
    if pe.direction == "pay" and pe.party_id == own.party_id:
        errors.append(field_error("party_id", "Your own salary and payments to you are recorded by finance"))
    if errors:
        raise ValidationFailed("This payment can't be recorded by you", errors=errors)


async def _rule(session: AsyncSession, pe: PaymentEntry) -> str | None:
    if not pe.purpose_category_id:
        return None
    try:
        rule: str | None = (await categories.get(session, pe.purpose_category_id)).config.get("posting_rule")
    except NotFound:
        return None
    return rule
