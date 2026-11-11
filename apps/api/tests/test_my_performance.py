"""My performance (Reports → My Performance): an employee's own report. Their own money in full; customers and
projects only by their state; their Watchlist findings without finance's notes or team comparisons. Given through
Settings → Roles (reports.my_performance)."""

import json
import uuid
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest

from app.core import clock
from app.core.db import SessionLocal
from app.modules.reporting.models import WatchlistFinding
from tests.conftest import ClientFactory
from tests.factories import customer, employee, project, receipt_body
from tests.test_payments import create_and_submit

D = Decimal
API = "/api/v1"
ME = f"{API}/reports/me/performance"
TODAY = date(2026, 11, 10)


@pytest.fixture(autouse=True)
def frozen() -> Iterator[None]:
    clock.freeze(TODAY)
    yield
    clock.freeze(None)


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


async def history(client_as: ClientFactory) -> tuple[httpx.AsyncClient, httpx.AsyncClient, str]:
    """Employee B brought in revenue until 100 days ago, from one customer on one project; a colleague's revenue
    from another customer must never show in B's report."""
    finance = await client_as("finance_manager")
    me = await client_as("employee")
    b = await employee("Employee B", user_id=me.user_id)  # type: ignore[attr-defined]
    other = await employee("Colleague C")
    gone = await customer("Gone Co")
    busy = await customer("Busy Co")
    mine = await project("Gone App", gone, [(b, D(100))])
    theirs = await project("Busy App", busy, [(other, D(100))])
    for d in (190, 160, 130, 100):
        await create_and_submit(
            finance, await receipt_body(party_id=gone, project_id=mine, posting_date=ago(d), amount="2000.00")
        )
    for d in (60, 30, 5):
        await create_and_submit(
            finance, await receipt_body(party_id=busy, project_id=theirs, posting_date=ago(d), amount="9000.00")
        )
    return finance, me, b


async def test_an_employee_sees_their_own_performance(client_as: ClientFactory) -> None:
    finance, me, b = await history(client_as)
    await finance.get(f"{API}/reports/watchlist")  # records today's findings: B has had no revenue for 90 days
    flag = next(f for f in (await finance.get(f"{API}/reports/watchlist")).json()["flags"] if f["code"] == "no_revenue")
    await finance.post(
        f"{API}/reports/watchlist/findings/{flag['finding_id']}", json={"action": "seen", "note": "Private note"}
    )
    async with SessionLocal() as s:  # a team comparison, which would reveal colleagues' figures
        s.add(
            WatchlistFinding(
                key=f"employee:below_team:{b}",
                kind="employee",
                code="below_team",
                severity="low",
                subject_id=uuid.UUID(b),
                subject="Employee B",
                title="Far below the team",
                detail="Under a quarter of the team's middle figure (12,000.00)",
                href="/employees",
                first_seen=TODAY,
                last_seen=TODAY,
            )
        )
        await s.commit()

    res = await me.get(ME)
    assert res.status_code == 200, res.text
    r = res.json()
    assert r["name"] == "Employee B" and r["shows_salary"] is True
    assert D(r["revenue_12"]) == 8000 and D(r["last_90"]) == 0 and D(r["previous_90"]) == 6000
    [proj] = r["projects"]
    assert (proj["project"], proj["customer"], proj["customer_status"], proj["lapsed"]) == (
        "Gone App",
        "Gone Co",
        "gone",
        True,
    )
    assert r["customers"] == 1

    titles = [s["title"] for s in r["signals"]]
    assert "Gone Co hasn't paid for over 3 months" in titles
    assert "Gone App has had no income for 3 months" in titles
    assert any(s["kind"] == "you" and "No revenue" in s["title"] for s in r["signals"])
    assert "Far below the team" not in titles
    assert [h["code"] for h in r["history"]] == ["no_revenue"]  # their own past and present findings, not below_team

    # Nothing about colleagues or company totals, and none of finance's notes.
    text = json.dumps(r)
    for secret in ("Busy Co", "Busy App", "Colleague C", "27000", "Private note", "acted_by", "note"):
        assert secret not in text, secret


