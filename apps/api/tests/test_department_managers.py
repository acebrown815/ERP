"""Department managers: nested departments, members-only access and the department share of salary
(docs/department-managers-plan.md)."""

import re
import uuid
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.core import clock
from app.core.db import SessionLocal
from app.modules.employees import api as employees
from tests.conftest import ClientFactory
from tests.factories import category_id, customer, employee, project, receipt_body
from tests.test_employee_payments import expense_body
from tests.test_payments import PE, create_and_submit, idem
from tests.test_salary import assign, board, default_formula, period

API = "/api/v1"


@pytest.fixture(autouse=True)
def today() -> Iterator[None]:
    clock.freeze(date(2026, 11, 10))
    yield
    clock.freeze(None)


@pytest.fixture
async def finance(client_as: ClientFactory):  # type: ignore[no-untyped-def]
    return await client_as("finance_manager")


async def flat_formula(admin: httpx.AsyncClient, name: str, rate: str) -> str:
    res = await admin.post(
        f"{API}/comp-formulas",
        json={
            "name": name,
            "definition": {"rate_schedule": {"mode": "flat_tiers", "tiers": [{"from_revenue": "0", "rate": rate}]}},
            "effective_from": "2026-01-01",
        },
    )
    assert res.status_code == 201, res.text
    return str(res.json()["id"])


async def department(admin: httpx.AsyncClient, **body: str | None) -> dict:
    res = await admin.post(f"{API}/departments", json=body)
    assert res.status_code == 201, res.text
    return dict(res.json())


async def place(admin: httpx.AsyncClient, employee_id: str, department_id: str) -> None:
    e = (await admin.get(f"{API}/employees/{employee_id}")).json()
    res = await admin.patch(
        f"{API}/employees/{employee_id}", json={"version": e["version"], "department_id": department_id}
    )
    assert res.status_code == 200, res.text


async def credit(finance: httpx.AsyncClient, party: str, employee_id: str, amount: str) -> dict:
    return await create_and_submit(
        finance,
        await receipt_body(party_id=party, amount=amount, allocations=[{"employee_id": employee_id, "percent": "100"}]),
    )


@pytest.fixture
async def org(admin, finance, client_as: ClientFactory) -> dict:  # type: ignore[no-untyped-def]
    """Engineering (manager Ana, 2% share) contains Backend (manager Ben, 3% share, member Cy). Dee is in Sales.
    Everyone is on the provisional curve. Revenue this period: Ana 6,000, Ben 5,000, Cy 10,000, Dee 8,000."""
    res = await admin.put(f"{API}/settings/salary-cycle", json={"salary_cycle_start_day": 25})
    assert res.status_code == 200, res.text
    ana_client, ben_client = await client_as("employee"), await client_as("employee")
    ana = await employee("Ana", user_id=ana_client.user_id)  # type: ignore[attr-defined]
    ben = await employee("Ben", user_id=ben_client.user_id)  # type: ignore[attr-defined]
    cy, dee = await employee("Cy"), await employee("Dee")
    curve = (await default_formula(admin))["id"]
    for e in (ana, ben, cy, dee):
        await assign(admin, e, curve)
    two, three = await flat_formula(admin, "Department 2%", "0.02"), await flat_formula(admin, "Department 3%", "0.03")
    eng = await department(admin, name="Engineering", manager_employee_id=ana, share_formula_id=two)
    backend = await department(
        admin, name="Backend", parent_id=eng["id"], manager_employee_id=ben, share_formula_id=three
    )
    sales = await department(admin, name="Sales")
    await place(admin, ana, eng["id"])
    await place(admin, ben, backend["id"])
    await place(admin, cy, backend["id"])
    await place(admin, dee, sales["id"])
    party = await customer("Customer ABC")
    for who, amount in ((ana, "6000.00"), (ben, "5000.00"), (cy, "10000.00"), (dee, "8000.00")):
        await credit(finance, party, who, amount)
    return {
        "ana": ana,
        "ben": ben,
        "cy": cy,
        "dee": dee,
        "ana_client": ana_client,
        "ben_client": ben_client,
        "eng": eng["id"],
        "backend": backend["id"],
        "sales": sales["id"],
        "two": two,
    }


