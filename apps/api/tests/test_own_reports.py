"""Customer & supplier analysis and Income & expenses for an employee (reports.my_performance, no
reports.financial): only their own share, the revenue credited to them and the expenses tagged to or split with
them (reporting/own.py). Finance keeps the company view."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.core import clock
from tests.conftest import ClientFactory
from tests.factories import category_id, customer, employee, payment_account_id, project, receipt_body
from tests.test_payments import create_and_submit

D = Decimal
API = "/api/v1"
RANGE = {"from": "2026-11-01", "to": "2026-11-30"}


@pytest.fixture(autouse=True)
def today() -> Iterator[None]:
    clock.freeze(date(2026, 11, 20))
    yield
    clock.freeze(None)


async def _expense(supplier: str, amount: str, **extra: object) -> dict:
    return {
        "posting_date": "2026-11-12",
        "direction": "pay",
        "party_id": supplier,
        "amount": amount,
        "method_category_id": await category_id("payment_method", "bank_transfer"),
        "purpose_category_id": await category_id("payment_purpose", "operating_expense"),
        "category_id": await category_id("expense_category", "software_subscriptions"),
        "paid_from_payment_account_id": await payment_account_id("Company Checking"),
        **extra,
    }


async def _books(client_as: ClientFactory) -> tuple[httpx.AsyncClient, httpx.AsyncClient]:
    """B (signed in) shares Shared Co's project 60/40 with C; C alone has Other Co. One bill is tagged to B, one is
    split 50/50 between B and C, and one is the company's alone."""
    finance = await client_as("finance_manager")
    me = await client_as("employee")
    b = await employee("Employee B", user_id=me.user_id)  # type: ignore[attr-defined]
    c = await employee("Colleague C")
    shared, other = await customer("Shared Co"), await customer("Other Co")
    joint = await project("Joint App", shared, [(b, D(60)), (c, D(40))])
    solo = await project("Solo App", other, [(c, D(100))])
    await create_and_submit(finance, await receipt_body(party_id=shared, project_id=joint, amount="1000.00"))
    await create_and_submit(finance, await receipt_body(party_id=other, project_id=solo, amount="5000.00"))
    aws, figma, rent = [await customer(n, kind="supplier") for n in ("AWS", "Figma", "Landlord")]
    await create_and_submit(finance, await _expense(aws, "200", employee_id=b))
    split = [{"employee_id": b, "percent": "50"}, {"employee_id": c, "percent": "50"}]
    await create_and_submit(finance, await _expense(figma, "100", allocations=split))
    await create_and_submit(finance, await _expense(rent, "3000"))
    return finance, me


async def test_an_employee_sees_only_their_own_customers(client_as: ClientFactory) -> None:
    finance, me = await _books(client_as)
    mine = (await me.get(f"{API}/reports/customers", params=RANGE)).json()
    assert mine["scope"] == "own"
    assert [(r["party_name"], D(r["total"])) for r in mine["rows"]] == [("Shared Co", 600)]  # their 60%, not 1,000
    assert D(mine["total"]) == 600

    company = (await finance.get(f"{API}/reports/customers", params=RANGE)).json()
    assert company["scope"] == "company"
    assert {r["party_name"]: D(r["total"]) for r in company["rows"]} == {"Shared Co": 1000, "Other Co": 5000}


async def test_an_employee_sees_only_their_own_income_and_expenses(client_as: ClientFactory) -> None:
    _, me = await _books(client_as)
    income = (await me.get(f"{API}/reports/trends", params={"kind": "income", **RANGE})).json()
    assert income["scope"] == "own"
    assert [(r["party_name"], D(r["total"])) for r in income["parties"]] == [("Shared Co", 600)]
    assert sum(D(r["total"]) for r in income["categories"]) == 600  # the same share, by account and category

    expense = (await me.get(f"{API}/reports/trends", params={"kind": "expense", **RANGE})).json()
    # Tagged to them in full, their half of the split bill; nothing of the company's own rent.
    assert {r["party_name"]: D(r["total"]) for r in expense["parties"]} == {"AWS": 200, "Figma": 50}
    assert sum(D(r["total"]) for r in expense["categories"]) == 250


async def test_an_employee_sees_only_their_own_supplier_payments(client_as: ClientFactory) -> None:
    _, me = await _books(client_as)
    pay = (await me.get(f"{API}/reports/party-payments", params={"direction": "pay", **RANGE})).json()
    assert pay["scope"] == "own"
    assert {r["party_name"]: D(r["total"]) for r in pay["rows"]} == {"AWS": 200, "Figma": 50}
    assert D(pay["total"]) == 250
    received = (await me.get(f"{API}/reports/party-payments", params={"direction": "receive", **RANGE})).json()
    assert [(r["party_name"], D(r["total"])) for r in received["rows"]] == [("Shared Co", 600)]
    # Exports carry the same share.
    csv = await me.get(f"{API}/reports/party-payments", params={"direction": "pay", "format": "csv", **RANGE})
    assert csv.status_code == 200 and "Landlord" not in csv.text and "AWS" in csv.text


async def test_without_an_employee_record_there_is_nothing_of_their_own(client_as: ClientFactory) -> None:
    nobody = await client_as("employee")  # the permission, but not an employee
    for path, params in (
        ("customers", RANGE),
        ("trends", {"kind": "income", **RANGE}),
        ("party-payments", {"direction": "pay", **RANGE}),
    ):
        assert (await nobody.get(f"{API}/reports/{path}", params=params)).status_code == 403
