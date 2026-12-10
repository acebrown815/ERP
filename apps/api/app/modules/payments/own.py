"""Payments with the Own records scope: what an employee records for themselves. With `payments.create` they record
the money they received from customers on their projects, credited wholly to them; the expenses they paid, tagged to
them; and what they pay the hire on a project they manage, charged to them. `payments.submit` and `payments.cancel`
let them submit, cancel and amend the ones they recorded.

They submit these themselves, so what an entry may be is decided here, on the saved payment, not by the form:
whatever is sent, the split, the employee tag and the ledger account are set by these rules, and the rest is checked.
"""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden, NotFound, ValidationFailed, field_error
from app.modules.attribution import api as attribution
from app.modules.auth.api import CurrentUser
from app.modules.categories import api as categories
from app.modules.employees import api as employees
from app.modules.parties import api as parties
from app.modules.payments.models import PaymentEntry
from app.modules.projects import api as projects
from app.modules.rbac.api import Scope

EXPENSE_RULE = "P1"  # supplier / operating expense
HIRE_RULE = "P4"  # a project's hired manager, charged to the project's manager
PAY_RULES = (EXPENSE_RULE, HIRE_RULE)
PARTY_KINDS = {"receive": ("customer", "other"), "pay": ("supplier", "other")}


def records_own_only(user: CurrentUser) -> bool:
    """Someone who may record payments only as their own (finance records anyone's, a department manager their
    group's: payments/group.py)."""
    scope = user.scope_for("payments.create")
    return scope is not None and scope.rank < Scope.DEPARTMENT.rank


def own_scope(user: CurrentUser, permission: str) -> bool:
    """Granted only for their own records: limited to the payments they recorded themselves."""
    scope = user.scope_for(permission)
    return scope is None or scope.rank < Scope.DEPARTMENT.rank


async def employee_of(session: AsyncSession, user: CurrentUser) -> Any:
    own = await employees.for_user(session, user.id)
    if own is None:
        raise Forbidden("Your sign-in is not linked to an employee record, so you can't record payments")
    return own


async def recorded_by_them(session: AsyncSession, user: CurrentUser, pe: PaymentEntry) -> None:
    """Only the payments they recorded themselves; anything else looks like it doesn't exist."""
    if pe.created_by != user.id:
        raise NotFound("Payment entry not found")


async def apply(session: AsyncSession, user: CurrentUser, pe: PaymentEntry) -> list[attribution.SplitIn]:
    """Set on the payment what the rules decide, and return the revenue split it gets. Writes nothing itself, so
    a preview can use it too."""
    own = await employee_of(session, user)
    pe.counter_account_id = None  # the category, project type or purpose decides
    pe.salary_period_id = None
    pe.employee_id = own.id if pe.direction == "pay" else None
    if pe.direction == "pay" and await _rule(session, pe) == HIRE_RULE:
        pe.party_id = await _hire_party(session, pe.project_id)  # the project's hire, never the form's choice
    if pe.direction == "receive":
        return [attribution.SplitIn(employee_id=own.id, percent=Decimal(100), project_id=pe.project_id)]
    return []


async def enforce(session: AsyncSession, user: CurrentUser, pe: PaymentEntry) -> None:
    """Set what the rules decide, then check the rest. Call after every create or edit, in the same transaction."""
    rows = await apply(session, user, pe)
    await attribution.replace_draft(session, payment_id=pe.id, rows=rows, default_project_id=pe.project_id)
    await check(session, user, pe)


async def check(session: AsyncSession, user: CurrentUser, pe: PaymentEntry) -> None:
    """Whether this is a payment of the kind an employee may record as their own. Raises with field errors."""
    own = await employee_of(session, user)
    errors: list[dict[str, Any]] = []

    if pe.direction not in PARTY_KINDS:
        errors.append(field_error("direction", "You can record money received or paid, not transfers"))
        raise ValidationFailed("This payment can't be recorded by you", errors=errors)

    purpose = await categories.get(session, pe.purpose_category_id) if pe.purpose_category_id else None
    if purpose is None:
        errors.append(field_error("purpose_category_id", "Choose a purpose", "required"))
    elif pe.direction == "receive" and not purpose.config.get("requires_attribution"):
        errors.append(field_error("purpose_category_id", "Choose a customer payment for one of your projects"))
    elif pe.direction == "pay" and purpose.config.get("posting_rule") not in PAY_RULES:
        errors.append(field_error("purpose_category_id", "Choose a supplier or operating expense, or your hire"))
    pays_hire = pe.direction == "pay" and purpose is not None and purpose.config.get("posting_rule") == HIRE_RULE

    mine = await projects.visible_project_ids(session, user)
    project = await projects.get(session, pe.project_id) if pe.project_id else None
    if project is not None and project.id not in mine:
        errors.append(field_error("project_id", "Choose one of your own projects"))
    if (pe.direction == "receive" or pays_hire) and project is None:
        errors.append(field_error("project_id", "Choose the project this payment is for", "required"))
    if pays_hire and project is not None:
        # Paid from the manager's revenue, so only the manager pays their project's hire.
        if project.manager_employee_id != own.id:
            errors.append(field_error("project_id", "Choose a project you manage"))
        elif project.hire_employee_id is None:
            errors.append(field_error("project_id", "This project has no hire"))
        elif pe.party_id != await _hire_party(session, project.id):
            errors.append(field_error("party_id", "Must be this project's hire"))

    party = await _party(session, pe.party_id)
    if not pays_hire and pe.party_id and (party is None or party.kind not in PARTY_KINDS[pe.direction]):
        errors.append(
            field_error("party_id", "Choose a customer" if pe.direction == "receive" else "Choose a supplier")
        )
    if pe.direction == "receive" and not pe.party_id:
        errors.append(field_error("party_id", "Choose the customer who paid", "required"))
    if (
        pe.direction == "receive"
        and project is not None
        and project.customer_party_id
        and pe.party_id
        and pe.party_id != project.customer_party_id
    ):
        errors.append(field_error("party_id", "This project's customer is someone else"))

    # The rules above set these on every edit; finance may have changed them on the draft since.
    split = await attribution.for_payment(session, pe.id)
    expected = [own.id] if pe.direction == "receive" else []
    if [r.employee_id for r in split] != expected or pe.counter_account_id or pe.salary_period_id:
        errors.append(field_error("allocations", "This draft was changed by finance; ask them to submit it"))
    if pe.direction == "pay" and pe.employee_id != own.id:
        errors.append(field_error("employee_id", "An expense you record is tagged to you"))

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


async def _hire_party(session: AsyncSession, project_id: uuid.UUID | None) -> uuid.UUID | None:
    """The party of the project's current hire, whom a hire payment goes to."""
    if not project_id:
        return None
    try:
        project = await projects.get(session, project_id)
    except NotFound:
        return None
    if project.hire_employee_id is None:
        return None
    party_id: uuid.UUID = (await employees.get(session, project.hire_employee_id)).party_id
    return party_id


async def _party(session: AsyncSession, party_id: uuid.UUID | None) -> Any:
    if not party_id:
        return None
    try:
        return await parties.get(session, party_id)
    except NotFound:
        return None
