"""The Watchlist remembers its findings (reporting/findings.py), notifies about new serious ones, and the analysis
pages built on it: one employee in depth, and brokers."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import worker
from app.core import clock
from app.core.db import SessionLocal
from app.modules.calendar.models import Notification
from app.modules.employees.models import Department, Employee
from app.modules.reporting import findings
from tests.conftest import ClientFactory
from tests.factories import customer, employee, project, receipt_body
from tests.test_payments import create_and_submit

D = Decimal
API = "/api/v1"
TODAY = date(2026, 11, 10)


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


@pytest.fixture(autouse=True)
def frozen() -> Iterator[None]:
    clock.freeze(TODAY)
    yield
    clock.freeze(None)


# ---- memory, driven directly -------------------------------------------------------------------------


@dataclass
class F:
    severity: str
    kind: str = "customer"
    code: str = "late"
    subject_id: uuid.UUID | None = None
    subject: str = "Late Co"
    title: str = "No payment for 70 days"
    detail: str = "..."
    usual: Decimal | None = None
    now: Decimal | None = None
    href: str = "/parties/x"


async def sync(flags: list[F], day: date) -> dict[str, findings.Current]:
    async with SessionLocal() as s:
        out = await findings.sync(s, flags, day)
        await s.commit()
        return out


async def act(action: str, finding_id: uuid.UUID, day: date, days: int | None = None) -> None:
    from tests.conftest import create_user

    actor = uuid.UUID(await create_user(f"{uuid.uuid4().hex[:8]}@example.com", "finance_manager"))
    async with SessionLocal() as s:
        await findings.act(s, finding_id=finding_id, action=action, days=days, note=None, actor_id=actor, today=day)  # type: ignore[arg-type]
        await s.commit()


async def test_a_finding_is_remembered_from_the_day_it_appeared() -> None:
    sid = uuid.uuid4()
    first = (await sync([F("medium", subject_id=sid)], TODAY)).popitem()[1]
    later = (
        await sync([F("medium", subject_id=sid, title="No payment for 75 days")], TODAY + timedelta(days=5))
    ).popitem()[1]
    assert later.row.id == first.row.id and later.row.first_seen == TODAY and later.row.title.endswith("75 days")


async def test_snoozed_comes_back_when_it_runs_out_or_gets_worse() -> None:
    sid = uuid.uuid4()
    row = (await sync([F("low", subject_id=sid)], TODAY)).popitem()[1].row
    await act("snooze", row.id, TODAY, days=7)
    assert (await sync([F("low", subject_id=sid)], TODAY + timedelta(days=3))).popitem()[1].row.status == "snoozed"
    assert (await sync([F("low", subject_id=sid)], TODAY + timedelta(days=7))).popitem()[1].row.status == "open"

    await act("seen", row.id, TODAY + timedelta(days=8))
    assert (await sync([F("low", subject_id=sid)], TODAY + timedelta(days=9))).popitem()[1].row.status == "seen"
    assert (await sync([F("high", subject_id=sid)], TODAY + timedelta(days=10))).popitem()[1].row.status == "open"


async def test_what_goes_away_is_resolved_and_a_return_is_a_new_finding() -> None:
    sid = uuid.uuid4()
    gone = (await sync([F("medium", subject_id=sid)], TODAY)).popitem()[1].row
    await sync([], TODAY + timedelta(days=1))
    back = (await sync([F("medium", subject_id=sid)], TODAY + timedelta(days=20))).popitem()[1]
    assert back.row.id != gone.id and back.earlier == 1
    async with SessionLocal() as s:
        rows = await findings.history(s, subject_id=sid)
    assert [(r.first_seen, r.resolved_on) for r in rows] == [
        (TODAY + timedelta(days=20), None),
        (TODAY, TODAY + timedelta(days=1)),
    ]


# ---- through the API -----------------------------------------------------------------------------


async def quiet_history() -> dict[str, str]:
    """An employee who brought in revenue until 100 days ago: a serious finding (no revenue for 90 days)."""
    from tests.conftest import create_user

    fin_id = await create_user("fin@example.com", "finance_manager")
    from tests.conftest import login, new_client

    finance = new_client()
    await login(finance, "fin@example.com")
    b = await employee("Employee B")
    client = await customer("Gone Co")
    proj = await project("Gone App", client, [(b, D(100))])
    for d in (190, 160, 130, 100):
        await create_and_submit(
            finance, await receipt_body(party_id=client, project_id=proj, posting_date=ago(d), amount="2000.00")
        )
    return {"b": b, "finance_id": fin_id, "client": client, "project": proj, "finance": finance}  # type: ignore[dict-item]


async def test_seen_and_snoozed_through_the_page(client_as: ClientFactory) -> None:
    data = await quiet_history()
    finance = data["finance"]
    flag = next(f for f in (await finance.get(f"{API}/reports/watchlist")).json()["flags"] if f["code"] == "no_revenue")  # type: ignore[attr-defined]
    assert flag["state"] == "open" and flag["first_seen"] == TODAY.isoformat() and flag["earlier"] == 0
    assert flag["href"] == f"/employees/{data['b']}/analysis"

    res = await finance.post(
        f"{API}/reports/watchlist/findings/{flag['finding_id']}", json={"action": "seen", "note": "On leave"}
    )  # type: ignore[attr-defined]
    assert res.status_code == 200, res.text
    again = next(
        f for f in (await finance.get(f"{API}/reports/watchlist")).json()["flags"] if f["code"] == "no_revenue"
    )  # type: ignore[attr-defined]
    assert again["state"] == "seen" and again["note"] == "On leave" and again["acted_by"]

    bad = await finance.post(
        f"{API}/reports/watchlist/findings/{flag['finding_id']}", json={"action": "snooze", "days": 0}
    )  # type: ignore[attr-defined]
    assert bad.status_code == 422
    history = (await finance.get(f"{API}/reports/watchlist/history", params={"subject_id": data["b"]})).json()  # type: ignore[attr-defined]
    assert [h["status"] for h in history] == ["seen"]

    employee_client = await client_as("employee")
    assert (await employee_client.get(f"{API}/reports/watchlist/history")).status_code == 403
    assert (
        await employee_client.post(f"{API}/reports/watchlist/findings/{flag['finding_id']}", json={"action": "seen"})
    ).status_code == 403
    await finance.aclose()  # type: ignore[attr-defined]


async def test_new_serious_findings_notify_finance_once() -> None:
    data = await quiet_history()
    assert await worker.nightly_watchlist_job() >= 1
    assert await worker.nightly_watchlist_job() == 0  # already told
    async with SessionLocal() as s:
        sent = list((await s.execute(select(Notification).where(Notification.kind == "watchlist"))).scalars())
    to_finance = [n for n in sent if str(n.user_id) == data["finance_id"]]
    assert len(to_finance) == 1 and "Employee B" in (to_finance[0].body or "")
    await data["finance"].aclose()  # type: ignore[attr-defined]


async def test_a_department_manager_is_told_about_their_groups_findings(client_as: ClientFactory) -> None:
    data = await quiet_history()
    lead_client = await client_as("employee")
    lead = await employee("Lena Lead", user_id=lead_client.user_id)  # type: ignore[attr-defined]
    other_client = await client_as("employee")
    other = await employee("Omar Other", user_id=other_client.user_id)  # type: ignore[attr-defined]
    async with SessionLocal() as s:
        mine = Department(name="Delivery", manager_employee_id=uuid.UUID(lead))
        theirs = Department(name="Elsewhere", manager_employee_id=uuid.UUID(other))
        s.add_all([mine, theirs])
        await s.flush()
        (await s.get(Employee, uuid.UUID(data["b"]))).department_id = mine.id  # type: ignore[union-attr]
        await s.commit()
    assert await worker.nightly_watchlist_job() >= 1
    async with SessionLocal() as s:
        sent = list((await s.execute(select(Notification).where(Notification.kind == "watchlist"))).scalars())
    to_lead = [n for n in sent if str(n.user_id) == str(lead_client.user_id)]  # type: ignore[attr-defined]
    assert len(to_lead) == 1 and "Employee B" in (to_lead[0].body or "") and "your group's" in to_lead[0].title
    assert not [n for n in sent if str(n.user_id) == str(other_client.user_id)]  # type: ignore[attr-defined]
    history = (await lead_client.get(f"{API}/reports/watchlist/history")).json()
    assert history and all(h["subject_id"] == data["b"] or h["kind"] != "employee" for h in history)
    await data["finance"].aclose()  # type: ignore[attr-defined]


async def test_employee_analysis_shows_their_months_projects_and_findings() -> None:
    data = await quiet_history()
    finance = data["finance"]
    await finance.get(f"{API}/reports/watchlist")  # records today's findings  # type: ignore[attr-defined]
    res = await finance.get(f"{API}/reports/employees/{data['b']}/analysis")  # type: ignore[attr-defined]
    assert res.status_code == 200, res.text
    a = res.json()
    assert a["name"] == "Employee B" and len(a["months"]) <= 12
    assert (
        D(a["revenue_12"]) == 8000 and D(a["last_90"]) == 0 and D(a["previous_90"]) == 6000
    )  # 100, 130 and 160 days ago
    [proj] = a["projects"]
    assert proj["project"] == "Gone App" and proj["customer"] == "Gone Co" and proj["customer_status"] == "gone"
    assert [f["code"] for f in a["findings"]] == ["no_revenue"]
    await finance.aclose()  # type: ignore[attr-defined]


async def test_brokers_and_their_networks(client_as: ClientFactory) -> None:
    finance = await client_as("finance_manager")
    broker = await customer("Kristin")
    mitch = (
        await finance.post(
            f"{API}/parties", json={"kind": "customer", "name": "Mitch", "introduced_by_party_id": broker}
        )
    ).json()["id"]
    friend = (
        await finance.post(
            f"{API}/parties", json={"kind": "customer", "name": "Mitch's Friend", "introduced_by_party_id": mitch}
        )
    ).json()["id"]
    await customer("Not In Any Network")
    for party, d, amount in ((broker, 30, "100.00"), (mitch, 20, "1000.00"), (friend, 200, "500.00")):
        await create_and_submit(finance, await receipt_body(party_id=party, posting_date=ago(d), amount=amount))

    r = (await finance.get(f"{API}/reports/brokers")).json()
    by_name = {b["name"]: b for b in r["brokers"]}
    assert set(by_name) == {"Kristin", "Mitch"}  # only those who introduced someone
    k = by_name["Kristin"]
    assert (k["direct"], k["introduced"], k["paying"]) == (1, 2, 1)  # the friend last paid 200 days ago
    assert D(k["own_total"]) == 100 and D(k["network_total"]) == 1600 and D(k["network_last_90"]) == 1100
    assert [(c["name"], c["depth"], c["introduced_by"]) for c in k["customers"]] == [
        ("Mitch", 1, "Kristin"),
        ("Mitch's Friend", 2, "Mitch"),
    ]
    assert D(k["share_pct"]) == 100  # everything received in 90 days came from her network
    assert (await (await client_as("employee")).get(f"{API}/reports/brokers")).status_code == 403
