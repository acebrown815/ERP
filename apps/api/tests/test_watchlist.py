"""Watchlist: what left its usual pattern, what performs poorly, and sudden incidents (reporting/watchlist.py)."""

from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core import clock
from app.modules.reporting.watchlist import analyse, change, overdue, spike, windows
from tests.conftest import ClientFactory
from tests.factories import customer, employee, project, receipt_body
from tests.test_payments import create_and_submit

D = Decimal
API = "/api/v1"


async def expense_body(**overrides: object) -> dict:  # type: ignore[type-arg]
    from tests.factories import category_id, payment_account_id

    body: dict = {  # type: ignore[type-arg]
        "direction": "pay",
        "method_category_id": await category_id("payment_method", "bank_transfer"),
        "purpose_category_id": await category_id("payment_purpose", "operating_expense"),
        "category_id": await category_id("expense_category", "cloud_infrastructure"),
        "paid_from_payment_account_id": await payment_account_id("Company Checking"),
    }
    body.update(overrides)
    return body


# ---- the rules on their own -----------------------------------------------------------------------


def test_a_regular_level_that_stops_halves_or_soars_is_a_change() -> None:
    usual = [D(1000)] * 6
    assert change(usual, D(0), floor=D(100)).code == "stopped"  # type: ignore[union-attr]
    dropped = change(usual, D(400), floor=D(100))
    assert dropped and dropped.code == "dropped" and dropped.usual == 1000 and dropped.now == 400
    assert change(usual, D(600), floor=D(100)) is None  # down, but not by half
    assert change(usual, D(3000), floor=D(100)) is None  # high, but only looked for when asked
    assert change(usual, D(3000), floor=D(100), surges=True).code == "surged"  # type: ignore[union-attr]
    assert change(usual, D(2000), floor=D(100), surges=True) is None  # twice usual: busy, not unusual


def test_someone_without_a_usual_level_is_not_judged() -> None:
    assert change([D(0), D(0), D(0), D(0), D(1000), D(1000)], D(0), floor=D(100)) is None  # active twice
    assert change([D(50)] * 6, D(0), floor=D(100)) is None  # too small to matter


def test_overdue_is_measured_by_their_own_rhythm() -> None:
    today = date(2026, 11, 10)
    monthly = [today - timedelta(days=d) for d in (160, 130, 100, 70)]
    late = overdue(monthly, today)
    assert late and late.usual_gap == 30 and late.days_since == 70 and late.severity == "medium"
    assert overdue(monthly, today - timedelta(days=15)) is None  # 55 days: not yet twice their usual gap
    assert overdue(monthly[:2], today) is None  # two payments make no rhythm
    weekly = [today - timedelta(days=d) for d in (40, 33, 26, 19)]
    assert overdue(weekly, today) is None  # 19 days: under the 30-day minimum


def test_customers_silent_for_over_90_days_are_no_longer_watched() -> None:
    today = date(2026, 11, 10)
    gone = [today - timedelta(days=d) for d in (190, 160, 130, 100)]
    assert overdue(gone, today) is None


def test_a_spike_is_several_times_the_usual_payment() -> None:
    assert spike([D(1000), D(1100), D(900)], D(5000), floor=D(100)) == 1000
    assert spike([D(1000), D(1100), D(900)], D(2500), floor=D(100)) is None
    assert spike([D(1000)], D(9000), floor=D(100)) is None  # no history to compare with


def test_now_is_the_last_30_days_up_to_today() -> None:
    now, usual = windows(date(2026, 11, 10))
    assert (now.start, now.end) == (date(2026, 10, 12), date(2026, 11, 10))
    assert len(usual) == 6 and usual[-1].end == date(2026, 10, 11) and usual[0].start == date(2026, 4, 15)


def series(gaps: list[int], amounts: list[int], end: date = date(2026, 11, 10)) -> list[tuple[date, Decimal]]:
    """Payments ending `end`, `gaps` days apart (oldest first), with these amounts."""
    days = [end]
    for g in reversed(gaps):
        days.insert(0, days[0] - timedelta(days=g))
    return list(zip(days, [D(a) for a in amounts], strict=True))


def codes(paid: list[tuple[date, Decimal]], today: date = date(2026, 11, 10)) -> set[str]:
    return {sig.code for sig in analyse(paid, today, floor=D(100), base="USD", who="X").signals}


