"""A project's history (reporting/project_history.py): its status changes and payments, and the next payment."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal as D

import httpx
import pytest

from app.core import clock
from app.modules.reporting.project_history import _forecast
from tests.conftest import ClientFactory
from tests.factories import customer, project, receipt_body
from tests.test_hired_managers_flow import _hire, _manager, _own_project
from tests.test_payments import create_and_submit

API = "/api/v1"
TODAY = date(2026, 11, 10)


@pytest.fixture(autouse=True)
def frozen() -> Iterator[None]:
    clock.freeze(TODAY)
    yield
    clock.freeze(None)


def test_the_next_payment_follows_the_projects_rhythm() -> None:
    def f(*days: str, status: str = "active"):
        return _forecast([(date.fromisoformat(d), D(1000)) for d in days], TODAY, "USD", "Alpha", status)

    assert f() == (None, "No payments yet.")
    one, note = f("2026-10-01")
    assert one and one.next_expected is None and note and "second" in note
    two, _ = f("2026-09-01", "2026-10-01")
    assert two and (two.next_expected, two.confidence, two.days_late) == (date(2026, 10, 31), "rough", 10)
    steady, note = f("2026-08-16", "2026-09-15", "2026-10-15")
    assert steady and (steady.next_expected, steady.confidence, steady.usual_gap_days) == (
        date(2026, 11, 14),
        "steady",
        30,
    )
    assert (steady.typical_amount, steady.total_base, note) == (D("1000.00"), D(3000), None)
    done, note = f("2026-09-15", "2026-10-15", status="completed")
    assert done and done.next_expected is None and note and "completed" in note


async def test_history_lists_status_changes_payments_and_what_comes_next(
    admin: httpx.AsyncClient, client_as: ClientFactory
) -> None:
    finance = await client_as("finance_manager")
    acme = await customer("Acme")
    alpha = await project("Alpha", acme, [])
    for day in ("2026-08-13", "2026-09-12", "2026-10-12"):
        await create_and_submit(
            finance, await receipt_body(party_id=acme, project_id=alpha, posting_date=day, amount="2000.00")
        )
    p = (await admin.get(f"{API}/projects/{alpha}")).json()
    assert (
        await admin.patch(f"{API}/projects/{alpha}", json={"version": p["version"], "status": "on_hold"})
    ).status_code == 200
    p = (await admin.get(f"{API}/projects/{alpha}")).json()
    assert (
        await admin.patch(f"{API}/projects/{alpha}", json={"version": p["version"], "status": "active"})
    ).status_code == 200

    res = await finance.get(f"{API}/projects/{alpha}/history")
    assert res.status_code == 200, res.text
    h = res.json()
    assert h["money_visible"] is True
    kinds = [e["kind"] for e in h["events"]]
    assert kinds[0] == "expected_payment"  # what comes next is on top
    assert h["events"][0]["date"] == "2026-11-11" and h["events"][0]["upcoming"] is True
    assert kinds.count("payment") == 3 and kinds.count("status") == 2 and "created" in kinds
    assert [e["title"] for e in h["events"] if e["kind"] == "status"] == ["Active", "On hold"]
    pay = next(e for e in h["events"] if e["kind"] == "payment")
    assert pay["date"] == "2026-10-12" and D(pay["amount"]) == D(2000) and pay["href"]
    f = h["forecast"]
    assert (f["payments"], D(f["total_base"]), f["confidence"], f["next_expected"]) == (
        3,
        D(6000),
        "steady",
        "2026-11-11",
    )


async def test_a_hire_sees_the_history_without_the_money(admin: httpx.AsyncClient, client_as: ClientFactory) -> None:
    manager = await _manager(client_as, "Pat Manager")
    hire = await _hire(admin, client_as)
    work = await _own_project(manager, hire=hire)
    finance = await client_as("finance_manager")
    acme = await customer("Acme")
    await create_and_submit(
        finance, await receipt_body(party_id=acme, project_id=work["id"], posting_date="2026-10-12")
    )

    res = await hire.client.get(f"{API}/projects/{work['id']}/history")
    assert res.status_code == 200, res.text
    h = res.json()
    assert h["money_visible"] is False and h["forecast"] is None
    assert {e["kind"] for e in h["events"]} == {"created"}
