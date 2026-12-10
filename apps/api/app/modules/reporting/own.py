"""One employee's own share of the company's money, for the reports an employee may open with reports.my_performance
(Customer & supplier analysis, Income & expenses). A department manager sees their group's: theirs and their
members' together (docs/department-managers-plan.md). The same share their salary and My Performance use:

- income: the revenue credited to them (their revenue allocations), on the attribution date;
- expenses: the expenses tagged to them (which lower their salary) and their share of split expenses.

Each amount keeps the payment it came from, so reports can show it per customer / supplier and, spread over the
income or expense lines that payment posted, per account and category."""

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden
from app.modules.accounting import api as accounting
from app.modules.attribution import api as attribution
from app.modules.auth.api import CurrentUser
from app.modules.employees import api as employees
from app.modules.payments import api as payments
from app.modules.rbac.api import Scope as Grant
from app.modules.salary import api as salary

Kind = Literal["income", "expense"]
Scope = Literal["company", "own", "group"]
EARLIEST = date(2000, 1, 1)
CENT = Decimal("0.0001")


@dataclass
class OwnItem:
    payment_id: uuid.UUID
    party_id: uuid.UUID | None
    day: date
    amount: Decimal  # base currency


async def viewer(session: AsyncSession, user: CurrentUser) -> list[uuid.UUID] | None:
    """None for the company view (reports.financial). Otherwise the employees whose share this user sees: their
    own, and a department manager's members after it."""
    if user.can("reports.financial"):
        return None
    me = await employees.for_user(session, user.id)
    if me is None:
        raise Forbidden("Only the company view exists here, and it needs reports.financial")
    if user.restricted or user.scope_for("salary.read") != Grant.DEPARTMENT:
        return [me.id]
    return [me.id, *sorted(await employees.team_ids(session, me.id))]


def scope_of(who: list[uuid.UUID] | None) -> Scope:
    return "company" if who is None else "own" if len(who) == 1 else "group"


async def items(
    session: AsyncSession, who: uuid.UUID | Collection[uuid.UUID], kind: Kind, date_from: date, date_to: date
) -> list[OwnItem]:
    """Each payment's share for these employees, summed per payment when several of them share it."""
    if isinstance(who, uuid.UUID):
        return await _items(session, who, kind, date_from, date_to)
    merged: dict[tuple[uuid.UUID, date], OwnItem] = {}
    for employee_id in who:
        for x in await _items(session, employee_id, kind, date_from, date_to):
            was = merged.get((x.payment_id, x.day))
            merged[(x.payment_id, x.day)] = (
                OwnItem(x.payment_id, x.party_id, x.day, was.amount + x.amount) if was else x
            )
    return list(merged.values())


async def _items(
    session: AsyncSession, employee_id: uuid.UUID, kind: Kind, date_from: date, date_to: date
) -> list[OwnItem]:
    def allocations(k: str):
        return attribution.employee_allocations(
            session, employee_id=employee_id, kind=k, date_from=date_from, date_to=date_to
        )

    if kind == "income":
        raw = await allocations("revenue")
    else:
        tagged = await salary.employee_expense_items(
            session, employee_id=employee_id, date_from=date_from, date_to=date_to
        )
        raw = [*tagged, *await allocations("expense")]
    parties = await payments.parties_of(session, list({p for p, _, _ in raw}))
    return [OwnItem(p, parties.get(p), day, amount) for p, day, amount in raw if amount]


async def by_category(session: AsyncSession, own: list[OwnItem], kind: Kind) -> list[accounting.PLDay]:
    """Each item spread over the income (or expense) lines its payment posted, in proportion: rows shaped like
    accounting.pl_by_day, so a report can bucket them the same way."""
    lines = await accounting.pl_lines_by_payment(session, list({i.payment_id for i in own}), kind)
    out = []
    for item in own:
        posted = lines.get(item.payment_id, [])
        whole = sum((line.amount for line in posted), Decimal(0))
        if not whole:
            continue
        for line in posted:
            share = (item.amount * line.amount / whole).quantize(CENT)
            out.append(
                accounting.PLDay(
                    item.day, kind, None, line.account_id, line.code, line.name, line.category_id, None, share
                )
            )
    return out