def test_a_steady_payer_shows_nothing_and_when_they_pay_next() -> None:
    pat = analyse(series([30] * 6, [1000] * 7), date(2026, 11, 10), floor=D(100), base="USD", who="Steady")
    assert pat.signals == [] and pat.status == "steady"
    assert pat.usual_gap == 30 and pat.next_expected == date(2026, 12, 10) and pat.days_late == 0
    assert pat.usual_amount == 1000 and pat.recent_amount == 1000


def test_paying_less_or_more_often() -> None:
    assert codes(series([20, 20, 20, 60, 60, 60], [1000] * 7)) == {"slowing"}
    assert codes(series([30, 30, 30, 7, 7, 7], [1000] * 7)) == {"faster"}


def test_payments_getting_smaller_or_larger() -> None:
    assert codes(series([30] * 6, [1000, 1000, 1000, 1000, 300, 300, 300])) >= {"smaller"}
    assert codes(series([30] * 6, [1000, 1000, 1000, 1000, 3000, 3000, 3000])) == {"larger"}


def test_one_small_payment_stands_out() -> None:
    assert codes(series([30] * 6, [3000, 3000, 3000, 3000, 3000, 3000, 500])) == {"small_payment"}


def test_paying_much_less_over_the_last_90_days() -> None:
    # Six months of 2,000 a month, then 500 a month for the last three.
    assert "dropping" in codes(series([30] * 5, [2000, 2000, 2000, 500, 500, 500]))


def test_a_new_payer_is_only_described() -> None:
    pat = analyse(series([30], [1000, 1000]), date(2026, 11, 10), floor=D(100), base="USD", who="New")
    assert pat.signals == [] and pat.status == "new" and pat.payments == 2
    assert pat.next_expected is None and pat.days_late == 0  # two payments make no rhythm


# ---- the report -----------------------------------------------------------------------------------

TODAY = date(2026, 11, 10)


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


@pytest.fixture(autouse=True)
def frozen() -> Iterator[None]:
    clock.freeze(TODAY)
    yield
    clock.freeze(None)


@pytest.fixture
async def history(client_as: ClientFactory) -> dict:  # type: ignore[no-untyped-def]
    """Days before today (Nov 10, 2026), one payment about every 30 days:
    Steady pays 1,000 throughout, and 9,000 five days ago (out of character).
    Gone paid 2,000 until 100 days ago: gone, no longer watched.
    Late paid 800 until 70 days ago: overdue by their own rhythm. No project.
    Drop paid 3,000 until 50 days ago, then 500 twenty days ago.
    Employee A is credited with Steady and Drop, Employee B with Gone."""
    finance = await client_as("finance_manager")
    a, b = await employee("Employee A"), await employee("Employee B")
    steady, gone, drop = await customer("Steady Co"), await customer("Gone Co"), await customer("Drop Co")
    late = await customer("Late Co")
    p_steady = await project("Steady Site", steady, [(a, D(100))])
    p_gone = await project("Gone App", gone, [(b, D(100))])
    p_drop = await project("Drop Shop", drop, [(a, D(100))])

    async def pay(party: str, proj: str | None, days: int, amount: str) -> None:
        extra = {"project_id": proj} if proj else {}
        body = await receipt_body(party_id=party, posting_date=ago(days), amount=amount, **extra)
        await create_and_submit(finance, body)

    for d in (195, 165, 135, 105, 75, 45, 15):
        await pay(steady, p_steady, d, "1000.00")
    await pay(steady, p_steady, 5, "9000.00")
    for d in (190, 160, 130, 100):
        await pay(gone, p_gone, d, "2000.00")
    for d in (160, 130, 100, 70):
        await pay(late, None, d, "800.00")
    for d in (170, 140, 110, 80, 50):
        await pay(drop, p_drop, d, "3000.00")
    await pay(drop, p_drop, 20, "500.00")
    return {"finance": finance, "a": a, "b": b}


