"""AI under Settings → AI, and weekly plans read into their tasks by AI. The AI service itself is replaced by a fake
(ai.service.complete_json), which records what it was asked."""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.core.db import SessionLocal
from app.modules.ai import api as ai_api
from app.modules.ai import service as ai_service
from tests.conftest import ClientFactory
from tests.test_work_reports import WR, Team, body, team, this_week  # noqa: F401  (team is a fixture)

API = "/api/v1"
PLAN = (
    "<p><strong>1. Calisen – Development Work</strong></p><h3>EMH-142: MI Triage Dashboard</h3>"
    "<ul><li><p>Deliver a stable dashboard for the EDF demo on Friday.</p></li></ul>"
    "<p><strong>2. Outlier</strong></p><ul><li><p>Continue the Anastas project.</p></li></ul>"
)
# What the plan editor sends as lines: every paragraph, headings included.
LINES = [{"text": "<strong>1. Calisen – Development Work</strong>"}, {"text": "EMH-142: MI Triage Dashboard"},
         {"text": "Deliver a stable dashboard for the EDF demo on Friday."}, {"text": "<strong>2. Outlier</strong>"},
         {"text": "Continue the Anastas project."}]  # fmt: skip
TASKS = [
    "Calisen, EMH-142: deliver a stable dashboard for the EDF demo on Friday",
    "Outlier: continue the Anastas project",
]


SUMMARY = {
    "headline": "The dashboard is on track; the Anastas project keeps slipping.",
    "summary": "Two weeks of steady dashboard work.",
    "still_open": [
        {"task": "Outlier: continue the Anastas project", "first_planned": "week of 2026-11-02", "weeks_planned": 2}
    ],
    "suggested_focus": [{"task": "Deliver the dashboard", "why": "EDF demo on Friday"}],
    "prioritisation": "Client work first; Outlier work slips.",
    "risks": ["The Anastas project has slipped two weeks running"],
}  # fmt: skip


class FakeAi:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.fail = False
        self.items = TASKS

    async def __call__(self, cfg: Any, *, system: str, user: str, schema: dict, max_tokens: int, **_: Any) -> Any:
        self.calls.append(user)
        if self.fail:
            raise ai_service.AiUnavailable("The AI service could not be reached")
        if "headline" in schema["properties"]:
            return dict(SUMMARY)
        return {"items": list(self.items)}


@pytest.fixture
def fake_ai(monkeypatch: pytest.MonkeyPatch) -> FakeAi:
    fake = FakeAi()
    monkeypatch.setattr(ai_service, "complete_json", fake)
    monkeypatch.setattr(ai_api, "complete_json", fake)
    return fake


async def use_ai(admin: httpx.AsyncClient) -> None:
    res = await admin.put(f"{API}/settings/ai", json={"provider": "anthropic", "api_key": "sk-ant-test-1234"})
    assert res.status_code == 200, res.text


async def test_only_administrators_set_up_ai_and_the_key_is_never_shown(
    admin: httpx.AsyncClient, client_as: ClientFactory, fake_ai: FakeAi
) -> None:
    employee = await client_as("employee")
    assert (await employee.get(f"{API}/settings/ai")).status_code == 403
    assert (await employee.put(f"{API}/settings/ai", json={"provider": "openai"})).status_code == 403

    empty = (await admin.get(f"{API}/settings/ai")).json()
    assert (empty["has_key"], empty["provider"], empty["default_models"]["anthropic"]) == (
        False,
        "anthropic",
        "claude-opus-5-5",
    )
    assert (await admin.post(f"{API}/settings/ai/test")).status_code == 422

    await use_ai(admin)
    saved = (await admin.get(f"{API}/settings/ai")).json()
    assert (saved["has_key"], saved["key_hint"], saved["model"]) == (True, "1234", None)
    assert "sk-ant-test-1234" not in str(saved)
    test = (await admin.post(f"{API}/settings/ai/test")).json()
    assert test["ok"] is True and test["items"] == TASKS

    # Saving without a key keeps it; another provider needs its own key.
    kept = (await admin.put(f"{API}/settings/ai", json={"provider": "anthropic", "model": "claude-sonnet-5-5"})).json()
    assert kept["has_key"] is True and kept["model"] == "claude-sonnet-5-5"
    switched = (await admin.put(f"{API}/settings/ai", json={"provider": "openai"})).json()
    assert switched["provider"] == "openai" and switched["has_key"] is False

    fake_ai.fail = True
    await admin.put(f"{API}/settings/ai", json={"provider": "openai", "api_key": "sk-openai-5678"})
    failed = (await admin.post(f"{API}/settings/ai/test")).json()
    assert failed == {"ok": False, "message": "The AI service could not be reached", "items": []}


