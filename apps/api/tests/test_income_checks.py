"""Possible unrecorded income (reporting/income.py): work with no money coming in for it, on the Watchlist.

The AI service is replaced by a fake that names the clients it was told to find."""

import re
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core import clock, names
from app.core.db import SessionLocal
from app.modules.ai import api as ai_api
from app.modules.ai import service as ai_service
from app.modules.platform_bids.models import BidPlatform, PlatformBid
from app.modules.reporting.income import Trail, unpaid
from app.modules.work_reports import api as work_reports
from app.modules.work_reports.models import WorkReport, WorkReportMention, WorkReportProject
from tests.conftest import ClientFactory
from tests.factories import customer, employee, project, receipt_body
from tests.test_payments import create_and_submit

API = "/api/v1"
TODAY = date(2026, 11, 10)  # a Tuesday; the weeks looked at start on Oct 5
WEEKS = [date(2026, 10, 12), date(2026, 10, 19), date(2026, 10, 26), date(2026, 11, 2), date(2026, 11, 9)]


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


# ---- the rules ---------------------------------------------------------------------------------------


def trail(*weeks: date) -> Trail:
    return Trail(weeks=set(weeks))


def test_work_week_after_week_with_no_money_in_is_flagged() -> None:
    four = trail(*WEEKS[1:])
    assert unpaid(four, ago(100), TODAY).severity == "high"  # type: ignore[union-attr]
    assert unpaid(trail(*WEEKS[-2:]), ago(60), TODAY).severity == "medium"  # type: ignore[union-attr]
    assert unpaid(four, ago(20), TODAY) is None  # paid recently
    assert unpaid(trail(WEEKS[-1]), ago(100), TODAY) is None  # one week isn't a pattern


def test_a_new_customer_gets_time_before_their_first_payment() -> None:
    assert unpaid(trail(*WEEKS[-3:]), None, TODAY) is None
    assert unpaid(trail(*WEEKS[-4:]), None, TODAY).severity == "high"  # type: ignore[union-attr]


def test_work_that_has_ended_is_not_flagged() -> None:
    assert unpaid(trail(date(2026, 10, 5), date(2026, 10, 12)), ago(100), TODAY) is None


def test_names_match_as_people_write_them() -> None:
    assert names.same("Acme Logistics LLC", "acme logistics")
    assert names.same("Acme", "Acme Logistics")
    assert not names.same("Acme", "Acmeco")
    assert not names.same("AB", "AB Testing")  # too short to match by chance
    assert names.named_in("Fixed the checkout for Bright Co today.", "Bright Co Ltd")
    assert not names.named_in("Brighter colours on the page", "Bright")


# ---- on the Watchlist --------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def frozen() -> Iterator[None]:
    clock.freeze(TODAY)
    yield
    clock.freeze(None)


class FakeAi:
    def __init__(self) -> None:
        self.asked: list[str] = []

    async def __call__(self, cfg: Any, *, system: str, user: str, schema: dict, **_: Any) -> Any:
        """Zenith Labs is a client of their own; Volta is Bright's client, under the Bright Shop work; Mia is a
        colleague."""
        self.asked.append(user)
        report = user.split("The weekly report:")[1]
        found = []

        def entry(name: str, relation: str, quote: str, ref: str = "") -> dict:
            return {"name": name, "relation": relation, "ref": ref, "quote": quote, "reason": "test"}

        if "Zenith" in report:
            found.append(entry("Zenith Labs", "independent", "Built the Zenith Labs landing page"))
        if "Volta" in report:
            bright = re.search(r"^(P\d+): Bright Shop", user, re.M)
            found.append(entry("Volta", "project", "the Volta demo", bright.group(1) if bright else ""))
        if "Mia" in report:
            found.append(entry("Mia", "other", "with Mia"))
        return {"names": found}


@pytest.fixture
def fake_ai(monkeypatch: pytest.MonkeyPatch) -> FakeAi:
    fake = FakeAi()
    monkeypatch.setattr(ai_service, "complete_json", fake)
    monkeypatch.setattr(ai_api, "complete_json", fake)
    return fake


