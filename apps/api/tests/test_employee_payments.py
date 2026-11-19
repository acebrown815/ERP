"""Employees granted payments.create / .submit / .cancel for Own records: their own customer receipts and expenses
(payments/own.py)."""

import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.core.db import SessionLocal
from tests import factories
from tests.conftest import ClientFactory
from tests.test_hired_managers_flow import Person, _hire, _manager, _own_project

PE = "/api/v1/payment-entries"


async def grant_employees() -> None:
    """What an administrator does in Settings → Roles & Permissions."""
    async with SessionLocal() as s:
        await s.execute(
            text(
                "INSERT INTO role_permissions (role_id, permission, scope) "
                "SELECT id, p, 'own' FROM roles, "
                "unnest(array['payments.create', 'payments.submit', 'payments.cancel']) p WHERE key = 'employee'"
            )
        )
        await s.commit()


class Team:
    def __init__(self, me: httpx.AsyncClient, me_id: str, colleague_id: str, customer: str, project: str) -> None:
        self.me, self.me_id, self.colleague_id, self.customer, self.project = me, me_id, colleague_id, customer, project


@pytest.fixture
async def team(client_as: ClientFactory) -> Team:
    await grant_employees()
    me = await client_as("project_owner")
    me_id = await factories.employee("Me", user_id=me.user_id)  # type: ignore[attr-defined]
    colleague_id = await factories.employee("Colleague")
    customer = await factories.customer("My Client")
    # A team project whose usual split gives most of the revenue to the colleague.
    project = await factories.project("Shared Build", customer, [(colleague_id, Decimal(70)), (me_id, Decimal(30))])
    return Team(me, me_id, colleague_id, customer, project)


async def submit(c: httpx.AsyncClient, pe_id: str) -> httpx.Response:
    return await c.post(f"{PE}/{pe_id}/submit", headers={"Idempotency-Key": uuid.uuid4().hex})


async def create(c: httpx.AsyncClient, body: dict[str, Any]) -> httpx.Response:
    return await c.post(PE, json=body)


async def expense_body(**overrides: Any) -> dict[str, Any]:
    body = {
        "posting_date": "2026-11-10",
        "direction": "pay",
        "method_category_id": await factories.category_id("payment_method", "bank_transfer"),
        "purpose_category_id": await factories.category_id("payment_purpose", "operating_expense"),
        "paid_from_payment_account_id": await factories.payment_account_id("Company Checking"),
        "amount": "120.00",
        "category_id": await factories.category_id("expense_category", "cloud_infrastructure"),
    }
    body.update(overrides)
    return body


async def test_a_receipt_is_credited_wholly_to_the_employee_who_records_it(team: Team) -> None:
    # Whatever split is sent, and whatever the project's usual split is.
    body = await factories.receipt_body(
        party_id=team.customer,
        project_id=team.project,
        amount="5000.00",
        allocations=[{"employee_id": team.colleague_id, "percent": "100"}],
    )
    created = await create(team.me, body)
    assert created.status_code == 201, created.text
    assert [(a["employee_id"], a["percent"]) for a in created.json()["allocations"]] == [(team.me_id, "100.0000")]

    done = await submit(team.me, created.json()["id"])
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "submitted"
    assert done.json()["journal_entry_id"]


async def test_an_expense_is_tagged_to_the_employee_who_records_it(team: Team) -> None:
    created = await create(
        team.me,
        await expense_body(employee_id=team.colleague_id, counter_account_id=await factories.account_id("3200")),
    )
    assert created.status_code == 201, created.text
    pe = created.json()
    assert pe["employee_id"] == team.me_id
    assert pe["counter_account_id"] is None  # the ledger account always comes from the defaults
    done = await submit(team.me, pe["id"])
    assert done.status_code == 200, done.text


@pytest.mark.parametrize(
    ("purpose", "direction", "field"),
    [
        ("employee_salary", "pay", "purpose_category_id"),
        ("owner_drawings", "pay", "purpose_category_id"),
        ("owner_capital", "receive", "purpose_category_id"),
        ("other_income", "receive", "purpose_category_id"),
    ],
)
async def test_other_kinds_of_payment_are_refused(team: Team, purpose: str, direction: str, field: str) -> None:
    if direction == "pay":
        body = await expense_body(purpose_category_id=await factories.category_id("payment_purpose", purpose))
    else:
        body = await factories.receipt_body(
            party_id=team.customer,
            project_id=team.project,
            purpose_category_id=await factories.category_id("payment_purpose", purpose),
        )
    res = await create(team.me, body)
    assert res.status_code == 422, res.text
    assert field in {e["field"] for e in res.json()["errors"]}
    listed = (await team.me.get(PE)).json()
    assert listed["total"] == 0  # nothing was saved