async def test_with_ai_the_plan_is_read_into_its_tasks(team: Team, admin: httpx.AsyncClient, fake_ai: FakeAi) -> None:  # noqa: F811
    week = await this_week(team.me)
    # Without AI: one item per line, headings included.
    saved = (await team.me.put(f"{WR}/mine/{week}", json=body(team.project, plans=LINES, plan_html=PLAN))).json()
    assert len(saved["plans"]) == 5 and fake_ai.calls == []

    await use_ai(admin)
    saved = (
        await team.me.put(
            f"{WR}/mine/{week}", json=body(team.project, plans=LINES, plan_html=PLAN, version=saved["version"])
        )
    ).json()
    assert [p["text"] for p in saved["plans"]] == TASKS
    assert len(fake_ai.calls) == 1 and "EDF demo" in fake_ai.calls[0]

    # The same plan again: not read again, and its items stay as they are.
    first_ids = [p["id"] for p in saved["plans"]]
    saved = (
        await team.me.put(
            f"{WR}/mine/{week}", json=body(team.project, plans=LINES, plan_html=PLAN, version=saved["version"])
        )
    ).json()
    assert len(fake_ai.calls) == 1 and [p["id"] for p in saved["plans"]] == first_ids

    # A changed plan is read again; an item worded the same keeps its id (and anything marked on it).
    fake_ai.items = [TASKS[0], "Outlier: finish the Anastas project", "Upwork: send 10 proposals"]
    saved = (
        await team.me.put(
            f"{WR}/mine/{week}",
            json=body(
                team.project, plans=LINES, plan_html=PLAN + "<p>Upwork: 10 proposals</p>", version=saved["version"]
            ),
        )
    ).json()
    assert len(fake_ai.calls) == 2
    assert [p["text"] for p in saved["plans"]] == fake_ai.items and saved["plans"][0]["id"] == first_ids[0]


async def test_when_ai_fails_the_lines_are_used(team: Team, admin: httpx.AsyncClient, fake_ai: FakeAi) -> None:  # noqa: F811
    await use_ai(admin)
    fake_ai.fail = True
    week = await this_week(team.me)
    last = week - timedelta(days=7)
    saved = await team.me.put(f"{WR}/mine/{last}", json=body(team.project, plans=LINES, plan_html=PLAN))
    assert saved.status_code == 200, saved.text
    assert len(saved.json()["plans"]) == 5 and len(fake_ai.calls) == 1
    # Opening this week doesn't try again (that would slow every visit); the next save does.
    mine = (await team.me.get(f"{WR}/mine")).json()
    assert len(mine["previous_plans"]) == 5 and len(fake_ai.calls) == 1