async def report(
    employee_id: str,
    week: date,
    done: str,
    project_ids: tuple[str, ...] = (),
    shares: tuple[int | None, ...] | None = None,
) -> None:
    """A submitted weekly report, as if written that week."""
    shares = shares or tuple(None for _ in project_ids)
    async with SessionLocal() as s:
        r = WorkReport(
            employee_id=uuid.UUID(employee_id),
            week_start=week,
            status="submitted",
            done=f"<p>{done}</p>",
            submitted_at=datetime.combine(week + timedelta(days=4), datetime.min.time(), tzinfo=UTC),
        )
        s.add(r)
        await s.flush()
        for pid, share in zip(project_ids, shares, strict=True):
            s.add(WorkReportProject(report_id=r.id, project_id=uuid.UUID(pid), status="on_track", share=share))
        await s.commit()


async def hired_bid(employee_id: str, title: str, client: str, *, bid_days: int, hired_days: int) -> None:
    async with SessionLocal() as s:
        upwork = (await s.execute(select(BidPlatform).where(BidPlatform.name == "Upwork"))).scalar_one()
        s.add(
            PlatformBid(
                employee_id=uuid.UUID(employee_id),
                platform_id=upwork.id,
                bid_date=ago(bid_days),
                title=title,
                client=client,
                status="hired",
                status_at=datetime.combine(ago(hired_days), datetime.min.time(), tzinfo=UTC),
            )
        )
        await s.commit()


