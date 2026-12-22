"""Managers over time (the department share split by their dated terms, kept when they leave), group targets on the
dashboard, the Watchlist and the Group Brief, and the monthly group report (reporting/group_month.py).

The salary cycle starts on the 25th: "Nov 2026" runs Oct 25 – Nov 24, and today is Nov 10."""

from datetime import date
from decimal import Decimal

import httpx
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.calendar.models import Notification
from tests.factories import customer, employee, receipt_body
from tests.test_department_managers import department, finance, flat_formula, org, place, today  # noqa: F401
from tests.test_payments import create_and_submit
from tests.test_salary import board, expense_body, period

API = "/api/v1"
D = Decimal


async def paid(books: httpx.AsyncClient, party: str, who: str, amount: str, on: str) -> None:
    await create_and_submit(
        books,
        await receipt_body(
            party_id=party, amount=amount, posting_date=on, allocations=[{"employee_id": who, "percent": "100"}]
        ),
    )


async def test_a_replaced_or_leaving_manager_keeps_the_share_they_earned(
    admin: httpx.AsyncClient,
    finance: httpx.AsyncClient,  # noqa: F811
) -> None:
    res = await admin.put(f"{API}/settings/salary-cycle", json={"salary_cycle_start_day": 25})
    assert res.status_code == 200, res.text
    first, second, worker = await employee("First Lead"), await employee("Second Lead"), await employee("Worker")
    ten = await flat_formula(admin, "Ops 10%", "0.10")
    ops = await department(admin, name="Ops", manager_employee_id=first, share_formula_id=ten)
    await place(admin, worker, ops["id"])
    party = await customer("Ops Customer")
    await paid(finance, party, worker, "1000.00", "2026-10-30")  # First Lead's time
    await paid(finance, party, worker, "3000.00", "2026-11-08")  # Second Lead's time
    terms = (await admin.get(f"{API}/departments/{ops['id']}/managers")).json()
    assert [(t["manager_name"], t["start_date"], t["end_date"]) for t in terms] == [
        ("First Lead", "2026-10-25", None)  # a department's first manager starts with the salary period
    ]

    later = {"manager_employee_id": second, "manager_from": "2026-11-20"}
    assert (await admin.patch(f"{API}/departments/{ops['id']}", json=later)).status_code == 422  # not ahead
    handover = {"manager_employee_id": second, "manager_from": "2026-11-05"}
    res = await admin.patch(f"{API}/departments/{ops['id']}", json=handover)
    assert res.status_code == 200, res.text
    terms = (await admin.get(f"{API}/departments/{ops['id']}/managers")).json()
    assert [(t["manager_name"], t["start_date"], t["end_date"]) for t in terms] == [
        ("Second Lead", "2026-11-05", None),
        ("First Lead", "2026-10-25", "2026-11-04"),
    ]
    nov = await period(admin, "Nov 2026")
    rows = await board(finance, nov["id"])
    assert D(rows["First Lead"]["department_amount"]) == D("100.00")  # 10% of the 1,000 in their time
    assert D(rows["Second Lead"]["department_amount"]) == D("300.00")

    # First Lead leaves: what they earned stays theirs. Second Lead leaves on Nov 9: revenue after it isn't theirs,
    # and Ops has no manager until another is chosen.
    for who, last in ((first, "2026-11-06"), (second, "2026-11-09")):
        e = (await admin.get(f"{API}/employees/{who}")).json()
        res = await admin.patch(
            f"{API}/employees/{who}", json={"version": e["version"], "status": "terminated", "end_date": last}
        )
        assert res.status_code == 200, res.text
    await paid(finance, party, worker, "2000.00", "2026-11-10")
    rows = await board(finance, nov["id"])
    assert D(rows["First Lead"]["department_amount"]) == D("100.00")
    assert D(rows["Second Lead"]["department_amount"]) == D("300.00")
    depts = {d["name"]: d for d in (await admin.get(f"{API}/departments")).json()}
    assert depts["Ops"]["manager_employee_id"] is None
    terms = (await admin.get(f"{API}/departments/{ops['id']}/managers")).json()
    assert terms[0]["end_date"] == "2026-11-09"

    # Closing the period freezes it; the leavers are still owed it.
    clock.freeze(date(2026, 11, 25))
    assert (await finance.post(f"{API}/salary-periods/{nov['id']}/close")).status_code == 200
    rows = await board(finance, nov["id"])
    assert D(rows["First Lead"]["department_amount"]) == D("100.00") and rows["First Lead"]["frozen"]
    assert D(rows["Second Lead"]["department_amount"]) == D("300.00")


