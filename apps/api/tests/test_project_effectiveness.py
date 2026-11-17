"""Project Effectiveness (reporting/effectiveness.py): time from weekly reports against each project's income."""

from collections.abc import Iterator
from datetime import date
from decimal import Decimal as D

import pytest

from app.core import clock
from app.modules.reporting.effectiveness import verdict
from app.modules.work_reports.api import split_week
from tests.conftest import ClientFactory
from tests.factories import customer, employee, project, receipt_body
from tests.test_income_checks import report
from tests.test_payments import create_and_submit

API = "/api/v1"
TODAY = date(2026, 11, 10)
WEEKS = [date(2026, 10, 12), date(2026, 10, 19), date(2026, 10, 26), date(2026, 11, 2)]


def test_a_week_is_split_by_the_shares_given() -> None:
    assert split_week([50, 50]) == [D("0.5"), D("0.5")]
    assert split_week([None, 20]) == [D("0.8"), D("0.2")]  # the blank one takes what's left
    assert split_week([None, None]) == [D("0.5"), D("0.5")]
    assert split_week([80, 60]) == [D("0.5714"), D("0.4286")]  # over 100: scaled down
    assert split_week([100, None]) == [D("1"), D("0")]


def test_verdicts() -> None:
    kw = {"customer": True, "median": D(2000)}
    assert verdict(**kw, person_weeks=D(2), income=D(8000), per_week=D(4000)) == "strong"  # type: ignore[arg-type]
    assert verdict(**kw, person_weeks=D(2), income=D(4000), per_week=D(2000)) == "fair"  # type: ignore[arg-type]
    assert verdict(**kw, person_weeks=D(2), income=D(1000), per_week=D(500)) == "weak"  # type: ignore[arg-type]
    assert verdict(**kw, person_weeks=D(2), income=D(0), per_week=D(0)) == "no_income"  # type: ignore[arg-type]
    assert verdict(**kw, person_weeks=D("0.5"), income=D(0), per_week=D(0)) == "too_little"  # type: ignore[arg-type]
    assert verdict(**kw, person_weeks=D(0), income=D(500), per_week=None) == "untracked"  # type: ignore[arg-type]
    assert verdict(customer=False, person_weeks=D(3), income=D(0), per_week=D(0), median=None) == "internal"


@pytest.fixture(autouse=True)
def frozen() -> Iterator[None]:
    clock.freeze(TODAY)
    yield
    clock.freeze(None)


async def test_time_against_income_per_project(client_as: ClientFactory) -> None:
    """Over four weeks Ana splits her time between Alpha and Beta; Ben gives Gamma what's left after 20% on Internal.
    Alpha brought in 8,000, Beta 1,000, Gamma nothing; Delta 500 with nobody reporting time on it."""
    finance = await client_as("finance_manager")
    ana_user = await client_as("employee")
    ana, ben = await employee("Ana", user_id=ana_user.user_id), await employee("Ben")  # type: ignore[attr-defined]
    acme, bolt = await customer("Acme"), await customer("Bolt")
    alpha, beta = await project("Alpha", acme, [(ana, D(100))]), await project("Beta", bolt, [(ana, D(100))])
    gamma, delta = await project("Gamma", acme, [(ben, D(100))]), await project("Delta", bolt, [(ben, D(100))])
    internal = await project("Internal", None, [(ben, D(100))])
    for proj, party, amount in ((alpha, acme, "8000.00"), (beta, bolt, "1000.00"), (delta, bolt, "500.00")):
        body = await receipt_body(party_id=party, project_id=proj, posting_date="2026-10-20", amount=amount)
        await create_and_submit(finance, body)
    for week in WEEKS:
        await report(ana, week, "Work.", (alpha, beta), shares=(50, 50))
        await report(ben, week, "Work.", (gamma, internal), shares=(None, 20))

    res = await finance.get(f"{API}/reports/project-effectiveness", params={"from": "2026-10-01", "to": "2026-11-10"})
    assert res.status_code == 200, res.text
    r = res.json()
    assert (D(r["person_weeks"]), D(r["income"]), r["reports"]) == (D(8), D(9500), 8)
    assert D(r["median_per_week"]) == D(2250)  # between Alpha's 4,000 and Beta's 500 a person-week
    rows = {x["name"]: x for x in r["rows"]}
    assert {n: x["verdict"] for n, x in rows.items()} == {
        "Alpha": "strong",
        "Beta": "weak",
        "Gamma": "no_income",
        "Delta": "untracked",
        "Internal": "internal",
    }
    assert (D(rows["Gamma"]["person_weeks"]), D(rows["Gamma"]["hours_estimate"])) == (D("3.2"), D(128))
    assert (D(rows["Alpha"]["time_pct"]), D(rows["Alpha"]["income_pct"])) == (D(25), D("84.2"))
    assert [(p["name"], D(p["person_weeks"])) for p in rows["Alpha"]["people"]] == [("Ana", D(2))]
    october = next(m for m in rows["Alpha"]["months"] if m["month"] == "2026-10-01")
    assert (D(october["person_weeks"]), D(october["income"])) == (D("1.5"), D(8000))
    assert r["rows"][0]["name"] == "Gamma"  # most time first

    export = await finance.get(f"{API}/reports/project-effectiveness", params={"format": "csv"})
    assert export.status_code == 200 and "verdict" in export.text.splitlines()[0]
    assert r["scope"] == "company"

    # An employee sees their own projects: their own time, and the revenue credited to them (all of Alpha's and
    # Beta's here: Ana is their only member). Not Gamma, Delta or Internal, nor anyone else's time.
    own = (await ana_user.get(f"{API}/reports/project-effectiveness", params={"from": "2026-10-01"})).json()
    assert own["scope"] == "own" and (D(own["person_weeks"]), D(own["income"])) == (D(4), D(9000))
    assert {x["name"]: x["verdict"] for x in own["rows"]} == {"Alpha": "strong", "Beta": "weak"}
    assert {p["name"] for x in own["rows"] for p in x["people"]} == {"Ana"}

    # Without an employee record (or either permission), nothing.
    assert (await (await client_as("employee")).get(f"{API}/reports/project-effectiveness")).status_code == 403