async def test_department_tree_lists_managers_and_members(admin, org) -> None:  # type: ignore[no-untyped-def]
    depts = {d["name"]: d for d in (await admin.get(f"{API}/departments")).json()}
    assert depts["Backend"]["parent_id"] == org["eng"]
    assert depts["Engineering"]["manager_name"] == "Ana"
    assert depts["Engineering"]["share_formula_name"] == "Department 2%"
    assert (depts["Engineering"]["members"], depts["Engineering"]["members_total"]) == (1, 3)
    # Others see the tree and its managers, not what a manager is paid on it.
    staff = await org["ben_client"].get(f"{API}/departments")
    assert {d["name"]: d["share_formula_id"] for d in staff.json()}["Engineering"] is None


async def test_manager_salary_adds_a_stacked_department_share(finance, org) -> None:  # type: ignore[no-untyped-def]
    nov = await period(finance, "Nov 2026")
    rows = await board(finance, nov["id"])
    ana, ben, cy = rows["Ana"], rows["Ben"], rows["Cy"]
    # Ana: 6,000 on the curve (626.67) + 2% of Ben's 5,000 and Cy's 10,000 (300.00).
    assert (ana["revenue"], ana["department_revenue"], ana["department_amount"]) == ("6000.00", "15000.00", "300.00")
    assert ana["calculated"] == "926.67"
    assert [c["component"] for c in ana["components"]] == ["revenue_share", "department_share"]
    assert ana["components"][1]["label"] == "Engineering: Revenue share"
    # Ben: 5,000 on the curve (481.48) + 3% of Cy's 10,000 (300.00). Cy's revenue earns a share at both levels.
    assert (ben["department_revenue"], ben["department_amount"], ben["calculated"]) == ("10000.00", "300.00", "781.48")
    # Members' own salaries don't change.
    assert (cy["department_amount"], cy["calculated"]) == ("0.00", "1370.37")


async def test_closing_freezes_the_department_share(admin, finance, org) -> None:  # type: ignore[no-untyped-def]
    clock.freeze(date(2026, 11, 30))
    nov = await period(finance, "Nov 2026")
    assert (await admin.post(f"{API}/salary-periods/{nov['id']}/close")).status_code == 200
    # Changing the department's formula afterwards leaves the closed period as it was.
    res = await admin.patch(f"{API}/departments/{org['eng']}", json={"share_formula_id": None})
    assert res.status_code == 200 and res.json()["share_formula_id"] is None
    ana = (await board(finance, nov["id"]))["Ana"]
    assert (ana["frozen"], ana["department_amount"], ana["calculated"]) == (True, "300.00", "926.67")
    # The formula version it used is locked.
    detail = (await admin.get(f"{API}/comp-formulas/{org['two']}")).json()
    assert detail["versions"][0]["is_locked"] is True


async def test_manager_sees_only_their_members(org) -> None:  # type: ignore[no-untyped-def]
    ana, ben = org["ana_client"], org["ben_client"]
    me = (await ana.get(f"{API}/auth/me")).json()
    assert me["permissions"]["salary.read"] == "department"
    nov = await period(ana, "Nov 2026")
    assert set(await board(ana, nov["id"])) == {"Ana", "Ben", "Cy"}  # the whole subtree
    assert set(await board(ben, nov["id"])) == {"Ben", "Cy"}

    listed = (await ana.get(f"{API}/employees")).json()["items"]
    assert {e["full_name"] for e in listed} == {"Ana", "Ben", "Cy"}
    assert (await ana.get(f"{API}/employees/{org['cy']}/salary")).status_code == 200
    assert (await ana.get(f"{API}/employees/{org['cy']}/revenue")).status_code == 200
    assert (await ana.get(f"{API}/employees/{org['dee']}/salary")).status_code == 404
    assert (await ben.get(f"{API}/employees/{org['ana']}/salary")).status_code == 404  # not upward
    assert (await ana.get(f"{API}/comp-assignments", params={"employee_id": org["cy"]})).status_code == 200
    assert (await ana.get(f"{API}/comp-assignments", params={"employee_id": org["dee"]})).status_code == 403
    assert (await ana.get(f"{API}/reports/employees/{org['cy']}/analysis")).status_code == 200
    assert (await ana.get(f"{API}/reports/employees/{org['dee']}/analysis")).status_code == 404

    # Members' payments, read-only; anyone else asked for still gives only their own.
    cy_items = (await ana.get(PE, params={"employee_id": org["cy"]})).json()["items"]
    assert [Decimal(i["amount"]) for i in cy_items] == [10000]
    assert (await ana.get(f"{PE}/{cy_items[0]['id']}")).status_code == 200
    dee_asked = (await ana.get(PE, params={"employee_id": org["dee"]})).json()["items"]
    assert [Decimal(i["amount"]) for i in dee_asked] == [6000]

    # Money stays with finance.
    adj = await ana.post(
        f"{API}/salary-periods/{nov['id']}/adjustments",
        json={"employee_id": org["cy"], "kind": "bonus", "amount": "100", "reason": "Great month"},
    )
    assert adj.status_code == 403
    assert (await ana.post(f"{API}/departments", json={"name": "Mine"})).status_code == 403