async def test_targets_show_on_the_dashboard_and_the_watchlist(org, admin: httpx.AsyncClient) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    ana, ben = org["ana_client"], org["ben_client"]
    d = (await ana.get(f"{API}/dashboard/department")).json()
    assert d["target_revenue"] is None and D(d["period_elapsed"]) == D("0.5484")  # 17 of 31 days
    assert (await ana.put(f"{API}/departments/{org['eng']}/target", json={"revenue": "1"})).status_code == 403

    # Ana's group has 21,000 so far. 30,000 is on track; 60,000 is behind; Backend's 100,000 is far behind.
    res = await admin.put(f"{API}/departments/{org['eng']}/target", json={"revenue": "30000", "contribution": "1"})
    assert res.status_code == 200, res.text
    assert D(res.json()["target_revenue"]) == D(30000)
    d = (await ana.get(f"{API}/dashboard/department")).json()
    assert D(d["target_revenue"]) == D(30000) and D(d["target_contribution"]) == D(1)
    flags = [f for f in (await admin.get(f"{API}/reports/watchlist")).json()["flags"] if f["kind"] == "group"]
    assert flags == []

    await admin.put(f"{API}/departments/{org['eng']}/target", json={"revenue": "60000"})  # replaces this period's
    await admin.put(f"{API}/departments/{org['backend']}/target", json={"revenue": "100000"})
    flags = {
        (f["subject"], f["code"], f["severity"])
        for f in (await admin.get(f"{API}/reports/watchlist")).json()["flags"]
        if f["kind"] == "group"
    }
    assert flags == {
        ("Ana's group (Engineering)", "behind_revenue", "medium"),
        ("Ben's group (Backend)", "behind_revenue", "high"),
    }
    mine = {f["subject"] for f in (await ana.get(f"{API}/reports/watchlist")).json()["flags"] if f["kind"] == "group"}
    assert mine == {"Ana's group (Engineering)", "Ben's group (Backend)"}  # Backend is inside her group
    theirs = {f["subject"] for f in (await ben.get(f"{API}/reports/watchlist")).json()["flags"] if f["kind"] == "group"}
    assert theirs == {"Ben's group (Backend)"}


async def test_the_monthly_group_report(org, admin: httpx.AsyncClient, finance: httpx.AsyncClient) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    ana = org["ana_client"]
    await admin.put(f"{API}/departments/{org['eng']}/target", json={"revenue": "30000"})
    m = (await ana.get(f"{API}/reports/group-month")).json()  # nothing closed yet: this period
    assert m["manager_name"] == "Ana" and m["departments"] == ["Engineering"] and m["closed"] is False
    assert D(m["current"]["revenue"]) == D(21000) and D(m["target_revenue"]) == D(30000)
    assert [x["name"] for x in m["members"]] == ["Ana", "Cy", "Ben"]  # the manager first, then by net
    assert all(x["name"] != "Dee" for x in m["members"])
    assert m["periods"][0]["label"] == "Nov 2026"

    assert (await admin.get(f"{API}/reports/group-month")).status_code == 422  # finance names the manager
    theirs = (await admin.get(f"{API}/reports/group-month", params={"manager_id": org["ana"]})).json()
    assert D(theirs["current"]["revenue"]) == D(21000)
    assert (await ana.get(f"{API}/reports/group-month", params={"manager_id": org["ben"]})).status_code == 403

    # An office bill split between Ana and Cy lowers their net revenue, and so their salary, like a tagged expense.
    before, dash = m, (await ana.get(f"{API}/dashboard/department")).json()
    body = {**await expense_body(org["ana"], "600", on="2026-11-05"), "employee_id": None}
    split = [{"employee_id": org["ana"], "percent": "50"}, {"employee_id": org["cy"], "percent": "50"}]
    await create_and_submit(finance, {**body, "allocations": split})
    m = (await ana.get(f"{API}/reports/group-month")).json()
    cur, was = m["current"], before["current"]
    assert D(cur["expenses"]) == D(was["expenses"]) + 600 and D(cur["net"]) == D(was["net"]) - 600
    saved = D(was["salary"]) - D(cur["salary"])
    assert saved > 0 and D(cur["contribution"]) == D(was["contribution"]) - 600 + saved
    ana_row = next(x for x in m["members"] if x["name"] == "Ana")
    assert D(ana_row["expenses"]) == D(next(x for x in before["members"] if x["name"] == "Ana")["expenses"]) + 300
    after = (await ana.get(f"{API}/dashboard/department")).json()
    assert D(after["contribution"]) == D(dash["contribution"]) - 600 + saved == D(cur["contribution"])
    assert D(after["current"]["salary"]) == D(dash["current"]["salary"]) - saved

    # Closing the period tells each manager their group's month is ready, and it becomes the default.
    clock.freeze(date(2026, 11, 25))
    nov = await period(finance, "Nov 2026")
    for p in sorted((await finance.get(f"{API}/salary-periods")).json(), key=lambda p: p["start_date"]):
        if p["status"] == "open" and p["end_date"] <= "2026-11-24":  # periods close in order
            assert (await finance.post(f"{API}/salary-periods/{p['id']}/close")).status_code == 200
    async with SessionLocal() as s:
        told = list((await s.execute(select(Notification).where(Notification.kind == "group_month"))).scalars())
    told = [n for n in told if n.link == f"/reports/group-month?period_id={nov['id']}"]
    assert {str(n.user_id) for n in told} == {ana.user_id, org["ben_client"].user_id}  # type: ignore[attr-defined]
    m = (await ana.get(f"{API}/reports/group-month")).json()
    assert m["period_id"] == nov["id"] and m["closed"] is True and D(m["current"]["revenue"]) == D(21000)