async def test_a_plan_saved_before_ai_is_read_when_it_is_to_be_marked(
    team: Team,  # noqa: F811
    admin: httpx.AsyncClient,
    fake_ai: FakeAi,
) -> None:
    week = await this_week(team.me)
    last = week - timedelta(days=7)
    await team.me.put(f"{WR}/mine/{last}", json=body(team.project, plans=LINES, plan_html=PLAN, submit=True))
    await use_ai(admin)

    mine = (await team.me.get(f"{WR}/mine")).json()
    assert [p["text"] for p in mine["previous_plans"]] == TASKS and len(fake_ai.calls) == 1
    assert len((await team.me.get(f"{WR}/mine")).json()["previous_plans"]) == 2 and len(fake_ai.calls) == 1

    # Read under earlier instructions (service.PLAN_READING) and nothing marked yet: read again when next needed.
    async with SessionLocal() as s:
        await s.execute(
            text("UPDATE work_reports SET plan_items_hash = 'read-by-v1' WHERE week_start = :w"), {"w": last}
        )
        await s.commit()
    mine = (await team.me.get(f"{WR}/mine")).json()
    assert len(mine["previous_plans"]) == 2 and len(fake_ai.calls) == 2

    # Once an item is marked, the items stay as they are, even if the plan is read differently later.
    first = mine["previous_plans"][0]["id"]
    res = await team.me.put(
        f"{WR}/mine/{week}", json=body(team.project, previous_outcomes=[{"plan_id": first, "outcome": "done"}])
    )
    assert res.status_code == 200, res.text
    # As if the plan hadn't been read by AI yet:
    async with SessionLocal() as s:
        await s.execute(text("UPDATE work_reports SET plan_items_hash = NULL WHERE week_start = :w"), {"w": last})
        await s.commit()
    again = (await team.me.get(f"{WR}/mine")).json()
    assert [p["outcome"] for p in again["previous_plans"]] == ["done", None] and len(fake_ai.calls) == 2


# ---- the AI summary of someone's recent reports -------------------------------------------------------------------


async def test_a_summary_of_recent_reports_for_them_and_their_reviewers(
    team: Team,  # noqa: F811
    admin: httpx.AsyncClient,
    client_as: ClientFactory,
    fake_ai: FakeAi,
) -> None:
    url = f"{WR}/people/{team.me_id}/insight"
    stranger = await client_as("employee")
    assert (await stranger.get(url)).status_code == 403

    # Nothing to summarise yet, and no AI.
    state = (await team.me.get(url)).json()
    assert (state["available"], state["has_reports"], state["insight"]) == (False, False, None)
    week = await this_week(team.me)
    last = week - timedelta(days=7)
    await team.me.put(f"{WR}/mine/{last}", json=body(team.project, plans=LINES, plan_html=PLAN, submit=True))
    assert (await team.me.post(url)).status_code == 422  # AI isn't set up

    await use_ai(admin)
    mine = (await team.me.get(f"{WR}/mine")).json()  # last week's plan is read into tasks here
    first = mine["previous_plans"][0]["id"]
    await team.me.put(
        f"{WR}/mine/{week}", json=body(team.project, previous_outcomes=[{"plan_id": first, "outcome": "done"}])
    )
    state = (await team.me.get(url)).json()
    assert (state["available"], state["has_reports"], state["stale"], state["insight"]) == (True, True, True, None)

    made = await team.manager.post(url)  # their reviewer
    assert made.status_code == 200, made.text
    insight = made.json()["insight"]
    assert insight["headline"] == SUMMARY["headline"] and insight["still_open"][0]["weeks_planned"] == 2
    assert made.json()["stale"] is False and insight["model"] == "claude-opus-5-5"
    # What was sent: the reports, with how each plan item went; not the person's name.
    sent = fake_ai.calls[-1]
    assert f"[done] {TASKS[0]}" in sent and f"[not marked yet] {TASKS[1]}" in sent
    assert "Built the login page" in sent and "Eli Employee" not in sent

    # The team view shows its one line; a new report makes it out of date until it's made again.
    rows = (await team.manager.get(f"{WR}/team")).json()["rows"]
    assert rows[0]["headline"] == SUMMARY["headline"]
    current = (await team.me.get(f"{WR}/mine")).json()["report"]
    await team.me.put(
        f"{WR}/mine/{week}", json=body(team.project, done="Shipped sign-up.", submit=True, version=current["version"])
    )
    assert (await team.me.get(url)).json()["stale"] is True

    fake_ai.fail = True
    failed = await team.me.post(url)
    assert failed.status_code == 422 and "could not be reached" in failed.json()["detail"]