async def test_access_ends_when_they_stop_managing(admin, org) -> None:  # type: ignore[no-untyped-def]
    assert (
        await admin.patch(f"{API}/departments/{org['backend']}", json={"manager_employee_id": None})
    ).status_code == 200
    ben = org["ben_client"]
    me = (await ben.get(f"{API}/auth/me")).json()
    assert me["permissions"]["salary.read"] == "own"
    assert (await ben.get(f"{API}/employees/{org['cy']}/salary")).status_code == 404


async def test_leave_and_weekly_reviews_go_to_the_nearest_manager(admin, org, client_as) -> None:  # type: ignore[no-untyped-def]
    async with SessionLocal() as s:
        cy = await employees.get(s, uuid.UUID(org["cy"]))
        ben = await employees.get(s, uuid.UUID(org["ben"]))
        assert (await employees.department_manager_of(s, cy)).full_name == "Ben"  # type: ignore[union-attr]
        # Ben manages his own department, so his reviewer is the next manager up.
        assert (await employees.department_manager_of(s, ben)).full_name == "Ana"  # type: ignore[union-attr]
        assert {str(i) for i in await employees.direct_report_ids(s, ben.id)} == {org["cy"]}
        assert {str(i) for i in await employees.direct_report_ids(s, uuid.UUID(org["ana"]))} == {org["ben"]}

    # Cy asks for leave: both managers above may decide it, a manager elsewhere can't see it.
    cy_client = await client_as("employee")
    e = (await admin.get(f"{API}/employees/{org['cy']}")).json()
    res = await admin.patch(
        f"{API}/employees/{org['cy']}", json={"version": e["version"], "user_id": cy_client.user_id}
    )
    assert res.status_code == 200, res.text
    req = await cy_client.post(
        f"{API}/calendar/events",
        json={
            "title": "Holiday",
            "event_type_category_id": await category_id("event_type", "leave"),
            "all_day": True,
            "start_date": "2026-11-16",
            "end_date": "2026-11-17",
        },
    )
    assert req.status_code == 201, req.text
    for manager in (org["ben_client"], org["ana_client"]):
        assert [p["title"] for p in (await manager.get(f"{API}/calendar/leave/pending")).json()] == ["Holiday"]
    decided = await org["ben_client"].post(f"{API}/calendar/events/{req.json()['id']}/decision", json={"approve": True})
    assert decided.status_code == 200 and decided.json()["status"] == "approved"


async def test_department_rules(admin, org) -> None:  # type: ignore[no-untyped-def]
    # No cycles.
    res = await admin.patch(f"{API}/departments/{org['eng']}", json={"parent_id": org["backend"]})
    assert res.status_code == 422 and "itself" in res.text
    # Hires, contractors and freelancers can't manage; a manager can't become one.
    contractor = await category_id("employment_type", "contractor")
    e = (await admin.get(f"{API}/employees/{org['ben']}")).json()
    res = await admin.patch(
        f"{API}/employees/{org['ben']}", json={"version": e["version"], "employment_type_category_id": contractor}
    )
    assert res.status_code == 422 and "Backend" in res.text
    # A department with members or sub-departments can't be deleted; an empty one can.
    assert (await admin.delete(f"{API}/departments/{org['eng']}")).status_code == 409
    empty = await department(admin, name="Empty")
    assert (await admin.delete(f"{API}/departments/{empty['id']}")).status_code == 204


