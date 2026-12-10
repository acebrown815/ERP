"""Weekly work reports: writing and submitting, the manager's review and comments, notifications, the Friday reminder
and Monday's missing reports, and the Watchlist signals (work_reports module)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import text

from app.core.db import SessionLocal
from app.modules.work_reports import api as work_reports
from tests import factories
from tests.conftest import ClientFactory

API = "/api/v1"
WR = f"{API}/work-reports"


class Team:
    def __init__(self) -> None:
        self.manager: httpx.AsyncClient
        self.manager_id: str
        self.me: httpx.AsyncClient
        self.me_id: str
        self.project: str
        self.other_project: str


async def set_manager(employee_id: str, manager_id: str | None) -> None:
    async with SessionLocal() as s:
        await s.execute(
            text("UPDATE employees SET reports_to_id = :m WHERE id = :e"),
            {"m": uuid.UUID(manager_id) if manager_id else None, "e": uuid.UUID(employee_id)},
        )
        await s.commit()


async def reports_started(weeks_ago: int) -> None:
    """As if weekly reports had been in use for a while: weeks before the first report are never "missing"."""
    async with SessionLocal() as s:
        await s.execute(text(f"UPDATE work_reports SET created_at = created_at - interval '{weeks_ago} weeks'"))
        await s.commit()


async def notes_for(client: httpx.AsyncClient) -> list[dict]:
    return (await client.get(f"{API}/notifications")).json()["items"]


async def kinds(client: httpx.AsyncClient) -> list[str]:
    return [n["kind"] for n in await notes_for(client)]


@pytest.fixture
async def team(client_as: ClientFactory) -> Team:
    t = Team()
    t.manager = await client_as("project_manager")
    t.manager_id = await factories.employee("Mia Manager", user_id=t.manager.user_id)  # type: ignore[attr-defined]
    t.me = await client_as("project_manager")
    t.me_id = await factories.employee("Eli Employee", user_id=t.me.user_id)  # type: ignore[attr-defined]
    await set_manager(t.me_id, t.manager_id)
    customer = await factories.customer("Client")
    t.project = await factories.project("Portal", customer, [(t.me_id, Decimal(100))])
    t.other_project = await factories.project("Not Mine", customer, [(t.manager_id, Decimal(100))])
    return t


async def this_week(c: httpx.AsyncClient) -> date:
    return date.fromisoformat((await c.get(f"{WR}/mine")).json()["this_week"])


def body(project: str, **kw: object) -> dict:
    out: dict = {
        "projects": [{"project_id": project, "status": "on_track", "share": 80, "note": "Login page"}],
        "done": "Built the login page and fixed two bugs.",
        "plans": [{"text": "Finish sign-up"}, {"text": "Write tests"}],
        "blockers": "",
        "need_help": False,
        "week_rating": 4,
    }
    out.update(kw)
    return out


async def test_an_employee_writes_a_draft_then_submits_and_their_manager_is_told(team: Team) -> None:
    week = await this_week(team.me)
    mine = (await team.me.get(f"{WR}/mine")).json()
    assert mine["report"] is None and mine["can_edit"] is True
    assert [p["name"] for p in mine["project_options"]] == ["Portal"]

    draft = await team.me.put(f"{WR}/mine/{week}", json=body(team.project))
    assert draft.status_code == 200, draft.text
    assert draft.json()["status"] == "draft"
    # A draft is the employee's own: the manager neither sees it nor hears about it.
    assert (await team.manager.get(f"{WR}/{draft.json()['id']}")).status_code == 404
    assert "work_report_submitted" not in await kinds(team.manager)

    sent = await team.me.put(f"{WR}/mine/{week}", json=body(team.project, submit=True, version=draft.json()["version"]))
    assert sent.status_code == 200, sent.text
    report = sent.json()
    assert report["status"] == "submitted" and report["submitted_at"]
    assert report["projects"] == [
        {
            "project_id": team.project,
            "project_name": "Portal",
            "status": "on_track",
            "share": 80,
            "note": "Login page",
            "tasks": [],
        }
    ]
    assert [p["text"] for p in report["plans"]] == ["Finish sign-up", "Write tests"]
    assert "work_report_submitted" in await kinds(team.manager)

    detail = (await team.manager.get(f"{WR}/{report['id']}")).json()
    assert detail["can_review"] is True and detail["is_author"] is False
    assert detail["report"]["employee_name"] == "Eli Employee"


async def test_rich_text_is_kept_as_written_and_cleaned(team: Team) -> None:
    week = await this_week(team.me)
    plan = '<p>Finish <em>sign-up</em></p><ul><li><p>Write tests<img src=x onerror="alert(1)"></p></li></ul>'
    saved = await team.me.put(
        f"{WR}/mine/{week}",
        json=body(
            team.project,
            done="<p>Shipped <strong>login</strong></p><script>alert(1)</script>",
            plans=[{"text": "Finish <em>sign-up</em>"}, {"text": "Write tests"}],
            plan_html=plan,
        ),
    )
    assert saved.status_code == 200, saved.text
    report = saved.json()
    assert report["done"] == "<p>Shipped <strong>login</strong></p>"
    # The plan reopens as it was typed (paragraphs stay paragraphs, bullets stay bullets), without the unsafe parts.
    assert report["plan_html"] == "<p>Finish <em>sign-up</em></p><ul><li><p>Write tests</p></li></ul>"
    assert [p["text"] for p in report["plans"]] == ["Finish <em>sign-up</em>", "Write tests"]

    # No plan lines: nothing is kept as the plan.
    again = await team.me.put(
        f"{WR}/mine/{week}", json=body(team.project, plans=[], plan_html="<p></p>", version=report["version"])
    )
    assert again.json()["plan_html"] == "" and again.json()["plans"] == []


async def test_a_plan_can_have_as_many_lines_as_needed(team: Team) -> None:
    week = await this_week(team.me)
    lines = [{"text": f"Task {i}"} for i in range(1, 41)]
    saved = await team.me.put(f"{WR}/mine/{week}", json=body(team.project, plans=lines))
    assert saved.status_code == 200, saved.text
    assert len(saved.json()["plans"]) == 40


async def test_reports_are_private_to_the_author_and_their_reviewers(team: Team, client_as: ClientFactory) -> None:
    week = await this_week(team.me)
    report = (await team.me.put(f"{WR}/mine/{week}", json=body(team.project, submit=True))).json()
    stranger = await client_as("project_manager")
    await factories.employee("Sam Stranger", user_id=stranger.user_id)  # type: ignore[attr-defined]
    assert (await stranger.get(f"{WR}/{report['id']}")).status_code == 404
    assert (await stranger.post(f"{WR}/{report['id']}/review", json={"rating": 1})).status_code == 404
    assert (await stranger.get(f"{WR}/team")).status_code == 403
    assert (await stranger.get(f"{WR}/people/{team.me_id}/trend")).status_code == 403
    # Administrators review everyone (work_reports.review).
    admin = await client_as("admin")
    assert (await admin.get(f"{WR}/{report['id']}")).json()["can_review"] is True


async def test_a_report_page_switches_to_other_weeks_and_to_the_people_you_review(
    team: Team, client_as: ClientFactory
) -> None:
    week = await this_week(team.me)
    last = week - timedelta(days=7)
    sent = (await team.me.put(f"{WR}/mine/{last}", json=body(team.project, submit=True))).json()
    draft = (await team.me.put(f"{WR}/mine/{week}", json=body(team.project))).json()

    # Their own: every week, drafts too; nobody else's.
    mine = (await team.me.get(f"{WR}/browse", params={"employee_id": team.me_id})).json()
    assert [p["name"] for p in mine["people"]] == ["Eli Employee"]
    assert [w["report_id"] for w in mine["weeks"]] == [draft["id"], sent["id"]]

    # Their manager: themselves first, then whom they review with a submitted report; only submitted weeks.
    theirs = (await team.manager.get(f"{WR}/browse", params={"employee_id": team.me_id})).json()
    assert [p["name"] for p in theirs["people"]] == ["Mia Manager", "Eli Employee"]
    assert [w["report_id"] for w in theirs["weeks"]] == [sent["id"]]

    # Someone they review with nothing submitted yet (their progress page): listed, with no weeks.
    quiet = await client_as("project_manager")
    quiet_id = await factories.employee("Quinn Quiet", user_id=quiet.user_id)  # type: ignore[attr-defined]
    await set_manager(quiet_id, team.manager_id)
    none_yet = (await team.manager.get(f"{WR}/browse", params={"employee_id": quiet_id})).json()
    assert [p["name"] for p in none_yet["people"]] == ["Mia Manager", "Eli Employee", "Quinn Quiet"]
    assert none_yet["weeks"] == []

    # Not someone they review.
    assert (await team.me.get(f"{WR}/browse", params={"employee_id": team.manager_id})).status_code == 403
    stranger = await client_as("project_manager")
    await factories.employee("Sam Stranger", user_id=stranger.user_id)  # type: ignore[attr-defined]
    assert (await stranger.get(f"{WR}/browse", params={"employee_id": team.me_id})).status_code == 403

    # Administrators: everyone with a submitted report.
    admin = await client_as("admin")
    everyone = (await admin.get(f"{WR}/browse", params={"employee_id": team.me_id})).json()
    assert "Eli Employee" in [p["name"] for p in everyone["people"]]
    assert [w["report_id"] for w in everyone["weeks"]] == [sent["id"]]


async def test_the_report_is_checked(team: Team) -> None:
    week = await this_week(team.me)
    not_mine = await team.me.put(
        f"{WR}/mine/{week}", json=body(team.other_project, projects=[{"project_id": team.other_project}])
    )
    assert not_mine.status_code == 422
    too_much = await team.me.put(
        f"{WR}/mine/{week}",
        json=body(team.project, projects=[{"project_id": team.project, "share": 60}, {"project_id": team.project}]),
    )
    assert too_much.status_code == 422
    over = await team.me.put(
        f"{WR}/mine/{week}", json=body(team.project, projects=[{"project_id": team.project, "share": 120}])
    )
    assert over.status_code == 422
    empty = await team.me.put(f"{WR}/mine/{week}", json=body(team.project, done="  ", submit=True))
    assert empty.status_code == 422
    assert "done" in {e["field"] for e in empty.json()["errors"]}
    future = await team.me.put(f"{WR}/mine/{week + timedelta(days=7)}", json=body(team.project))
    assert future.status_code == 422
    tuesday = await team.me.put(f"{WR}/mine/{week + timedelta(days=1)}", json=body(team.project))
    assert tuesday.status_code == 422


async def test_last_weeks_plan_is_marked_in_this_weeks_report(team: Team) -> None:
    week = await this_week(team.me)
    last = week - timedelta(days=7)
    plan = "<p>Finish <strong>sign-up</strong></p><p>Write tests</p>"
    previous = (await team.me.put(f"{WR}/mine/{last}", json=body(team.project, plan_html=plan, submit=True))).json()
    assert previous["late"] is True  # submitted after last Friday's deadline

    mine = (await team.me.get(f"{WR}/mine")).json()
    plans = mine["previous_plans"]
    assert [p["text"] for p in plans] == ["Finish sign-up", "Write tests"]
    assert mine["previous_plan_html"] == plan  # to mark the items in place
    outcomes = [{"plan_id": plans[0]["id"], "outcome": "done"}, {"plan_id": plans[1]["id"], "outcome": "partly"}]
    report = (await team.me.put(f"{WR}/mine/{week}", json=body(team.project, previous_outcomes=outcomes))).json()
    assert report["completion"] == "0.75"
    assert [p["outcome"] for p in report["previous_plans"]] == ["done", "partly"]
    assert report["previous_plan_html"] == plan  # shown as written, above the marked items

    # Editing a plan line keeps its outcome; plan lines from another week can't be marked.
    kept = [{"id": plans[0]["id"], "text": "Finish sign-up (all of it)"}]
    await team.me.put(f"{WR}/mine/{last}", json=body(team.project, plans=kept, version=previous["version"]))
    again = (await team.me.get(f"{WR}/mine")).json()["previous_plans"]
    assert [(p["text"], p["outcome"]) for p in again] == [("Finish sign-up (all of it)", "done")]
    wrong = await team.me.put(
        f"{WR}/mine/{week}",
        json=body(team.project, previous_outcomes=[{"plan_id": report["plans"][0]["id"], "outcome": "done"}]),
    )
    assert wrong.status_code == 422


async def test_the_manager_rates_and_comments_and_the_employee_is_told(team: Team) -> None:
    week = await this_week(team.me)
    report = (await team.me.put(f"{WR}/mine/{week}", json=body(team.project, submit=True))).json()

    said = await team.manager.post(f"{WR}/{report['id']}/comments", json={"body": "Nice work on the login page."})
    assert said.status_code == 201, said.text
    assert "work_report_comment" in await kinds(team.me)
    reply = await team.me.post(f"{WR}/{report['id']}/comments", json={"body": "Thanks!"})
    assert reply.status_code == 201
    manager_notes = [n for n in await notes_for(team.manager) if n["kind"] == "work_report_comment"]
    assert manager_notes and "replied" in manager_notes[0]["title"]

    # The employee can't rate their own report.
    assert (await team.me.post(f"{WR}/{report['id']}/review", json={"rating": 5})).status_code == 403
    rated = await team.manager.post(f"{WR}/{report['id']}/review", json={"rating": 4})
    assert rated.status_code == 200 and rated.json()["manager_rating"] == 4
    assert rated.json()["reviewed_by_name"]
    assert "work_report_reviewed" in await kinds(team.me)

    # Reviewed: no more changes.
    locked = await team.me.put(f"{WR}/mine/{week}", json=body(team.project, done="Rewritten"))
    assert locked.status_code == 409
    detail = (await team.me.get(f"{WR}/{report['id']}")).json()
    assert [c["body"] for c in detail["comments"]] == ["Nice work on the login page.", "Thanks!"]
    assert detail["is_author"] is True and detail["can_review"] is False


async def test_need_help_reaches_the_manager_straight_away(team: Team) -> None:
    week = await this_week(team.me)
    await team.me.put(f"{WR}/mine/{week}", json=body(team.project, need_help=True, blockers="Waiting for API keys"))
    help_notes = [n for n in await notes_for(team.manager) if n["kind"] == "work_report_help"]
    assert len(help_notes) == 1 and help_notes[0]["body"] == "Waiting for API keys"
    # Saving again with it still on doesn't repeat it.
    await team.me.put(f"{WR}/mine/{week}", json=body(team.project, need_help=True, blockers="Still waiting"))
    assert len([n for n in await notes_for(team.manager) if n["kind"] == "work_report_help"]) == 1

    # Still a draft, yet counted the same everywhere, with what they need help with.
    team_week = (await team.manager.get(f"{WR}/team")).json()
    row = team_week["rows"][0]
    # Past Friday's deadline (a run on Friday evening or the weekend) an unsent draft counts as missing.
    expected = ("missing",) if team_week["deadline_passed"] else ("draft", "not_due")
    assert row["state"] in expected and row["report_id"] is None
    assert row["need_help"] is True and row["help_note"] == "Still waiting"
    trend = (await team.manager.get(f"{WR}/people/{team.me_id}/trend")).json()
    assert trend["weeks"][-1]["need_help"] is True
    # Switched off again: no longer asking, and a draft's blocker text stays private.
    draft = await team.me.put(f"{WR}/mine/{week}", json=body(team.project, need_help=False, blockers="Sorted"))
    row = (await team.manager.get(f"{WR}/team")).json()["rows"][0]
    assert row["need_help"] is False and row["help_note"] is None
    # Submitted with a blocker written but the box not ticked: the reviewer sees the blocker.
    await team.me.put(
        f"{WR}/mine/{week}",
        json=body(team.project, blockers="Payment not confirmed", submit=True, version=draft.json()["version"]),
    )
    row = (await team.manager.get(f"{WR}/team")).json()["rows"][0]
    assert row["need_help"] is False and row["help_note"] == "Payment not confirmed"


async def test_they_mark_their_own_blocker_resolved_and_it_shows_in_their_progress(team: Team) -> None:
    week = await this_week(team.me)
    last = week - timedelta(days=7)
    report = (
        await team.me.put(f"{WR}/mine/{last}", json=body(team.project, blockers="No API keys", submit=True))
    ).json()
    url = f"{WR}/{report['id']}/help"
    assert (
        await team.manager.post(url, json={"resolved": True})
    ).status_code == 403  # theirs to mark, not the manager's
    # Still open: this week's page reminds them of it.
    assert (await team.me.get(f"{WR}/mine")).json()["previous_help"]["blockers"] == "No API keys"

    done = await team.me.post(url, json={"resolved": True})
    assert done.status_code == 200, done.text
    assert done.json()["help_resolved_at"] and done.json()["help_resolved_by_name"]
    assert "work_report_help_resolved" in await kinds(team.manager)
    assert (await team.me.get(f"{WR}/mine")).json()["previous_help"] is None
    row = (await team.manager.get(f"{WR}/team", params={"week": str(last)})).json()["rows"][0]
    assert row["help_note"] == "No API keys" and row["help_resolved"] is True
    trend = (await team.manager.get(f"{WR}/people/{team.me_id}/trend")).json()["weeks"][-2]
    assert (trend["blockers"], trend["help_resolved"]) == (True, True)
    history = (await team.me.get(f"{WR}/mine/history")).json()[0]
    assert (history["blockers"], history["help_resolved"]) == (True, True)

    # Open again.
    reopened = (await team.me.post(url, json={"resolved": False})).json()
    assert reopened["help_resolved_at"] is None and reopened["help_resolved_by_name"] is None
    row = (await team.manager.get(f"{WR}/team", params={"week": str(last)})).json()["rows"][0]
    assert row["help_resolved"] is False


async def test_a_report_without_blockers_has_nothing_to_resolve(team: Team) -> None:
    week = await this_week(team.me)
    report = (await team.me.put(f"{WR}/mine/{week}", json=body(team.project, submit=True))).json()
    assert (await team.me.post(f"{WR}/{report['id']}/help", json={"resolved": True})).status_code == 422


async def test_without_a_manager_administrators_review(team: Team, client_as: ClientFactory) -> None:
    admin = await client_as("admin")
    await set_manager(team.me_id, None)
    week = await this_week(team.me)
    await team.me.put(f"{WR}/mine/{week}", json=body(team.project, submit=True))
    assert "work_report_submitted" in await kinds(admin)
    assert "work_report_submitted" not in await kinds(team.manager)
    assert (await team.manager.get(f"{WR}/team")).status_code == 403


async def test_the_team_view_shows_who_reported(team: Team, client_as: ClientFactory) -> None:
    second = await client_as("project_manager")
    second_id = await factories.employee("Ana Second", user_id=second.user_id)  # type: ignore[attr-defined]
    await set_manager(second_id, team.manager_id)
    await factories.employee("No Sign-in")  # no sign-in: not asked to report
    week = await this_week(team.me)
    last = week - timedelta(days=7)
    await team.me.put(f"{WR}/mine/{last}", json=body(team.project, submit=True, need_help=True))
    await reports_started(weeks_ago=4)

    view = (await team.manager.get(f"{WR}/team", params={"week": str(last)})).json()
    assert view["deadline_passed"] is True
    rows = {r["employee_name"]: r for r in view["rows"]}
    assert set(rows) == {"Eli Employee", "Ana Second"}
    assert rows["Eli Employee"]["state"] == "late" and rows["Eli Employee"]["need_help"] is True
    assert rows["Eli Employee"]["projects"] == ["Portal"]
    assert rows["Ana Second"]["state"] == "missing" and rows["Ana Second"]["report_id"] is None
    assert (await team.me.get(f"{WR}/mine")).json()["reviews_others"] is False
    assert (await team.manager.get(f"{WR}/mine")).json()["reviews_others"] is True


async def test_daily_notes_belong_to_the_week(team: Team) -> None:
    week = await this_week(team.me)
    res = await team.me.put(f"{WR}/daily/{week}", json={"text": "Set up the project"})
    assert res.status_code == 200 and res.json() == [{"day": str(week), "text": "Set up the project"}]
    assert (await team.me.get(f"{WR}/mine")).json()["daily_notes"][0]["text"] == "Set up the project"
    cleared = await team.me.put(f"{WR}/daily/{week}", json={"text": ""})
    assert cleared.json() == []
    later = await team.me.put(f"{WR}/daily/{week + timedelta(days=14)}", json={"text": "x"})
    assert later.status_code == 422


async def test_the_trend_shows_on_time_completion_and_time(team: Team) -> None:
    week = await this_week(team.me)
    two_ago = week - timedelta(days=14)
    last = week - timedelta(days=7)
    first = (await team.me.put(f"{WR}/mine/{two_ago}", json=body(team.project, submit=True))).json()
    outcomes = [{"plan_id": p["id"], "outcome": "done"} for p in first["plans"]]
    await team.me.put(f"{WR}/mine/{last}", json=body(team.project, submit=True, previous_outcomes=outcomes))
    await reports_started(weeks_ago=4)

    trend = (await team.manager.get(f"{WR}/people/{team.me_id}/trend")).json()
    weeks = {w["week_start"]: w for w in trend["weeks"]}
    assert weeks[str(last)]["completion"] == "1.00"
    assert weeks[str(last)]["state"] == "late"
    assert weeks[str(week)]["state"] == "not_due"
    assert trend["submitted_rate"] is not None
    assert trend["time_shares"] == [{"project_id": team.project, "project_name": "Portal", "share": "80.0"}]
    assert (await team.me.get(f"{WR}/people/{team.me_id}/trend")).status_code == 200


async def test_a_manager_cant_be_themselves(admin: httpx.AsyncClient) -> None:
    emp = await factories.employee("Solo")
    current = (await admin.get(f"{API}/employees/{emp}")).json()
    res = await admin.patch(f"{API}/employees/{emp}", json={"version": current["version"], "reports_to_id": emp})
    assert res.status_code == 422


# ---- the worker: Friday's reminder, Monday's missing reports ----------------------------------------


async def test_friday_afternoon_reminds_and_monday_reports_the_missing(team: Team) -> None:
    week = await this_week(team.me)
    friday = week + timedelta(days=4)
    async with SessionLocal() as s:
        # Thursday: nothing yet. Friday 15:00 (company time is UTC in tests): a reminder, once.
        assert (
            await work_reports.send_reminders(
                s, datetime.combine(friday - timedelta(days=1), datetime.min.time(), UTC).replace(hour=15)
            )
            == 0
        )
        at_three = datetime.combine(friday, datetime.min.time(), UTC).replace(hour=15)
        assert await work_reports.send_reminders(s, at_three) == 2  # the employee and the manager, both staff
        await work_reports.send_reminders(s, at_three + timedelta(minutes=1))
        await s.commit()
    assert [n["kind"] for n in await notes_for(team.me)].count("work_report_due") == 1

    # The employee submits; on Monday morning only the manager's own missing report is raised.
    await team.me.put(f"{WR}/mine/{week}", json=body(team.project, submit=True))
    monday = datetime.combine(week + timedelta(days=7), datetime.min.time(), UTC)
    async with SessionLocal() as s:
        assert await work_reports.send_reminders(s, monday.replace(hour=8)) == 0
        assert await work_reports.send_reminders(s, monday.replace(hour=10)) == 1
        await s.commit()
    assert "work_report_missed" in await kinds(team.manager)
    assert "work_report_missed" not in await kinds(team.me)


# ---- Watchlist signals -----------------------------------------------------------------------------


async def test_watchlist_signals(team: Team) -> None:
    week = await this_week(team.me)
    blocked = {"projects": [{"project_id": team.project, "status": "blocked"}]}
    for k in (2, 1):
        await team.me.put(f"{WR}/mine/{week - timedelta(days=7 * k)}", json=body(team.project, submit=True, **blocked))
    await reports_started(weeks_ago=8)
    async with SessionLocal() as s:
        signals = await work_reports.watch_signals(s, week)
    by = {(x.name, x.code) for x in signals}
    assert ("Eli Employee", "blocked_weeks") in by
    assert ("Mia Manager", "report_missing") in by
    assert ("Eli Employee", "report_missing") not in by
    severity = {x.code: x.severity for x in signals if x.name == "Mia Manager"}
    assert severity["report_missing"] == "high"  # missed more than one of the last four


async def test_watchlist_shows_them(team: Team, admin: httpx.AsyncClient) -> None:
    week = await this_week(team.me)
    await team.me.put(f"{WR}/mine/{week - timedelta(days=14)}", json=body(team.project, submit=True))
    await reports_started(weeks_ago=8)
    flags = (await admin.get(f"{API}/reports/watchlist")).json()["flags"]
    missing = [f for f in flags if f["code"] == "report_missing"]
    assert {f["subject"] for f in missing} >= {"Eli Employee", "Mia Manager"}
    assert missing[0]["href"].startswith("/weekly-report/people/")


async def test_weeks_before_reports_were_first_used_are_never_missing(team: Team) -> None:
    week = await this_week(team.me)
    # Nobody has written one yet: nothing is missing, not even last week.
    async with SessionLocal() as s:
        assert await work_reports.watch_signals(s, week) == []
    view = (await team.manager.get(f"{WR}/team", params={"week": str(week - timedelta(days=7))})).json()
    assert view["deadline_passed"] is False
    assert {r["state"] for r in view["rows"]} == {"not_due"}

    # The first report, this week: earlier weeks still don't count.
    await team.me.put(f"{WR}/mine/{week}", json=body(team.project, submit=True))
    trend = (await team.manager.get(f"{WR}/people/{team.me_id}/trend")).json()
    assert {w["state"] for w in trend["weeks"][:-1]} == {"before"}
    assert trend["submitted_rate"] == "1.00"  # only this week counts, and it is in
    mine = (await team.me.get(f"{WR}/mine")).json()
    assert mine["due_text"] == "Friday 18:00 (UTC)"


# ---- who writes them: a role's "Write a weekly report every week" -------------------------------------


async def test_only_roles_that_write_weekly_reports_owe_them(
    team: Team, admin: httpx.AsyncClient, client_as: ClientFactory
) -> None:
    week = await this_week(team.me)
    # The Employee role doesn't write them: no page of their own, no reminder, never missing.
    staff = await client_as("employee")
    staff_id = await factories.employee("Sam Staff", user_id=staff.user_id)  # type: ignore[attr-defined]
    await set_manager(staff_id, team.manager_id)
    refused = await staff.get(f"{WR}/mine")
    assert refused.status_code == 403 and refused.json()["type"] == "forbidden"
    assert (await staff.put(f"{WR}/mine/{week}", json=body(team.project))).status_code == 403
    team_view = (await team.manager.get(f"{WR}/team")).json()
    assert "Sam Staff" not in str(team_view)
    async with SessionLocal() as s:
        friday = datetime.combine(week + timedelta(days=4), datetime.min.time(), UTC).replace(hour=15)
        assert await work_reports.send_reminders(s, friday) == 2  # the Project Managers only
        await s.commit()
    assert "work_report_due" not in await kinds(staff)

    # Someone who doesn't write them but has people reporting to them: their page is the team's reports.
    lead = await client_as("employee")
    lead_id = await factories.employee("Lee Lead", user_id=lead.user_id)  # type: ignore[attr-defined]
    await set_manager(staff_id, lead_id)
    assert (await lead.get(f"{WR}/mine")).json()["type"] == "reviews_only"

    # A role given it (Settings -> Roles) makes them write one.
    role = await admin.post(
        f"{API}/roles", json={"key": "writer", "name": "Writer", "grants": {"work_reports.submit": "own"}}
    )
    assert role.status_code == 201, role.text
    writer = await client_as("writer")
    await factories.employee("Wes Writer", user_id=writer.user_id)  # type: ignore[attr-defined]
    assert (await writer.get(f"{WR}/mine")).status_code == 200


async def test_the_employee_record_can_make_an_exception(
    team: Team, admin: httpx.AsyncClient, client_as: ClientFactory
) -> None:
    """Weekly report on the employee record: Not required (whatever the role) or Required (whatever the role)."""
    week = await this_week(team.me)

    async def weekly(employee_id: str, value: str) -> None:
        e = (await admin.get(f"{API}/employees/{employee_id}")).json()
        res = await admin.patch(
            f"{API}/employees/{employee_id}", json={"version": e["version"], "weekly_report": value}
        )
        assert res.status_code == 200 and res.json()["weekly_report"] == value, res.text

    # A Project Manager who doesn't write them: no page, no reminder, no permission in their menu.
    await weekly(team.me_id, "exempt")
    refused = await team.me.get(f"{WR}/mine")
    assert refused.status_code == 403 and "aren't required" in refused.json()["detail"]
    assert "work_reports.submit" not in (await team.me.get(f"{API}/auth/me")).json()["permissions"]
    async with SessionLocal() as s:
        friday = datetime.combine(week + timedelta(days=4), datetime.min.time(), UTC).replace(hour=15)
        assert await work_reports.send_reminders(s, friday) == 1  # the other Project Manager only
        await s.commit()

    # Someone whose role doesn't include them, required anyway.
    staff = await client_as("employee")
    staff_id = await factories.employee("Sam Staff", user_id=staff.user_id)  # type: ignore[attr-defined]
    assert (await staff.get(f"{WR}/mine")).status_code == 403
    await weekly(staff_id, "required")
    assert (await staff.get(f"{WR}/mine")).status_code == 200
    assert (await staff.get(f"{API}/auth/me")).json()["permissions"]["work_reports.submit"] == "own"

    # Back to the role.
    await weekly(team.me_id, "role")
    assert (await team.me.get(f"{WR}/mine")).status_code == 200
    bad = await admin.patch(f"{API}/employees/{staff_id}", json={"version": 2, "weekly_report": "sometimes"})
    assert bad.status_code == 422


async def test_tasks_of_a_project_are_picked_under_it(team: Team, admin: httpx.AsyncClient) -> None:
    async def task(project: str, title: str, **kw: object) -> str:
        res = await admin.post(f"{API}/tasks", json={"project_id": project, "title": title, **kw})
        assert res.status_code == 201, res.text
        return str(res.json()["id"])

    other = await task(team.project, "Write the docs", status="in_progress")
    mine = await task(team.project, "Build the login page", assignee_ids=[team.me_id])
    old = await task(team.project, "Set up the server", status="done")
    elsewhere = await task(team.other_project, "Not on Portal")
    async with SessionLocal() as s:
        await s.execute(
            text("UPDATE tasks SET completed_at = now() - interval '30 days' WHERE id = :id"), {"id": uuid.UUID(old)}
        )
        await s.commit()
    week = await this_week(team.me)

    # Theirs first; open ones, and none done long ago.
    choices = await team.me.get(f"{WR}/mine/tasks", params={"project_id": team.project, "week_start": str(week)})
    assert choices.status_code == 200, choices.text
    assert [(c["title"], c["mine"]) for c in choices.json()] == [
        ("Build the login page", True),
        ("Write the docs", False),
    ]
    assert (await team.me.get(f"{WR}/mine/tasks", params={"project_id": team.other_project})).status_code == 403

    line = {"project_id": team.project, "status": "on_track", "share": 80, "task_ids": [mine, other]}
    saved = await team.me.put(f"{WR}/mine/{week}", json=body(team.project, projects=[line]))
    assert saved.status_code == 200, saved.text
    assert [t["title"] for t in saved.json()["projects"][0]["tasks"]] == ["Write the docs", "Build the login page"]
    version = saved.json()["version"]

    # Only the project's own tasks.
    wrong = await team.me.put(
        f"{WR}/mine/{week}", json=body(team.project, version=version, projects=[{**line, "task_ids": [elsewhere]}])
    )
    assert wrong.status_code == 422
    assert "projects.0.task_ids" in {e["field"] for e in wrong.json()["errors"]}

    # Saved again without them, they're gone.
    cleared = await team.me.put(
        f"{WR}/mine/{week}", json=body(team.project, version=version, projects=[{**line, "task_ids": [mine]}])
    )
    assert [t["title"] for t in cleared.json()["projects"][0]["tasks"]] == ["Build the login page"]
    mine_now = (await team.me.get(f"{WR}/mine")).json()
    assert [t["id"] for t in mine_now["report"]["projects"][0]["tasks"]] == [mine]