async def test_work_with_no_money_coming_in_is_on_the_watchlist(
    client_as: ClientFactory, admin: httpx.AsyncClient, fake_ai: FakeAi
) -> None:
    """Ana works on Bright Shop every week, and Bright Co last paid 100 days ago. Ben names Bright Co in two reports.
    Steady Co pays; New Co has had three weeks of work and no payment yet (not billed yet, maybe). Ana also built a
    page for Zenith Labs, who isn't a customer. Two of Ana's bids were won: Orion's never paid, Steady's did."""
    finance = await client_as("finance_manager")
    ana, ben = await employee("Ana"), await employee("Ben")
    bright, steady, new = await customer("Bright Co"), await customer("Steady Co"), await customer("New Co")
    p_bright = await project("Bright Shop", bright, [(ana, D(100))])
    p_steady = await project("Steady Site", steady, [(ana, D(100))])
    p_new = await project("New Portal", new, [(ana, D(100))])
    for party, proj, days in ((bright, p_bright, 100), (steady, p_steady, 10)):
        await create_and_submit(
            finance,
            await receipt_body(party_id=party, project_id=proj, posting_date=ago(days).isoformat(), amount="900.00"),
        )
    for week in WEEKS:
        new_work = (p_new,) if week >= WEEKS[2] else ()
        zenith = " Built the Zenith Labs landing page." if week == WEEKS[-1] else ""
        # Volta (Bright's own client) and Mia (a colleague) are named too, but aren't clients of Ana's own.
        extra = " Prepared the Volta demo with Mia." if week == WEEKS[-2] else ""
        await report(ana, week, f"Product pages and checkout.{zenith}{extra}", (p_bright, p_steady, *new_work))
    for week in WEEKS[-2:]:
        await report(ben, week, "Fixed the checkout for Bright Co.")
    await hired_bid(ana, "Orion booking app", "Orion Ltd", bid_days=50, hired_days=40)
    await hired_bid(ana, "Steady redesign", "Steady Co", bid_days=30, hired_days=25)  # too recent to judge anyway
    await hired_bid(ana, "Steady API", "Steady Co.", bid_days=60, hired_days=45)  # paid 10 days ago

    # AI reads the reports (here at once; normally after each is submitted, and at night).
    res = await admin.put(f"{API}/settings/ai", json={"provider": "anthropic", "api_key": "sk-ant-test-1234"})
    assert res.status_code == 200, res.text
    async with SessionLocal() as s:
        assert await work_reports.read_pending(s, WEEKS[0]) == 7
        await s.commit()
        assert len((await s.execute(select(WorkReportMention))).scalars().all()) == 7
        assert await work_reports.read_pending(s, WEEKS[0]) == 0  # read once, until the text changes
    assert "Ana" not in "".join(fake_ai.asked) and "Bright Co" in fake_ai.asked[0]  # names of customers, not people

    w = (await finance.get(f"{API}/reports/watchlist")).json()
    income = {(f["code"], f["subject"]): f for f in w["flags"] if f["kind"] == "income"}
    assert set(income) == {
        ("unpaid_work", "Ana · Bright Co"),
        ("unpaid_work", "Ben · Bright Co"),
        ("unknown_client", "Ana · Zenith Labs"),
        ("hired_no_income", "Ana · Orion booking app"),
    }, income
    ana_bright = income[("unpaid_work", "Ana · Bright Co")]
    assert ana_bright["severity"] == "high" and ana_bright["title"] == "Working for Bright Co, nothing in for 100 days"
    assert "in 5 of the last 6 weeks" in ana_bright["detail"]
    assert income[("unpaid_work", "Ben · Bright Co")]["severity"] == "medium"
    assert income[("unpaid_work", "Ben · Bright Co")]["evidence"][0].startswith("Week of 2026-11-09: “")
    zenith = income[("unknown_client", "Ana · Zenith Labs")]
    assert zenith["severity"] == "low" and zenith["evidence"] == [
        "Week of 2026-11-09: “Built the Zenith Labs landing page”"
    ]
    orion = income[("hired_no_income", "Ana · Orion booking app")]
    assert orion["title"] == "Hired on Upwork 40 days ago, no income since" and "isn't linked" in orion["detail"]

    # Looked into and explained: it stays aside, with the note, until it gets worse.
    act = await finance.post(
        f"{API}/reports/watchlist/findings/{ana_bright['finding_id']}",
        json={"action": "seen", "note": "Bright pays at the end of the project"},
    )
    assert act.status_code == 200, act.text
    again = next(
        f for f in (await finance.get(f"{API}/reports/watchlist")).json()["flags"] if f["subject"] == "Ana · Bright Co"
    )
    assert (again["state"], again["note"]) == ("seen", "Bright pays at the end of the project")

    # Zenith Labs turns out to be New Portal's own client: it becomes one of that project's other names, and the
    # finding goes away (for good: the same name won't be flagged again).
    res = await finance.post(
        f"{API}/reports/watchlist/findings/{zenith['finding_id']}/name", json={"project_id": p_new, "note": "Its users"}
    )
    assert res.status_code == 200, res.text
    assert res.json()["note"] == "Part of project New Portal. Its users"
    assert (await admin.get(f"{API}/projects/{p_new}")).json()["aliases"] == "Zenith Labs"
    flags = (await finance.get(f"{API}/reports/watchlist")).json()["flags"]
    assert not any(f["code"] == "unknown_client" for f in flags)
    # A finding that isn't about a name can't be answered this way.
    other = await finance.post(
        f"{API}/reports/watchlist/findings/{orion['finding_id']}/name", json={"not_client": True}
    )
    assert other.status_code == 404

    # Employees never see these.
    assert (await (await client_as("employee")).get(f"{API}/reports/watchlist")).status_code == 403