async def test_transfers_are_refused(team: Team) -> None:
    body = {
        "posting_date": "2026-11-10",
        "direction": "internal_transfer",
        "method_category_id": await factories.category_id("payment_method", "bank_transfer"),
        "purpose_category_id": await factories.category_id("payment_purpose", "internal_transfer"),
        "paid_from_payment_account_id": await factories.payment_account_id("Company Checking"),
        "paid_to_payment_account_id": await factories.payment_account_id("Company Savings"),
        "amount": "10.00",
    }
    res = await create(team.me, body)
    assert res.status_code == 422
    assert "direction" in {e["field"] for e in res.json()["errors"]}


async def test_a_receipt_must_be_for_one_of_their_projects_and_its_customer(team: Team) -> None:
    other_customer = await factories.customer("Someone Else's Client")
    elsewhere = await factories.project("Not Mine", other_customer, [(team.colleague_id, Decimal(100))])

    def fields(res: httpx.Response) -> set[str]:
        assert res.status_code == 422, res.text
        return {e["field"] for e in res.json()["errors"]}

    assert "project_id" in fields(
        await create(team.me, await factories.receipt_body(party_id=other_customer, project_id=elsewhere))
    )
    assert "project_id" in fields(await create(team.me, await factories.receipt_body(party_id=team.customer)))
    assert "party_id" in fields(
        await create(team.me, await factories.receipt_body(party_id=other_customer, project_id=team.project))
    )


async def test_employees_without_the_permission_cannot_record(client_as: ClientFactory) -> None:
    me = await client_as("project_owner")
    await factories.employee("Me", user_id=me.user_id)  # type: ignore[attr-defined]
    assert (await create(me, await expense_body())).status_code == 403
    assert (await me.get(f"{PE}/party-choices", params={"direction": "pay"})).status_code == 403


