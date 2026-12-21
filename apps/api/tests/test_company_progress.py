"""The company's progress from everyone's weekly reports (work_reports/company.py): the figures, and the AI analysis
made in the background, with people sent as labels and named again in the answer. The AI service is a fake."""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.core.db import SessionLocal
from app.modules.ai import api as ai_api
from app.modules.ai import service as ai_service
from app.modules.settings import api as settings_api
from app.modules.work_reports import api as work_reports_api
from app.modules.work_reports import company as company_module
from tests import factories
from tests.conftest import ClientFactory
from tests.test_ai_plans import SUMMARY, use_ai
from tests.test_department_managers import API, department, finance, org, place  # noqa: F401  (fixtures)
from tests.test_payments import create_and_submit
from tests.test_work_reports import WR, Team, body, reports_started, team, this_week  # noqa: F401  (team: a fixture)

COMPANY = f"{WR}/company"

ANALYSIS = {
    "headline": "Moving forward: the portal is close, help is needed on access.",
    "summary": "Person 1 shipped the login page.",
    "moving_forward": [{"area": "Portal (Person 1)", "note": "Login page shipped by Person 1"}],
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

    # The company's employees only: a sign-in with no employee record can't.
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
    assert view["staff"] is False

    # An employee who doesn't review everyone's reports reads their group's (below): in no group, nothing.
    res = await team.manager.get(COMPANY, params={"weeks": 4})
    assert res.status_code == 403 and "aren't in a group" in res.text
    assert (await team.manager.get(f"{WR}/mine")).json()["in_group"] is False
    assert (await team.manager.post(f"{COMPANY}/analysis", params={"weeks": 4})).status_code == 403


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
    settled = await team.me.put(
        f"{WR}/mine/{week - timedelta(days=14)}", json=body(team.project, blockers="No invoice yet", submit=True)
    )
    assert (await team.me.post(f"{WR}/{settled.json()['id']}/help", json={"resolved": True})).status_code == 200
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
    (asked,) = fake_ai.company
    assert "Their weeks:" in asked and "did: Built the login page" in asked and "No staging / ## access" in asked
    # A blocker they marked resolved says so, and the AI is told to leave such blockers out.
    assert "blockers (resolved since): No invoice yet" in asked and "blockers: No staging" in asked
    assert "resolved since" in company_module.SYSTEM
    assert "Old work." not in asked  # six weeks ago: before this period's weeks
    assert "Week by week" in asked and "income" in asked  # an administrator sees the money
    assert "Eli Employee" not in asked and "Mia Manager" not in asked
    # One request each time: the whole company's is for those who review everyone's only.
    await admin.post(f"{COMPANY}/analysis", params={"weeks": 4})
    assert len(fake_ai.company) == 2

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


async def _reporter(client_as: ClientFactory, admin: httpx.AsyncClient, name: str, department_id: str) -> tuple:
    """A sign-in that writes weekly reports, as an employee placed in a department."""
    client = await client_as("project_manager")  # a role that writes weekly reports
    employee_id = await factories.employee(name, user_id=client.user_id)  # type: ignore[attr-defined]
    await place(admin, employee_id, department_id)
    return client, employee_id


async def test_a_groups_people_see_their_group_only_and_not_its_manager(  # type: ignore[no-untyped-def]
    org,  # noqa: F811
    admin: httpx.AsyncClient,
    finance: httpx.AsyncClient,  # noqa: F811
    client_as: ClientFactory,
    fake_ai: FakeAi,
) -> None:
    """Engineering (Ana) holds Backend (Ben) and Platform (Bo, with Pat); Dee is in Sales
    (tests/test_department_managers.py). Whoever is in a group, or manages one, reads that group's progress
    (sub-groups included): its people's figures, the projects they reported, and the income credited to them.
    Nothing of Sales, nor the company's totals. A group manager is left out for the group's people and for
    themselves (they read what their group reads); the manager above them, who reviews them, sees them."""
    platform = await department(admin, name="Platform", parent_id=org["eng"])
    bo_client, bo = await _reporter(client_as, admin, "Bo Boss", platform["id"])
    res = await admin.patch(f"{API}/departments/{platform['id']}", json={"manager_employee_id": bo})
    assert res.status_code == 200, res.text
    pat_client, pat = await _reporter(client_as, admin, "Pat Member", platform["id"])
    cy_client, cy = await _reporter(client_as, admin, "Cy Two", org["backend"])

    client = await factories.customer("Group Client")
    week = await this_week(cy_client)
    last = week - timedelta(days=7)
    for who, viewer, amount in ((cy, cy_client, "1234.00"), (bo, bo_client, "300.00"), (pat, pat_client, "200.00")):
        app = await factories.project(f"App of {who}", client, [(who, Decimal(100))])
        sent = await viewer.put(f"{WR}/mine/{last}", json=body(app, submit=True))
        assert sent.status_code == 200, sent.text
        paid = await factories.receipt_body(
            party_id=client,
            project_id=app,
            posting_date=str(last),
            amount=amount,
            allocations=[{"employee_id": who, "percent": "100"}],
        )
        await create_and_submit(finance, paid)

    seen = {
        # viewer: (their group, people counted, income)
        "ana": (org["ana_client"], "Engineering", 3, "1734.00"),  # Cy, Bo (whom she reviews) and Pat
        "ben": (org["ben_client"], "Backend", 1, "1234.00"),
        "cy": (cy_client, "Backend", 1, "1234.00"),
        "bo": (bo_client, "Platform", 1, "200.00"),  # what his group reads: Pat, not himself
        "pat": (pat_client, "Platform", 1, "200.00"),  # not Bo, the group's manager
    }
    for who, (viewer, group, people, income) in seen.items():
        # Asking for another group gets their own.
        res = await viewer.get(COMPANY, params={"weeks": 4, "department_id": org["sales"]})
        assert res.status_code == 200, res.text
        d = res.json()
        assert d["staff"] is True and [g["name"] for g in d["groups"]] == [group], who
        assert d["department_id"] == d["groups"][0]["id"]
        assert d["money"]["whole_company"] is False and d["money"]["expenses"] is None
        assert (d["current"]["people"], d["money"]["income"]) == (people, income), who
        assert "8000.00" not in res.text and "Dee" not in res.text and "Sales" not in res.text
        assert d["people"] == [] and d["current"]["week_rating_avg"] is None
        assert d["current"]["manager_rating_avg"] is None and all(p["verdict"] is None for p in d["projects"])
        if who in ("cy", "bo", "pat"):  # those who write weekly reports
            assert (await viewer.get(f"{WR}/mine")).json()["in_group"] is True
    # Group managers review their group's reports whether or not they write any: the Weekly Report menu shows for them.
    for manager in (org["ana_client"], org["ben_client"], bo_client):
        assert (await manager.get(f"{API}/auth/me")).json()["permissions"]["work_reports.review"] == "department"
    assert "work_reports.review" not in (await pat_client.get(f"{API}/auth/me")).json()["permissions"]
    pat_view = (await pat_client.get(COMPANY, params={"weeks": 4})).json()
    assert [p["income"] for p in pat_view["projects"]] == ["200.00"]  # Bo's project isn't there
    assert "300.00" not in str(pat_view["projects"]) and pat_view["money"]["income"] == "200.00"

    # The group's analysis is one, made once from what its people may see, and reads the same for an administrator,
    # the group's manager and its employees.
    await use_ai(admin)
    made = await admin.post(f"{COMPANY}/analysis", params={"weeks": 4, "department_id": platform["id"]})
    assert made.status_code == 200, made.text
    assert len(fake_ai.company) == 1  # one request for the group
    assert "Bo Boss" not in fake_ai.company[0] and "Pat Member" not in fake_ai.company[0]
    assert "Revenue credited to them: 200," in fake_ai.company[0] and "income 300" not in fake_ai.company[0]
    read = [
        (await viewer.get(COMPANY, params={"weeks": 4, "department_id": platform["id"]})).json()
        for viewer in (admin, bo_client, pat_client)
    ]
    assert read[0]["staff"] is False and read[1]["staff"] is True and read[2]["staff"] is True
    assert read[0]["stale"] is False
    analyses = [d["analysis"] for d in read]
    assert analyses[0] is not None and analyses[0]["summary"] == "Pat Member shipped the login page."
    assert analyses[0] == analyses[1] == analyses[2]


def test_employees_read_their_groups_names_but_not_a_hidden_managers() -> None:
    def person(name: str) -> SimpleNamespace:
        return SimpleNamespace(employee=SimpleNamespace(full_name=name))

    o = SimpleNamespace(projects=[SimpleNamespace(name="Portal")], people=[person("Pat Member"), person("Ben Lee")])
    content = {
        **ANALYSIS,
        "summary": "Pat Member and Ben Lee shipped it; Boris Boss approved. Boris was away, Ben wasn't.",
    }
    seen = company_module.for_staff(content, o, ["Boris Boss", "Ben Smith"])  # type: ignore[arg-type]
    # Ben Smith shares a first name with Ben Lee, who is shown: only his full name goes.
    assert seen["summary"] == "Pat Member and Ben Lee shipped it; a teammate approved. a teammate was away, Ben wasn't."
    assert seen["attention"][0]["person"] == "a teammate"  # a raw "Person 1": a label never mapped
    assert seen["recommendations"] == ["Give a teammate staging access"]