async def test_manager_sees_and_records_their_groups_payments(finance, org) -> None:  # type: ignore[no-untyped-def]
    ana = org["ana_client"]
    # Without asking for anyone: the whole group's payments (Ana, Ben, Cy), not Dee's.
    listed = (await ana.get(PE)).json()["items"]
    assert sorted(Decimal(i["amount"]) for i in listed) == [5000, 6000, 10000]
    totals = (await ana.get(f"{PE}/totals")).json()
    assert Decimal(totals["received"]) == 21000
    me = (await ana.get(f"{API}/auth/me")).json()
    assert me["permissions"]["payments.create"] == "department"

    party = (await finance.get(f"{API}/parties", params={"q": "Customer ABC"})).json()["items"][0]["id"]
    # A receipt split between members: recorded and submitted like finance would.
    split = await receipt_body(
        party_id=party,
        amount="1000.00",
        allocations=[{"employee_id": org["ben"], "percent": "50"}, {"employee_id": org["cy"], "percent": "50"}],
    )
    done = await create_and_submit(ana, split)
    assert done["status"] == "submitted"
    # Someone outside the group: refused.
    outside = await ana.post(
        PE,
        json=await receipt_body(
            party_id=party, amount="500.00", allocations=[{"employee_id": org["dee"], "percent": "100"}]
        ),
    )
    assert outside.status_code == 422 and "Dee" in outside.text
    expense = await expense_body(employee_id=org["dee"])
    assert (await ana.post(PE, json=expense)).status_code == 422
    untagged = await ana.post(PE, json=await expense_body())
    assert untagged.status_code == 422
    tagged = await ana.post(PE, json=await expense_body(employee_id=org["cy"]))
    assert tagged.status_code == 201, tagged.text
    # Their own salary is finance's.
    ana_party = (await finance.get(f"{API}/employees/{org['ana']}")).json()["party_id"]
    own_salary = await ana.post(
        PE,
        json={
            **await expense_body(),
            "purpose_category_id": await category_id("payment_purpose", "employee_salary"),
            "party_id": ana_party,
            "category_id": None,
        },
    )
    assert own_salary.status_code == 422
    # Dee's payment can't be read, cancelled or amended.
    dee_pay = next(i for i in (await finance.get(PE)).json()["items"] if Decimal(i["amount"]) == 8000)
    assert (await ana.get(f"{PE}/{dee_pay['id']}")).status_code == 404
    cancel = await ana.post(f"{PE}/{dee_pay['id']}/cancel", json={"reason": "Wrong amount"}, headers=idem())
    assert cancel.status_code == 404


async def test_manager_edits_members_records(org) -> None:  # type: ignore[no-untyped-def]
    ana, ben = org["ana_client"], org["ben_client"]
    cy = (await ana.get(f"{API}/employees/{org['cy']}")).json()
    res = await ana.patch(f"{API}/employees/{org['cy']}", json={"version": cy["version"], "job_title": "Engineer"})
    assert res.status_code == 200 and res.json()["job_title"] == "Engineer"
    cy = res.json()
    # Moving within their own departments only; sign-ins and employment type stay with administrators.
    move = await ana.patch(f"{API}/employees/{org['cy']}", json={"version": cy["version"], "department_id": org["eng"]})
    assert move.status_code == 200
    cy = move.json()
    assert (
        await ana.patch(f"{API}/employees/{org['cy']}", json={"version": cy["version"], "department_id": org["sales"]})
    ).status_code == 403
    assert (
        await ana.patch(f"{API}/employees/{org['cy']}", json={"version": cy["version"], "user_id": None})
    ).status_code == 403
    dee = await ana.get(f"{API}/employees/{org['dee']}")
    assert dee.status_code == 404
    assert (await ana.patch(f"{API}/employees/{org['dee']}", json={"version": 1, "job_title": "x"})).status_code == 404
    ana_rec = await ben.get(f"{API}/employees/{org['ana']}")
    assert ana_rec.status_code == 404  # not upward
    me = (await ana.get(f"{API}/employees/me")).json()
    assert (
        await ana.patch(f"{API}/employees/{org['ana']}", json={"version": me["version"], "job_title": "Boss"})
    ).status_code == 404