async def test_given_and_taken_away_under_settings_roles(client_as: ClientFactory) -> None:
    admin = await client_as("admin")
    catalog = {p["key"]: p for p in (await admin.get(f"{API}/permissions")).json()}
    assert catalog["reports.my_performance"]["scopes"] == ["own"]
    assert catalog["reports.my_performance"]["group"] == "Reports"

    roles = {r["key"]: r for r in (await admin.get(f"{API}/roles")).json()}
    assert roles["employee"]["grants"]["reports.my_performance"] == "own"
    assert roles["project_manager"]["grants"]["reports.my_performance"] == "own"

    me = await client_as("employee")
    await employee("Employee E", user_id=me.user_id)  # type: ignore[attr-defined]
    assert (await me.get(ME)).status_code == 200

    grants = {k: v for k, v in roles["employee"]["grants"].items() if k != "reports.my_performance"}
    res = await admin.patch(f"{API}/roles/{roles['employee']['id']}", json={"grants": grants})
    assert res.status_code == 200, res.text
    assert (await me.get(ME)).status_code == 403


async def test_without_an_employee_record_there_is_nothing_to_show(client_as: ClientFactory) -> None:
    admin = await client_as("admin")  # every permission, but no employee record
    assert (await admin.get(ME)).status_code == 404


async def test_without_salary_access_salary_is_left_out(client_as: ClientFactory) -> None:
    admin = await client_as("admin")
    roles = {r["key"]: r for r in (await admin.get(f"{API}/roles")).json()}
    grants = {k: v for k, v in roles["employee"]["grants"].items() if k != "salary.read"}
    await admin.patch(f"{API}/roles/{roles['employee']['id']}", json={"grants": grants})
    me = await client_as("employee")
    await employee("Employee S", user_id=me.user_id)  # type: ignore[attr-defined]
    r = (await me.get(ME)).json()
    assert r["shows_salary"] is False and r["salary_12"] is None and r["contribution_12"] is None
    assert all(D(m["salary"]) == 0 for m in r["months"])


async def test_incidents_that_concern_them_without_the_company_amounts(client_as: ClientFactory) -> None:
    finance = await client_as("finance_manager")
    me = await client_as("employee")
    b = await employee("Employee B", user_id=me.user_id)  # type: ignore[attr-defined]
    other = await employee("Colleague C")
    big = await customer("Big Co")
    busy = await customer("Busy Co")
    mine = await project("Big App", big, [(b, D(100))])
    theirs = await project("Busy App", busy, [(other, D(100))])
    for d, amount in ((300, "500.00"), (250, "500.00"), (200, "500.00"), (10, "20000.00")):
        await create_and_submit(
            finance, await receipt_body(party_id=big, project_id=mine, posting_date=ago(d), amount=amount)
        )
    for d, amount in ((300, "900.00"), (250, "900.00"), (200, "900.00"), (3, "60000.00")):
        await create_and_submit(
            finance, await receipt_body(party_id=busy, project_id=theirs, posting_date=ago(d), amount=amount)
        )
    flags = (await finance.get(f"{API}/reports/watchlist")).json()["flags"]  # records today's findings
    assert {f["subject"] for f in flags if f["code"] == "unusual_payment"} == {"Big Co", "Busy Co"}

    r = (await me.get(ME)).json()
    incidents = [s for s in r["signals"] if s["kind"] == "incident"]
    assert [s["title"] for s in incidents] == ["Unusually large payment from Big Co"]
    assert incidents[0]["since"] == ago(10)
    text = json.dumps(r["signals"])
    for secret in ("20,000", "20000", "500.00", "Busy Co", "60,000"):
        assert secret not in text, secret