async def test_they_can_change_only_their_own_drafts(team: Team, client_as: ClientFactory) -> None:
    finance = await client_as("finance_manager")
    theirs = (await create(finance, await expense_body(employee_id=team.me_id))).json()
    # Tagged to them, so they can see it, but they didn't record it.
    assert (await team.me.get(f"{PE}/{theirs['id']}")).status_code == 200
    assert (
        await team.me.patch(f"{PE}/{theirs['id']}", json={"version": theirs["version"], "amount": "1"})
    ).status_code == 404
    assert (await team.me.delete(f"{PE}/{theirs['id']}")).status_code == 404
    assert (await submit(team.me, theirs["id"])).status_code == 404

    mine = (await create(team.me, await expense_body())).json()
    edited = await team.me.patch(f"{PE}/{mine['id']}", json={"version": mine["version"], "amount": "99.50"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["employee_id"] == team.me_id
    assert (await team.me.delete(f"{PE}/{mine['id']}")).status_code == 204


async def cancel(c: httpx.AsyncClient, pe_id: str) -> httpx.Response:
    return await c.post(
        f"{PE}/{pe_id}/cancel", json={"reason": "wrong amount"}, headers={"Idempotency-Key": uuid.uuid4().hex}
    )


async def test_they_correct_a_submitted_payment_by_cancelling_and_amending_it(team: Team) -> None:
    body = await factories.receipt_body(party_id=team.customer, project_id=team.project, amount="500.00")
    pe = (await create(team.me, body)).json()
    assert (await submit(team.me, pe["id"])).status_code == 200

    cancelled = await cancel(team.me, pe["id"])
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    copy = await team.me.post(f"{PE}/{pe['id']}/amend")
    assert copy.status_code == 201, copy.text
    draft = copy.json()
    assert draft["status"] == "draft" and draft["amended_from_id"] == pe["id"]
    assert [a["employee_id"] for a in draft["allocations"]] == [team.me_id]
    fixed = await team.me.patch(f"{PE}/{draft['id']}", json={"version": draft["version"], "amount": "550.00"})
    assert fixed.status_code == 200, fixed.text
    done = await submit(team.me, draft["id"])
    assert done.status_code == 200, done.text
    assert done.json()["amount"].startswith("550")


async def test_they_cannot_cancel_or_amend_what_finance_recorded(team: Team, client_as: ClientFactory) -> None:
    finance = await client_as("finance_manager")
    theirs = (await create(finance, await expense_body(employee_id=team.me_id))).json()
    assert (await submit(finance, theirs["id"])).status_code == 200
    assert (await cancel(team.me, theirs["id"])).status_code == 404
    assert (await cancel(finance, theirs["id"])).status_code == 200
    assert (await team.me.post(f"{PE}/{theirs['id']}/amend")).status_code == 404


async def test_own_records_never_reach_finance_only_screens(team: Team) -> None:
    pe = (await create(team.me, await expense_body())).json()
    assert (await submit(team.me, pe["id"])).status_code == 200
    assert (await team.me.post(f"{PE}/{pe['id']}/reconcile", json={"reconciled": True})).status_code == 403
    assert (await team.me.get(f"{PE}/party-summary", params={"party_id": team.customer})).status_code == 403
    assert (await team.me.get(f"{PE}/proposal", params={"project_id": team.project})).status_code == 403
    # Their list is still only payments about them.
    listed = (await team.me.get(PE)).json()["items"]
    assert {p["id"] for p in listed} == {pe["id"]}


async def test_a_draft_finance_changed_is_left_for_finance_to_submit(team: Team, client_as: ClientFactory) -> None:
    body = await factories.receipt_body(party_id=team.customer, project_id=team.project)
    pe = (await create(team.me, body)).json()
    finance = await client_as("finance_manager")
    changed = await finance.patch(
        f"{PE}/{pe['id']}",
        json={"version": pe["version"], "allocations": [{"employee_id": team.colleague_id, "percent": "100"}]},
    )
    assert changed.status_code == 200, changed.text

    res = await submit(team.me, pe["id"])
    assert res.status_code == 422
    assert "allocations" in {e["field"] for e in res.json()["errors"]}
    assert (await submit(finance, pe["id"])).status_code == 200


async def test_the_preview_shows_what_saving_would_make_of_it(team: Team) -> None:
    body = await factories.receipt_body(
        party_id=team.customer,
        project_id=team.project,
        allocations=[{"employee_id": team.colleague_id, "percent": "100"}],
    )
    preview = await team.me.post(f"{PE}/preview", json=body)
    assert preview.status_code == 200, preview.text
    assert [a["employee_id"] for a in preview.json()["allocations"]] == [team.me_id]


async def test_party_choices_are_names_only(team: Team) -> None:
    await factories.customer("Cloud Vendor", kind="supplier")
    receive = (await team.me.get(f"{PE}/party-choices", params={"direction": "receive"})).json()
    pay = (await team.me.get(f"{PE}/party-choices", params={"direction": "pay"})).json()
    assert {p["name"] for p in receive} == {"My Client"}
    assert {p["name"] for p in pay} == {"Cloud Vendor"}
    assert set(receive[0]) == {"id", "name", "kind"}


async def test_finance_still_records_anyone_s_payments(team: Team, client_as: ClientFactory) -> None:
    finance = await client_as("finance_manager")
    body = await factories.receipt_body(party_id=team.customer, project_id=team.project)
    pe = (await create(finance, body)).json()
    # The project's usual split, not one person.
    assert {a["employee_id"]: a["percent"] for a in pe["allocations"]} == {
        team.colleague_id: "70.0000",
        team.me_id: "30.0000",
    }


async def hire_body(project_id: str, **overrides: Any) -> dict[str, Any]:
    return await expense_body(
        purpose_category_id=await factories.category_id("payment_purpose", "hire_payment"),
        project_id=project_id,
        category_id=None,
        amount="300.00",
        **overrides,
    )


async def test_they_pay_the_hire_on_a_project_they_manage(team: Team, client_as: ClientFactory, admin) -> None:  # type: ignore[no-untyped-def]
    hire = await _hire(admin, client_as)
    mine = await _own_project(Person(team.me_id, team.me), hire=hire)
    # Whoever is named as the payee, it goes to the project's hire, and it is charged to them.
    created = await create(team.me, await hire_body(mine["id"], party_id=team.customer))
    assert created.status_code == 201, created.text
    pe = created.json()
    assert pe["party_name"] == "Jordan Hire" and pe["employee_id"] == team.me_id
    done = await submit(team.me, pe["id"])
    assert done.status_code == 200, done.text
    assert done.json()["employee_id"] == team.me_id


async def test_they_cannot_pay_the_hire_on_a_project_someone_else_manages(
    team: Team,
    client_as: ClientFactory,
    admin,  # type: ignore[no-untyped-def]
) -> None:
    hire = await _hire(admin, client_as)
    boss = await _manager(client_as, "Project Boss")
    theirs = await _own_project(boss, name="Boss's Site", hire=hire)
    # They're on the team, but the hire's pay comes off the manager's revenue, not theirs.
    added = await admin.put(
        f"/api/v1/projects/{theirs['id']}/members",
        json={
            "members": [
                {"employee_id": boss.id, "default_allocation_pct": "50"},
                {"employee_id": team.me_id, "default_allocation_pct": "50"},
            ]
        },
    )
    assert added.status_code == 200, added.text
    res = await create(team.me, await hire_body(theirs["id"]))
    assert res.status_code == 422, res.text
    assert "project_id" in {e["field"] for e in res.json()["errors"]}


async def test_a_project_without_a_hire_has_nobody_to_pay(team: Team) -> None:
    mine = await _own_project(Person(team.me_id, team.me))
    res = await create(team.me, await hire_body(mine["id"]))
    assert res.status_code == 422, res.text
    assert "project_id" in {e["field"] for e in res.json()["errors"]}