async def test_group_dashboard(admin, org) -> None:  # type: ignore[no-untyped-def]
    d = (await org["ana_client"].get(f"{API}/dashboard/department")).json()
    assert d["departments"] == ["Engineering"]
    assert (d["current"]["gross_revenue"], d["current"]["salary"]) == ("21000.00", "3078.52")  # 926.67+781.48+1370.37
    assert Decimal(d["contribution"]) == Decimal("21000.00") - Decimal("3078.52")
    assert [m["name"] for m in d["members"]] == ["Ana", "Cy", "Ben"]  # me first, then by net revenue
    assert d["members"][0]["is_me"] and d["members"][1]["department"] == "Backend"
    assert d["months"][-1]["label"] == "Nov 2026"
    backend = (await org["ben_client"].get(f"{API}/dashboard/department")).json()
    assert [m["name"] for m in backend["members"]] == ["Ben", "Cy"]
    assert (await admin.get(f"{API}/dashboard/department")).status_code == 403


async def test_manager_sees_their_groups_project_finances(org) -> None:  # type: ignore[no-untyped-def]
    """Profit on Projects and Project Financials, the group's Project Effectiveness and Overview months."""
    party = await customer("Customer XYZ")
    mine = await project("Backend site", party, [(org["cy"], None)], manager_id=org["cy"])
    theirs = await project("Sales site", party, [(org["dee"], None)], manager_id=org["dee"])
    ana = org["ana_client"]
    rows = (await ana.get(f"{API}/reports/project-profitability")).json()
    assert [r["project_id"] for r in rows] == [mine]
    assert (await ana.get(f"{API}/projects/{mine}/financials")).status_code == 200
    assert (await ana.get(f"{API}/projects/{theirs}/financials")).status_code == 404
    assert (await ana.get(f"{API}/projects/{theirs}/financials/trend")).status_code == 404
    effect = await ana.get(f"{API}/reports/project-effectiveness")
    assert effect.status_code == 200, effect.text
    assert theirs not in {r["project_id"] for r in effect.json()["rows"]}
    assert (
        await ana.get(f"{API}/reports/hired-managers", params={"from": "2026-10-25", "to": "2026-11-24"})
    ).status_code == 200
    group = ",".join([org["ana"], org["ben"], org["cy"]])
    months = await ana.get(f"{API}/reports/monthly-summary", params={"periods": 0, "employee_ids": group})
    assert months.status_code == 200 and Decimal(months.json()["rows"][-1]["income"]) == Decimal("21000"), months.text
    outside = await ana.get(f"{API}/reports/monthly-summary", params={"periods": 0, "employee_ids": org["dee"]})
    assert outside.status_code in (403, 404)
    # A sub-department manager: their own group only.
    ben = org["ben_client"]
    assert [r["project_id"] for r in (await ben.get(f"{API}/reports/project-profitability")).json()] == [mine]


