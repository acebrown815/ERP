"""The cash forecast (reporting/forecast.py), the AI's explanation of a Watchlist finding (reporting/explain.py) and
the weekly Company Brief (reporting/brief.py). The AI service is a fake that records what it was asked."""

import re
import uuid
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.ai import api as ai_api
from app.modules.ai import service as ai_service
from app.modules.calendar.models import Notification
from app.modules.reporting import api as reporting
from app.modules.reporting.aitext import Masker
from app.modules.reporting.forecast import Payment, project_payments, weekly
from tests.conftest import ClientFactory
from tests.factories import customer, employee, project, receipt_body
from tests.test_ai_plans import use_ai
from tests.test_payments import create_and_submit

D = Decimal
API = "/api/v1"
TODAY = date(2026, 11, 10)  # a Tuesday: the week of 2026-11-09


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


@pytest.fixture(autouse=True)
def frozen() -> Iterator[None]:
    clock.freeze(TODAY)
    yield
    clock.freeze(None)


# ---- the forecast, driven directly ---------------------------------------------------------------


def monthly(*days_ago: int, amount: str = "1000") -> list[tuple[date, Decimal]]:
    return [(ago(d), D(amount)) for d in sorted(days_ago, reverse=True)]


def test_a_steady_customer_pays_on_its_rhythm() -> None:
    p = project_payments(monthly(120, 90, 60, 30), TODAY, TODAY + timedelta(days=90), has_active_project=True)
    assert p.confidence == "steady" and p.gap_days == 30 and p.missed == 0
    assert [(x.day, x.amount, x.confidence) for x in p.payments] == [
        (TODAY + timedelta(days=k), D("1000.00"), "steady") for k in (0, 30, 60, 90)
    ]


def test_one_missed_payment_is_overdue_and_two_are_not_counted_on() -> None:
    late = project_payments(monthly(150, 120, 90, 45), TODAY, TODAY + timedelta(days=60), has_active_project=None)
    assert late.missed == 1 and late.payments[0] == Payment(TODAY, D("1000.00"), "overdue")
    assert [x.day for x in late.payments[1:]] == [ago(45) + timedelta(days=60), ago(45) + timedelta(days=90)]

    gone = project_payments(monthly(180, 150, 120, 75), TODAY, TODAY + timedelta(days=60), has_active_project=None)
    assert gone.missed == 2 and gone.confidence is None and gone.payments == []


def test_thin_or_ending_rhythms_are_rough() -> None:
    two = project_payments(monthly(40, 10), TODAY, TODAY + timedelta(days=60), has_active_project=None)
    assert two.confidence == "rough" and two.payments[0].day == ago(10) + timedelta(days=30)
    ended = project_payments(monthly(90, 60, 30, 5), TODAY, TODAY + timedelta(days=60), has_active_project=False)
    assert ended.confidence == "rough" and "No active project" in (ended.note or "")
    once = project_payments(monthly(10), TODAY, TODAY + timedelta(days=60), has_active_project=True)
    assert once.payments == [] and once.confidence is None


def test_cash_week_by_week_in_three_cases() -> None:
    incoming = [
        Payment(TODAY, D(100), "steady"),
        Payment(TODAY + timedelta(days=8), D(50), "rough"),
        Payment(TODAY + timedelta(days=1), D(30), "overdue"),
    ]
    rows = weekly(TODAY, 4, incoming, D(10), D(200), D(1000))  # nothing learnt: rhythms in full, no new business
    assert [(r.in_low, r.in_expected) for r in rows] == [(130, 130), (50, 50), (0, 0), (0, 0)]
    assert [r.in_high - r.in_expected for r in rows] == [0, 0, 100, 100]  # bids from the third week on
    assert rows[-1].cash_low == 1000 + 180 - 280
    assert rows[-1].cash_expected == 1000 + 180 - 280
    assert rows[-1].cash_high == 1000 + 180 + 200 - 280


def test_names_are_masked_for_the_ai_and_put_back() -> None:
    ann, ann_lee = uuid.uuid4(), uuid.uuid4()
    m = Masker([(ann, "Ann"), (ann_lee, "Ann Lee")])
    masked = m.mask("Ann Lee helped ann with Annex.")
    assert masked == "Person 2 helped Person 1 with Annex."
    assert m.unmask_all({"x": ["Person 2 and Person 1", "Person 9"]}) == {"x": ["Ann Lee and Ann", "someone"]}


