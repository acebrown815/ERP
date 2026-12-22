"""Parties → Suppliers: what was paid to each supplier, all time (GET /reports/party-totals)."""

from decimal import Decimal

import httpx

from tests.conftest import ClientFactory
from tests.factories import category_id, customer, payment_account_id, receipt_body
from tests.test_payments import create_and_submit

API = "/api/v1"


async def _pay(c: httpx.AsyncClient, party: str, amount: str, day: str) -> None:
    await create_and_submit(
        c,
        {
            "posting_date": day,
            "direction": "pay",
            "party_id": party,
            "amount": amount,
            "method_category_id": await category_id("payment_method", "bank_transfer"),
            "purpose_category_id": await category_id("payment_purpose", "operating_expense"),
            "category_id": await category_id("expense_category", "cloud_infrastructure"),
            "paid_from_payment_account_id": await payment_account_id("Company Checking"),
        },
    )


async def test_suppliers_show_what_was_paid_to_each(client_as: ClientFactory) -> None:
    finance = await client_as("finance_manager")
    aws = await customer("AWS", kind="supplier")
    figma = await customer("Figma", kind="supplier")
    await customer("Unpaid Supplier", kind="supplier")
    abc = await customer("Customer ABC")
    await _pay(finance, aws, "1200.00", "2026-10-08")
    await _pay(finance, aws, "300.50", "2026-11-08")
    await _pay(finance, figma, "45.00", "2026-11-02")
    await create_and_submit(finance, await receipt_body(party_id=abc))  # money in: not a supplier's total

    got = (await finance.get(f"{API}/reports/party-totals", params={"direction": "pay"})).json()
    assert got["base_currency"]
    by_party = {t["party_id"]: (Decimal(t["total"]), t["payments"], t["last_date"]) for t in got["items"]}
    assert by_party == {aws: (Decimal("1500.50"), 2, "2026-11-08"), figma: (Decimal(45), 1, "2026-11-02")}

    # Customers: what came in from each (the receipt above, 10,000 on Nov 10), suppliers' payments left out.
    got = (await finance.get(f"{API}/reports/party-totals", params={"direction": "receive"})).json()
    by_party = {t["party_id"]: (Decimal(t["total"]), t["payments"], t["last_date"]) for t in got["items"]}
    assert by_party == {abc: (Decimal(10000), 1, "2026-11-10")}

    # Money: a project manager can open the suppliers list, but not these totals.
    manager = await client_as("project_manager")
    assert (await manager.get(f"{API}/parties", params={"kind": "supplier"})).status_code == 200
    assert (await manager.get(f"{API}/reports/party-totals", params={"direction": "pay"})).status_code == 403