async def test_group_watchlist_and_shares(org, client_as: ClientFactory) -> None:  # type: ignore[no-untyped-def]
    """The Watchlist, Customer & supplier analysis and Income & expenses show a manager their group's."""
    ana = org["ana_client"]
    w = await ana.get(f"{API}/reports/watchlist")
    assert w.status_code == 200, w.text
    group = {org["ana"], org["ben"], org["cy"]}
    for f in w.json()["flags"]:
        assert f["kind"] != "employee" or f["subject_id"] in group
    assert (await ana.get(f"{API}/reports/watchlist/history")).status_code == 200
    assert (await ana.get(f"{API}/reports/watchlist/not-clients")).status_code == 403  # finance teaches the checks
    staff = await client_as("employee")
    assert (await staff.get(f"{API}/reports/watchlist")).status_code == 403

    span = {"direction": "receive", "from": "2026-01-01", "to": "2026-12-31"}
    mine = (await ana.get(f"{API}/reports/party-payments", params=span)).json()
    assert mine["scope"] == "group" and Decimal(mine["total"]) == Decimal("21000"), mine  # not Dee's 8,000
    ben_view = (await org["ben_client"].get(f"{API}/reports/party-payments", params=span)).json()
    assert ben_view["scope"] == "group" and Decimal(ben_view["total"]) == Decimal("15000")
    customers = (await ana.get(f"{API}/reports/customers", params={"periods": 3})).json()
    assert customers["scope"] == "group"
    trends = (await ana.get(f"{API}/reports/trends", params={"kind": "income", "periods": 3})).json()
    assert trends["scope"] == "group"


async def test_staff_see_the_postings_of_their_payments(finance, org, client_as: ClientFactory) -> None:  # type: ignore[no-untyped-def]
    """Journal Entries and General Ledger: an employee sees what their own payments posted, a manager their group's."""
    ana = org["ana_client"]
    page = (await ana.get(f"{API}/journal-entries", params={"page_size": 100})).json()
    assert page["total"] == 3  # Ana's, Ben's and Cy's receipts, not Dee's
    mine = {e["source_id"] for e in page["items"]}
    company = (await finance.get(f"{API}/journal-entries", params={"page_size": 100})).json()
    dee = next(e for e in company["items"] if e["source_type"] == "payment_entry" and e["source_id"] not in mine)
    assert (await ana.get(f"{API}/journal-entries/{dee['id']}")).status_code == 404
    assert (await ana.get(f"{API}/journal-entries/{page['items'][0]['id']}")).status_code == 200
    gl = (await ana.get(f"{API}/reports/general-ledger", params={"from": "2026-01-01", "to": "2026-12-31"})).json()
    assert {r["source_id"] for r in gl["rows"]} == mine
    assert len((await org["ben_client"].get(f"{API}/journal-entries")).json()["items"]) == 2  # Ben and Cy

    staff = await client_as("employee")
    sam = await employee("Sam", user_id=staff.user_id)  # type: ignore[attr-defined]
    await credit(finance, await customer("Customer S"), sam, "100.00")
    own = (await staff.get(f"{API}/journal-entries")).json()
    assert own["total"] == 1 and Decimal(own["items"][0]["total"]) == Decimal("100")
    ledger = (
        await staff.get(f"{API}/reports/general-ledger", params={"from": "2026-01-01", "to": "2026-12-31"})
    ).json()
    assert {r["source_id"] for r in ledger["rows"]} == {own["items"][0]["source_id"]}
    assert (await staff.post(f"{API}/journal-entries", json={})).status_code in (403, 422)  # still can't post


async def test_admins_see_where_access_comes_from(admin, org) -> None:  # type: ignore[no-untyped-def]
    auto = {a["key"]: a for a in (await admin.get(f"{API}/access/automatic")).json()}
    assert "Ana (Engineering)" in auto["department_manager"]["people"]
    assert any(g["key"] == "salary.read" and g["scope"] == "department" for g in auto["department_manager"]["grants"])
    assert any(g["key"] == "payments.read_own" for g in auto["restricted"]["grants"])
    assert "Contractor" in auto["restricted"]["who"]
    access = (await admin.get(f"{API}/employees/{org['ana']}/access")).json()
    assert access["roles"] == ["Employee"] and access["manages"] == ["Engineering"] and access["restricted"] is None
    assert any(g["key"] == "salary.read" and g["scope"] == "department" for g in access["grants"])
    assert (await admin.get(f"{API}/employees/{org['cy']}/access")).json()["signed_in"] is False
    assert (await org["ana_client"].get(f"{API}/access/automatic")).status_code == 403