async def test_the_watchlist_flags_what_left_its_pattern_up_to_today(history) -> None:  # type: ignore[no-untyped-def]
    res = await history["finance"].get(f"{API}/reports/watchlist")
    assert res.status_code == 200, res.text
    w = res.json()
    assert (w["now_from"], w["now_to"]) == ("2026-10-12", "2026-11-10")
    found = {(f["kind"], f["code"], f["subject"]) for f in w["flags"]}
    assert found == {
        ("customer", "late", "Late Co"),
        ("customer", "small_payment", "Drop Co"),  # 500 against their usual 3,000
        # Not Gone Co: silent for 100 days, so gone rather than an alert.
        ("employee", "no_revenue", "Employee B"),
        ("employee", "surged", "Employee A"),  # Steady's 9,000 is credited to them
        ("project", "lapsed", "Gone App"),
        ("project", "small_payment", "Drop Shop"),
        ("incident", "unusual_payment", "Steady Co"),
    }, w["flags"]
    late = next(f for f in w["flags"] if f["subject"] == "Late Co")
    assert late["title"] == "No payment for 70 days" and "usually pays about every 30 days" in late["detail"]
    drop = next(f for f in w["flags"] if f["subject"] == "Drop Co")
    assert D(drop["usual"]) == 3000 and D(drop["now"]) == 500 and drop["title"] == "Last payment smaller than usual"
    # Every customer paid in the last 90 days has a row, most worrying first; Gone Co is no longer watched.
    rows = {c["name"]: c for c in w["customers"]}
    assert set(rows) == {"Late Co", "Drop Co", "Steady Co"}
    assert [c["name"] for c in w["customers"]][:2] == ["Late Co", "Drop Co"]
    assert rows["Late Co"]["status"] == "late" and rows["Late Co"]["days_late"] == 40
    assert rows["Steady Co"]["status"] == "steady" and rows["Steady Co"]["usual_gap_days"] == 30
    assert {p["name"]: p["status"] for p in w["projects"]} == {
        "Steady Site": "steady",
        "Drop Shop": "small_payment",
        "Gone App": "lapsed",
    }
    order = [f["severity"] for f in w["flags"]]
    assert order == sorted(order, key=["high", "medium", "low"].index)  # most serious first


async def test_expenses_tagged_to_someone_far_above_their_usual(client_as: ClientFactory) -> None:
    finance = await client_as("finance_manager")
    a = await employee("Spender")
    client = await customer("Client")
    proj = await project("Work", client, [(a, D(100))])
    for d in (175, 145, 115, 85, 55, 25):
        body = await receipt_body(party_id=client, project_id=proj, posting_date=ago(d), amount="5000.00")
        await create_and_submit(finance, body)
    for d in (170, 140, 110, 80, 50):
        await create_and_submit(finance, await expense_body(employee_id=a, posting_date=ago(d), amount="200.00"))
    await create_and_submit(finance, await expense_body(employee_id=a, posting_date=ago(3), amount="3000.00"))
    w = (await finance.get(f"{API}/reports/watchlist")).json()
    mine = {f["code"] for f in w["flags"] if f["subject"] == "Spender"}
    assert mine == {"expenses_surged"}, w["flags"]


async def test_only_finance_sees_the_watchlist(client_as: ClientFactory) -> None:
    assert (await (await client_as("employee")).get(f"{API}/reports/watchlist")).status_code == 403
    assert (await (await client_as("project_manager")).get(f"{API}/reports/watchlist")).status_code == 403


async def test_an_empty_company_has_an_empty_watchlist(client_as: ClientFactory) -> None:
    w = (await (await client_as("finance_manager")).get(f"{API}/reports/watchlist")).json()
    assert w["flags"] == []


async def test_projects_losing_money_over_budget_or_late(client_as: ClientFactory, admin) -> None:  # type: ignore[no-untyped-def]
    from tests.factories import category_id, payment_account_id

    finance = await client_as("finance_manager")
    a = await employee("Employee A")
    client = await customer("Small Client")
    proj = await project("Overrun", client, [(a, D(100))])
    current = (await admin.get(f"{API}/projects/{proj}")).json()
    edited = await admin.patch(
        f"{API}/projects/{proj}", json={"version": current["version"], "budget": "1000", "deadline": "2026-10-31"}
    )
    assert edited.status_code == 200, edited.text
    await create_and_submit(
        finance, await receipt_body(party_id=client, project_id=proj, posting_date="2026-10-02", amount="500.00")
    )
    await create_and_submit(
        finance,
        {
            "posting_date": "2026-10-20",
            "direction": "pay",
            "amount": "2000.00",
            "project_id": proj,
            "method_category_id": await category_id("payment_method", "bank_transfer"),
            "purpose_category_id": await category_id("payment_purpose", "operating_expense"),
            "category_id": await category_id("expense_category", "cloud_infrastructure"),
            "paid_from_payment_account_id": await payment_account_id("Company Checking"),
        },
    )
    w = (await finance.get(f"{API}/reports/watchlist")).json()
    codes = {f["code"] for f in w["flags"] if f["kind"] == "project"}
    assert codes == {"losing", "over_budget", "past_deadline"}, w["flags"]
