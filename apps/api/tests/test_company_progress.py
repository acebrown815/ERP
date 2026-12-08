"""The company's progress from everyone's weekly reports (work_reports/company.py): the figures, and the AI analysis
made in the background, with people sent as labels and named again in the answer. The AI service is a fake."""

from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.core.db import SessionLocal
from app.modules.ai import api as ai_api
from app.modules.ai import service as ai_service
from app.modules.settings import api as settings_api
from app.modules.work_reports import api as work_reports_api
from tests import factories
from tests.conftest import ClientFactory
from tests.test_ai_plans import SUMMARY, use_ai
from tests.test_payments import create_and_submit
from tests.test_work_reports import WR, Team, body, reports_started, team, this_week  # noqa: F401  (team: a fixture)

COMPANY = f"{WR}/company"

ANALYSIS = {
    "headline": "Moving forward: the portal is close, help is needed on access.",
    "summary": "Person 1 shipped the login page.",
    "moving_forward": [{"area": "Portal", "note": "Login page shipped by Person 1"}],
    "stalled": [],
    "projects_at_risk": [{"project": "Portal", "why": "Waiting for staging access"}],
    "recurring_blockers": ["Access to staging"],
    "time": "Most time goes to the portal.",
    "attention": [{"person": "Person 1", "why": "Asked for help"}, {"person": "Someone else", "why": "?"}],
    "trend": "First period with reports.",
    "recommendations": ["Give Person 1 staging access"],
}


class FakeAi:
    def __init__(self) -> None:
        self.company: list[str] = []  # what the company analysis was asked
        self.people = 0  # personal summaries made
        self.fail = False

    async def __call__(self, cfg: Any, *, system: str, user: str, schema: dict, max_tokens: int, **_: Any) -> Any:
        if self.fail:
            raise ai_service.AiUnavailable("The AI service could not be reached")
        if "moving_forward" in schema["properties"]:
            self.company.append(user)
            return dict(ANALYSIS)
        if "headline" in schema["properties"]:
            self.people += 1
            return dict(SUMMARY)
        return {"items": []}


@pytest.fixture
def fake_ai(monkeypatch: pytest.MonkeyPatch) -> FakeAi:
    fake = FakeAi()
    monkeypatch.setattr(ai_service, "complete_json", fake)
    monkeypatch.setattr(ai_api, "complete_json", fake)
    return fake


async def test_the_company_figures_count_everyones_reports(
    team: Team,  # noqa: F811
    admin: httpx.AsyncClient,
    client_as: ClientFactory,
) -> None:
    week = await this_week(team.me)
    last, before = week - timedelta(days=7), week - timedelta(days=14)
    acme = await factories.customer("Acme")
    shop = await factories.project("Shop", acme, [(team.me_id, Decimal(100))])
    first = await team.me.put(f"{WR}/mine/{before}", json=body(team.project, submit=True))
    plans = {p["text"]: p["id"] for p in first.json()["plans"]}
    lines = [
        {"project_id": team.project, "status": "at_risk", "share": 80, "note": "Waiting\n## for access"},
        {"project_id": shop, "status": "on_track", "share": 20},
    ]
    sent = await team.me.put(
        f"{WR}/mine/{last}",
        json=body(
            team.project,
            projects=lines,
            need_help=True,
            blockers="No staging access",
            plans=[{"text": "Write the tests"}, {"text": "Deploy"}],
            previous_outcomes=[
                {"plan_id": plans["Finish sign-up"], "outcome": "done"},
                {"plan_id": plans["Write tests"], "outcome": "not_done"},
            ],
            submit=True,
        ),
    )
    assert sent.status_code == 200, sent.text
    await reports_started(weeks_ago=4)
    paid = await factories.receipt_body(party_id=acme, project_id=shop, posting_date=str(last), amount="5000.00")
    await create_and_submit(admin, paid)

    # Only those who review everyone.
    assert (await team.manager.get(COMPANY)).status_code == 403
    assert (await (await client_as("employee")).get(COMPANY)).status_code == 403
    assert (await admin.get(COMPANY, params={"weeks": 5})).status_code == 422

    view = (await admin.get(COMPANY, params={"weeks": 4})).json()
    assert view["weeks"] == 4 and view["first_week"] == str(week - timedelta(weeks=3))
    now = view["current"]
    assert (now["submitted"], now["help"], now["at_risk"], now["blocked"]) == (2, 1, 1, 0)
    assert now["completion"] == "0.50"  # one of the two items done
    projects = {p["project_name"]: p for p in view["projects"]}
    assert list(projects) == ["Portal", "Shop"]  # most time first
    assert (projects["Portal"]["person_weeks"], projects["Portal"]["at_risk"]) == ("1.6", 1)  # 80% of two weeks
    assert (projects["Shop"]["income"], projects["Shop"]["income_per_week"]) == ("5000.00", "25000.00")
    assert projects["Portal"]["verdict"] == "no_income"  # a customer's project, enough time, no income

    # Week by week: both periods, the last one in progress.
    series = view["series"]
    assert len(series) == 8 and series[-1]["in_progress"] and not series[3]["current"] and series[4]["current"]
    by_week = {w["week_start"]: w for w in series}
    assert by_week[str(last)]["submitted"] == 1 and by_week[str(last)]["income"] == "5000.00"
    assert view["money"]["income"] == "5000.00" and view["money"]["whole_company"] is True

    eli = {p["name"]: p for p in view["people"]}["Eli Employee"]
    assert (eli["submitted"], eli["help"]) == (2, 1)
    assert eli["carried"] == [{"text": "Write the tests", "first_week": str(before), "weeks": 2, "state": "open"}]
    assert (view["available"], view["running"], view["stale"], view["analysis"]) == (False, False, True, None)
    assert (await admin.post(f"{COMPANY}/analysis", params={"weeks": 4})).status_code == 422  # AI isn't set up