async def test_restricted_access_is_a_setting_of_the_employment_type(admin, client_as: ClientFactory) -> None:  # type: ignore[no-untyped-def]
    staff = await client_as("employee")
    pat = await employee("Pat Part", user_id=staff.user_id)  # type: ignore[attr-defined]
    types = (await admin.get(f"{API}/categories", params={"group_key": "employment_type"})).json()
    part = next(c for c in types if c["system_key"] == "part_time")
    contractor = next(c for c in types if c["system_key"] == "contractor")
    assert contractor["config"]["restricted_access"] is True
    e = (await admin.get(f"{API}/employees/{pat}")).json()
    moved = await admin.patch(
        f"{API}/employees/{pat}", json={"version": e["version"], "employment_type_category_id": part["id"]}
    )
    assert moved.status_code == 200, moved.text
    assert (await staff.get(f"{API}/auth/me")).json()["restricted_access"] is False
    switched = await admin.patch(
        f"{API}/categories/{part['id']}", json={"version": part["version"], "config": {"restricted_access": True}}
    )
    assert switched.status_code == 200, switched.text
    assert (await staff.get(f"{API}/auth/me")).json()["restricted_access"] is True
    access = (await admin.get(f"{API}/employees/{pat}/access")).json()
    assert access["restricted"] == "Employment type Part-Time"


async def test_ask_offers_a_manager_their_groups_figures(org) -> None:  # type: ignore[no-untyped-def]
    from app.modules.auth.api import user_grants
    from app.modules.auth.deps import CurrentUser
    from app.modules.reporting import ask
    from app.modules.reporting.aitext import Masker

    tools = {t["name"] for t in (await org["ana_client"].get(f"{API}/reports/ask/setup")).json()["tools"]}
    assert {"group_overview", "group_person", "group_money", "group_watchlist"} <= tools
    assert "money_by_period" not in tools  # not the company's
    async with SessionLocal() as s:
        user_id = (await employees.get(s, uuid.UUID(org["ana"]))).user_id
        assert user_id is not None
        user = CurrentUser(user_id, "ana@example.com", "Ana", uuid.uuid4(), await user_grants(s, user_id))
        staff = await employees.active_in(s)
        masker = Masker((e.id, e.full_name) for e in staff)
        ctx = ask.Ctx(s, user, date(2026, 11, 10), "USD", masker)
        overview = await ask._group_overview(ctx, {})
        assert "Engineering" in overview and "Dee" not in overview and "21,000.00" in overview
        money = await ask._group_money(ctx, {"date_from": "2026-01-01", "date_to": "2026-12-31"})
        assert "21,000.00" in money
        cy = masker.label(uuid.UUID(org["cy"]))
        assert f"{cy}, per salary period" in await ask._group_person(ctx, {"person": cy})
        try:
            await ask._group_person(ctx, {"person": masker.label(uuid.UUID(org["dee"]))})
            raise AssertionError("Dee is outside the group")
        except ValueError:
            pass