# ---- through the API ------------------------------------------------------------------------------


class FakeAi:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []  # (which, what it read)

    async def __call__(self, cfg: Any, *, system: str, user: str, schema: dict, max_tokens: int, **_: Any) -> Any:
        props = schema["properties"]
        who = m.group(1) if (m := re.search(r"about: \w+ · (Person \d+)", user)) else "Person 1"
        if "likely_causes" in props:
            self.asked.append(("explain", user))
            return {
                "summary": f"{who} stopped bringing revenue when Gone Co stopped paying.",
                "likely_causes": [
                    {
                        "cause": "Gone Co's project ended",
                        "evidence": "Last payment 100 days ago",
                        "likelihood": "likely",
                    },
                    {"cause": "?", "evidence": "", "likelihood": "certain"},
                ],
                "next_steps": [f"Ask {who}'s manager what they work on now"],
                "questions": [],
                "urgency": "this_week",
            }
        if "cash_outlook" in props:
            self.asked.append(("brief", user))
            return {
                "headline": "Income steady; Gone Co has stopped paying.",
                "summary": "Steady Co pays monthly.",
                "changes": [{"title": "Steady Co", "detail": "1,000 a month", "direction": "flat", "refs": ["C1"]}],
                "risks": [
                    {"title": "Gone Co", "detail": "No payment", "severity": "high", "refs": ["[F1]", "X9", "FORECAST"]}
                ],
                "opportunities": [],
                "actions": [{"action": "Call Gone Co", "owner": "Person 2", "why": "No payment", "refs": ["F1"]}],
                "cash_outlook": "Fine.",
            }
        return {"items": []}


@pytest.fixture
def fake_ai(monkeypatch: pytest.MonkeyPatch) -> FakeAi:
    fake = FakeAi()
    monkeypatch.setattr(ai_service, "complete_json", fake)
    monkeypatch.setattr(ai_api, "complete_json", fake)
    return fake


async def history(admin: httpx.AsyncClient) -> dict[str, str]:
    """Steady Co pays 1,000 every 30 days (Employee A's work); Gone Co paid until 100 days ago, so Employee B, who
    worked for them, has a serious finding."""
    a = await employee("Employee A")
    b = await employee("Employee B")
    steady = await customer("Steady Co")
    gone = await customer("Gone Co")
    steady_app = await project("Steady App", steady, [(a, D(100))])
    gone_app = await project("Gone App", gone, [(b, D(100))])
    for d in (120, 90, 60, 30):
        body = await receipt_body(
            party_id=steady, project_id=steady_app, posting_date=ago(d).isoformat(), amount="1000"
        )
        await create_and_submit(admin, body)
    for d in (190, 160, 130, 100):
        body = await receipt_body(party_id=gone, project_id=gone_app, posting_date=ago(d).isoformat(), amount="2000")
        await create_and_submit(admin, body)
    return {"b": b, "steady": steady, "gone": gone}


async def test_the_forecast_counts_each_customers_rhythm(admin: httpx.AsyncClient, client_as: ClientFactory) -> None:
    data = await history(admin)
    res = await admin.get(f"{API}/reports/forecast")
    assert res.status_code == 200, res.text
    f = res.json()
    assert D(f["cash_now"]) == 12000 and len(f["weeks"]) == 13
    by_name = {c["name"]: c for c in f["customers"]}
    steady = by_name["Steady Co"]
    assert steady["confidence"] == "steady" and steady["payments_in_horizon"] == 4
    assert D(steady["expected_in_horizon"]) == 4000 and steady["next_expected"] == TODAY.isoformat()
    assert by_name["Gone Co"]["confidence"] is None and by_name["Gone Co"]["missed"] >= 2
    ninety = next(h for h in f["horizons"] if h["days"] == 90)
    assert D(ninety["rhythm"]) == 4000  # in full; low and expected take what past forecasts say comes of it
    assert len(f["realised"]) == 13 and len(f["history"]) == 13
    assert D(ninety["in_low"]) <= D(ninety["in_expected"]) <= D(ninety["in_high"])
    assert D(f["history"][-1]["cash"]) == 12000
    without = (await admin.get(f"{API}/reports/forecast", params={"drawings": "false"})).json()
    assert without["drawings_included"] is False and all(D(w["drawings"]) == 0 for w in without["weeks"])

    check = await admin.get(f"{API}/reports/forecast/check", params={"weeks": 8})
    assert check.status_code == 200, check.text
    c = check.json()
    assert c["made_on"] == ago(56).isoformat() and D(c["actual_in"]) == 1000  # Steady Co, 30 days ago
    assert D(c["actual_cash"]) == 12000
    assert f["customers"][0]["party_id"] == data["steady"]

    staff = await client_as("employee")
    assert (await staff.get(f"{API}/reports/forecast")).status_code == 403