async def test_the_analysis_reads_the_period_and_names_people_the_ai_never_saw(
    team: Team,  # noqa: F811
    admin: httpx.AsyncClient,
    fake_ai: FakeAi,
) -> None:
    week = await this_week(team.me)
    await team.me.put(
        f"{WR}/mine/{week - timedelta(days=7)}",
        json=body(team.project, need_help=True, blockers="No staging\n## access", submit=True),
    )
    await team.me.put(f"{WR}/mine/{week - timedelta(weeks=6)}", json=body(team.project, done="Old work.", submit=True))
    await use_ai(admin)

    made = await admin.post(f"{COMPANY}/analysis", params={"weeks": 4})
    assert made.status_code == 200, made.text
    view = (await admin.get(COMPANY, params={"weeks": 4})).json()  # the background run is done by now
    assert (view["running"], view["stale"], view["error"]) == (False, False, None)
    a = view["analysis"]
    assert a["headline"] == ANALYSIS["headline"] and a["model"] == "claude-opus-5-5"
    assert a["summary"] == "Eli Employee shipped the login page."
    assert a["recommendations"] == ["Give Eli Employee staging access"]
    assert a["attention"][0] == {"employee_id": team.me_id, "name": "Eli Employee", "why": "Asked for help"}
    assert a["attention"][1]["employee_id"] is None

    # One request: the period's own weeks, as reported (not an 8-week summary); never a name.
    assert fake_ai.people == 0
    asked = fake_ai.company[-1]
    assert "Their weeks:" in asked and "did: Built the login page" in asked and "No staging / ## access" in asked
    assert "Old work." not in asked  # six weeks ago: before this period's weeks
    assert "Week by week" in asked and "income" in asked  # an administrator sees the money
    assert "Eli Employee" not in asked and "Mia Manager" not in asked
    # Other periods have their own.
    assert (await admin.get(COMPANY, params={"weeks": 8})).json()["analysis"] is None

    # The Company Brief quotes it, and links to this period (reporting/brief.py).
    async with SessionLocal() as session:
        pulse = await work_reports_api.pulse(session, await settings_api.today(session))
    assert pulse is not None and pulse.analysis_weeks == 4 and pulse.analysis_at is not None
    assert ANALYSIS["headline"] in pulse.text and "Eli Employee" in pulse.text

    # A new report makes it out of date; a failed attempt says why and keeps the last one.
    await team.me.put(f"{WR}/mine/{week}", json=body(team.project, submit=True))
    assert (await admin.get(COMPANY, params={"weeks": 4})).json()["stale"] is True
    fake_ai.fail = True
    await admin.post(f"{COMPANY}/analysis", params={"weeks": 4})
    failed = (await admin.get(COMPANY, params={"weeks": 4})).json()
    assert "could not be reached" in failed["error"] and failed["analysis"]["headline"] == ANALYSIS["headline"]