async def test_a_submitted_report_is_read_at_once_and_only_again_when_its_text_changes(
    client_as: ClientFactory, admin: httpx.AsyncClient, fake_ai: FakeAi
) -> None:
    await admin.put(f"{API}/settings/ai", json={"provider": "anthropic", "api_key": "sk-ant-test-1234"})
    me = await client_as("project_manager")
    await employee("Eli", user_id=me.user_id)  # type: ignore[attr-defined]
    week = WEEKS[-1].isoformat()
    body = {"projects": [], "done": "<p>Built the Zenith Labs landing page.</p>", "plans": [], "blockers": ""}
    assert (await me.put(f"{API}/work-reports/mine/{week}", json=body)).status_code == 200  # a draft: not read
    assert fake_ai.asked == []
    for _ in range(2):  # submitted, then saved again unchanged
        res = await me.put(f"{API}/work-reports/mine/{week}", json={**body, "submit": True})
        assert res.status_code == 200, res.text
    assert len(fake_ai.asked) == 1
    async with SessionLocal() as s:
        row = (await s.execute(select(WorkReportMention))).scalar_one()
        assert row.content["mentions"] == [
            {
                "kind": "unknown",
                "id": None,
                "name": "Zenith Labs",
                "quote": "Built the Zenith Labs landing page",
                "reason": "test",
            }
        ]


async def test_a_name_set_aside_as_not_a_client_isnt_flagged_again(
    client_as: ClientFactory, admin: httpx.AsyncClient, fake_ai: FakeAi
) -> None:
    finance = await client_as("finance_manager")
    ana = await employee("Ana")
    await admin.put(f"{API}/settings/ai", json={"provider": "anthropic", "api_key": "sk-ant-test-1234"})
    for week in WEEKS[-2:]:
        await report(ana, week, "Built the Zenith Labs landing page.")
    async with SessionLocal() as s:
        await work_reports.read_pending(s, WEEKS[0])
        await s.commit()
    flag = next(
        f for f in (await finance.get(f"{API}/reports/watchlist")).json()["flags"] if f["code"] == "unknown_client"
    )
    assert flag["severity"] == "medium"  # two weeks

    res = await finance.post(f"{API}/reports/watchlist/findings/{flag['finding_id']}/name", json={"not_client": True})
    assert res.status_code == 200 and res.json()["note"] == "Not a client."
    assert not any(
        f["code"] == "unknown_client" for f in (await finance.get(f"{API}/reports/watchlist")).json()["flags"]
    )
    names_ = (await finance.get(f"{API}/reports/watchlist/not-clients")).json()
    assert [n["name"] for n in names_] == ["Zenith Labs"]
    # The AI is told, next time it reads a report.
    await report(ana, WEEKS[0], "More Zenith Labs work.")
    async with SessionLocal() as s:
        await work_reports.read_pending(s, WEEKS[0])
        await s.commit()
    assert "aren't clients" in fake_ai.asked[-1] and "Zenith Labs" in fake_ai.asked[-1].split("The weekly report:")[0]

    # Taken off the list: flagged again.
    assert (await finance.delete(f"{API}/reports/watchlist/not-clients/{names_[0]['id']}")).status_code == 204
    assert any(f["code"] == "unknown_client" for f in (await finance.get(f"{API}/reports/watchlist")).json()["flags"])
    assert (await (await client_as("employee")).get(f"{API}/reports/watchlist/not-clients")).status_code == 403


async def test_a_projects_other_names_count_as_work_for_it(client_as: ClientFactory, admin: httpx.AsyncClient) -> None:
    """Without AI: a report naming only EDF (Calisen's client, in the project's other names) is work on Calisen."""
    finance = await client_as("finance_manager")
    ana = await employee("Ana")
    calisen = await customer("Calisen")
    p = await project("Calisen Engineering", calisen, [(ana, D(100))])
    version = (await admin.get(f"{API}/projects/{p}")).json()["version"]
    res = await admin.patch(f"{API}/projects/{p}", json={"version": version, "aliases": "EDF, Advizzo"})
    assert res.status_code == 200 and res.json()["aliases"] == "EDF, Advizzo"
    await create_and_submit(
        finance, await receipt_body(party_id=calisen, project_id=p, posting_date=ago(100).isoformat(), amount="900.00")
    )
    for week in WEEKS[-4:]:
        await report(ana, week, "Dashboard for the EDF demo.")
    flags = (await finance.get(f"{API}/reports/watchlist")).json()["flags"]
    assert {f["subject"] for f in flags if f["code"] == "unpaid_work"} == {"Ana · Calisen"}