async def test_a_finding_is_explained_without_sending_names(admin: httpx.AsyncClient, fake_ai: FakeAi) -> None:
    data = await history(admin)
    flags = (await admin.get(f"{API}/reports/watchlist")).json()["flags"]
    flag = next(f for f in flags if f["code"] == "no_revenue" and f["subject_id"] == data["b"])
    assert flag["explanation"] is None

    no_ai = await admin.post(f"{API}/reports/watchlist/findings/{flag['finding_id']}/explain")
    assert no_ai.status_code == 422

    await use_ai(admin)
    res = await admin.post(f"{API}/reports/watchlist/findings/{flag['finding_id']}/explain")
    assert res.status_code == 200, res.text
    e = res.json()
    assert e["summary"].startswith("Employee B stopped") and e["urgency"] == "this_week"
    assert [c["likelihood"] for c in e["likely_causes"]] == ["likely", "possible"]
    assert e["next_steps"] == ["Ask Employee B's manager what they work on now"]
    [(which, read)] = fake_ai.asked
    assert which == "explain" and "Employee B" not in read and re.search(r"about: employee · Person \d", read)
    assert "Their months" in read

    again = next(
        f
        for f in (await admin.get(f"{API}/reports/watchlist")).json()["flags"]
        if f["finding_id"] == flag["finding_id"]
    )
    assert again["explanation"]["summary"] == e["summary"]


async def test_the_weekly_brief_links_its_points_and_tells_finance(
    admin: httpx.AsyncClient, client_as: ClientFactory, fake_ai: FakeAi
) -> None:
    await history(admin)
    await admin.get(f"{API}/reports/watchlist")  # records today's findings
    empty = (await admin.get(f"{API}/reports/brief")).json()
    assert empty["content"] is None and empty["ai_ready"] is False and empty["week_start"] == "2026-11-09"
    assert (await admin.post(f"{API}/reports/brief")).status_code == 422

    await use_ai(admin)
    made = await admin.post(f"{API}/reports/brief")
    assert made.status_code == 200, made.text
    b = (await admin.get(f"{API}/reports/brief")).json()
    assert b["running"] is False and b["error"] is None, b
    c = b["content"]
    assert c["headline"].startswith("Income steady")
    assert c["actions"][0]["owner"].startswith("Employee ")  # "Person 2", named again
    [risk] = c["risks"]
    assert [link["ref"] for link in risk["links"]] == ["F1", "FORECAST"]  # unknown references are dropped
    assert risk["links"][1]["href"] == "/reports/forecast"
    assert c["changes"][0]["links"][0]["label"] == "Steady Co"
    assert c["team_weeks"] is None and c["team_analysis_at"] is None  # nobody writes weekly reports here
    assert [w["week_start"] for w in b["weeks"]] == ["2026-11-09"]
    [(which, read)] = fake_ai.asked
    assert which == "brief" and "Employee B" not in read
    assert "[C1] Steady Co" in read and "[FORECAST]" in read and "[F1]" in read
    assert "Employee B" in (b["facts"] or "")  # what it read, names put back for the reader

    async with SessionLocal() as s:
        told = list((await s.execute(select(Notification).where(Notification.kind == "company_brief"))).scalars())
    assert told and all(n.link == "/reports/overview?view=brief" for n in told)
    assert await reporting.weekly_brief() is False  # this week's is made already

    staff = await client_as("employee")
    assert (await staff.get(f"{API}/reports/brief")).status_code == 403