async def test_a_manager_gets_a_weekly_brief_on_their_group(  # type: ignore[no-untyped-def]
    org, admin: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select

    from app.modules.ai import api as ai_api
    from app.modules.ai import service as ai_service
    from app.modules.calendar.models import Notification
    from app.modules.reporting import api as reporting
    from tests.test_ai_plans import use_ai
    from tests.test_company_brief import FakeAi

    fake = FakeAi()
    monkeypatch.setattr(ai_service, "complete_json", fake)
    monkeypatch.setattr(ai_api, "complete_json", fake)
    ana = org["ana_client"]
    empty = (await ana.get(f"{API}/reports/brief/group")).json()
    assert empty["content"] is None and empty["ai_ready"] is False
    assert (await ana.post(f"{API}/reports/brief/group")).status_code == 422
    assert (await admin.get(f"{API}/reports/brief/group")).status_code == 422  # finance names the manager

    await use_ai(admin)
    assert (await ana.post(f"{API}/reports/brief/group")).status_code == 200
    b = (await ana.get(f"{API}/reports/brief/group")).json()
    assert b["error"] is None and b["content"]["headline"], b
    assert b["content"]["changes"][0]["links"][0]["label"] == "Customer ABC"
    [(which, read)] = fake.asked
    assert which == "brief" and "Engineering" in read and "[C1] Customer ABC" in read
    assert "21,000" in read and "29,000" not in read  # the group's money, never the company's
    assert not {"Ana", "Ben", "Cy", "Dee"} & set(re.findall(r"\b[A-Z][a-z]+\b", read))  # names masked
    assert "Cy" in (b["facts"] or "")  # what it read, names put back for the manager
    assert (await admin.get(f"{API}/reports/brief")).json()["content"] is None  # not the Company Brief

    assert await reporting.weekly_group_briefs() == 1  # Ben's; Ana's is made already
    async with SessionLocal() as s:
        told = list((await s.execute(select(Notification).where(Notification.kind == "group_brief"))).scalars())
    assert {str(n.user_id) for n in told} == {ana.user_id, org["ben_client"].user_id}  # type: ignore[attr-defined]
    assert (await org["ben_client"].get(f"{API}/reports/brief/group")).json()["content"] is not None

    # Finance and administrators open any manager's; a manager only their own.
    listed = {m["name"]: m for m in (await admin.get(f"{API}/reports/brief/groups")).json()}
    assert set(listed) == {"Ana", "Ben"} and listed["Ana"]["departments"] == ["Engineering"]
    assert listed["Ana"]["headline"] and listed["Ana"]["latest_week"] == "2026-11-09"
    theirs = (await admin.get(f"{API}/reports/brief/group", params={"manager_id": org["ana"]})).json()
    assert theirs["content"]["headline"] == b["content"]["headline"]
    assert (await admin.get(f"{API}/reports/brief/group", params={"manager_id": org["dee"]})).status_code == 404
    assert (await ana.get(f"{API}/reports/brief/group", params={"manager_id": org["ben"]})).status_code == 403
    assert (await ana.get(f"{API}/reports/brief/groups")).status_code == 403


async def test_a_manager_reviews_their_whole_group_and_sees_what_waits(  # type: ignore[no-untyped-def]
    org, admin: httpx.AsyncClient
) -> None:
    from datetime import UTC, datetime

    from app.modules.work_reports.models import WorkReport

    # Cy is in Backend, inside Engineering: Ben reviewed him, and now Ana, who manages the whole group, does too.
    ben = (await admin.get(f"{API}/employees/{org['ben']}")).json()
    res = await admin.patch(
        f"{API}/employees/{org['ben']}", json={"version": ben["version"], "weekly_report": "required"}
    )
    assert res.status_code == 200, res.text
    old = datetime(2026, 10, 1, tzinfo=UTC)
    async with SessionLocal() as s:
        cy = WorkReport(
            employee_id=uuid.UUID(org["cy"]),
            week_start=date(2026, 11, 2),
            status="submitted",
            submitted_at=old,
            need_help=True,
            blockers="Stuck on the API",
            created_at=old,
        )
        dee = WorkReport(employee_id=uuid.UUID(org["dee"]), week_start=date(2026, 11, 2), status="submitted")
        s.add_all([cy, dee])
        await s.commit()
        cy_id, dee_id = cy.id, dee.id

    ana = org["ana_client"]
    d = (await ana.get(f"{API}/dashboard/department")).json()
    assert d["reports_week"] == "2026-11-02"
    assert d["reports_missing"] == ["Ben"]  # owes one, wrote none; Cy wrote his; Dee isn't in the group
    assert d["reports_unreviewed"] == 1 and d["reports_help_open"] == 1

    detail = (await ana.get(f"{API}/work-reports/{cy_id}")).json()
    assert detail["can_review"] is True
    assert (await ana.get(f"{API}/work-reports/{dee_id}")).status_code == 404
    team = (await ana.get(f"{API}/work-reports/team", params={"week": "2026-11-02"})).json()
    assert {r["employee_name"] for r in team["rows"]} == {"Ben"}  # who owes reports; Cy's is read through his page
    res = await ana.post(f"{API}/work-reports/{cy_id}/review", json={"rating": 4})
    assert res.status_code == 200, res.text
    assert (await ana.get(f"{API}/dashboard/department")).json()["reports_unreviewed"] == 0
    assert (await ana.get(f"{API}/employees/{org['cy']}")).json()["reviewed_by_me"] is True
