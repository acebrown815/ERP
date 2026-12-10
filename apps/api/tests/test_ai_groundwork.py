"""The AI groundwork and Ask the ERP: the usage log and its cost estimate (ai/service.py), the tool loop (run_tools),
ratings and Settings → AI → Usage (ai/feedback.py), and questions answered from the reports with the asker's
permissions (reporting/ask.py). The AI is always a fake."""

import re
import uuid
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.ai import api as ai_api
from app.modules.ai import service as ai_service
from app.modules.ai.models import AiCall
from app.modules.reporting.aitext import Masker
from tests.conftest import ClientFactory
from tests.factories import customer, employee, project, receipt_body
from tests.test_ai_plans import use_ai
from tests.test_payments import create_and_submit

D = Decimal
API = "/api/v1"
# Tomorrow: a bid's status time is the real now, so "hired in the last year" must reach past it.
TODAY = date.today() + timedelta(days=1)
CFG = ai_service.AiConfig("anthropic", "sk-ant-test", "claude-haiku-5-5")


@pytest.fixture(autouse=True)
def frozen() -> Iterator[None]:
    clock.freeze(TODAY)
    yield
    clock.freeze(None)


async def calls() -> list[AiCall]:
    async with SessionLocal() as s:
        return list((await s.execute(select(AiCall).order_by(AiCall.created_at))).scalars())


# ---- the usage log ------------------------------------------------------------------------------------------------


def test_cost_is_estimated_from_the_models_price() -> None:
    assert ai_service.cost("claude-opus-5-5", 1_000_000, 100_000) == D("6.000000")  # 4 in, plus 20 for a tenth out
    assert ai_service.cost("claude-haiku-5-5", 1000, 200) == D("0.000200")
    assert ai_service.cost("claude-opus-4-8", 1_000_000, 0) == D("5.000000")  # by the longest listed prefix
    assert ai_service.cost("gpt-4.1-mini-2025-04-14", 1_000_000, 0) == D("0.400000")
    assert ai_service.cost("some-new-model", 10, 10) is None


async def test_every_use_is_logged_with_tokens_and_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    async def answer(cfg: Any, *, usage: ai_service.Usage, **_: Any) -> Any:
        usage.add("claude-haiku-5-5", 1000, 200)
        return {"items": ["a"]}

    monkeypatch.setattr(ai_service, "_anthropic", answer)
    out = await ai_service.complete_json(
        CFG, system="s", user="u", schema={}, max_tokens=10, feature="plan_items", prompt_version="3"
    )
    assert out == {"items": ["a"]}

    async def refuse(cfg: Any, *, usage: ai_service.Usage, **_: Any) -> Any:
        usage.add("claude-haiku-5-5", 50, 0)
        raise ai_service.AiUnavailable("The AI service declined this request")

    monkeypatch.setattr(ai_service, "_anthropic", refuse)
    with pytest.raises(ai_service.AiUnavailable):
        await ai_service.complete_json(CFG, system="s", user="u", schema={}, max_tokens=10, feature="ask")

    ok, failed = await calls()
    assert (ok.feature, ok.prompt_version, ok.model, ok.ok) == ("plan_items", "3", "claude-haiku-5-5", True)
    assert (ok.input_tokens, ok.output_tokens, ok.cost_usd) == (1000, 200, D("0.000200"))
    assert (failed.feature, failed.ok, failed.error) == ("ask", False, "The AI service declined this request")


# ---- the tool loop ------------------------------------------------------------------------------------------------


def block(kind: str, **kw: Any) -> SimpleNamespace:
    return SimpleNamespace(type=kind, **kw)


def reply(stop: str, *content: SimpleNamespace) -> SimpleNamespace:
    usage = SimpleNamespace(input_tokens=100, output_tokens=10, cache_read_input_tokens=None)
    return SimpleNamespace(stop_reason=stop, content=list(content), usage=usage, model="claude-haiku-5-5")


class FakeClaude:
    """Looks something up every time it may, and answers when it may not."""

    requests: list[dict[str, Any]] = []

    def __init__(self, **_: Any) -> None:
        self.messages = SimpleNamespace(create=self.create)

    async def create(self, **request: Any) -> SimpleNamespace:
        FakeClaude.requests.append({**request, "messages": list(request["messages"])})  # as it was sent
        if request["tool_choice"]["type"] == "none":
            return reply("end_turn", block("text", text="Income was 1,000."))
        n = len(FakeClaude.requests)
        return reply(
            "tool_use", block("text", text="Looking."), block("tool_use", id=f"t{n}", name="money", input={"n": n})
        )


async def test_the_model_looks_things_up_then_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeClaude.requests = []
    monkeypatch.setattr(ai_service.anthropic, "AsyncAnthropic", FakeClaude)
    asked: list[tuple[str, dict]] = []

    async def call(name: str, args: dict[str, Any]) -> str:
        asked.append((name, args))
        if args["n"] == 2:
            raise ValueError("no such period")
        return "income 1,000"

    tool = ai_service.Tool("money", "Money per period", {"type": "object", "properties": {}})
    run = await ai_service.run_tools(
        CFG, system="s", user="How much came in?", tools=[tool], call=call, max_rounds=2, feature="ask"
    )
    assert run.answer == "Income was 1,000." and run.model == "claude-haiku-5-5"
    assert asked == [("money", {"n": 1}), ("money", {"n": 2})]
    assert [c["ok"] for c in run.calls] == [True, False]
    _, second, last = FakeClaude.requests
    assert [r["tool_choice"]["type"] for r in FakeClaude.requests] == ["auto", "auto", "none"]
    results = second["messages"][-1]["content"]
    assert results == [{"type": "tool_result", "tool_use_id": "t1", "content": "income 1,000", "is_error": False}]
    failed, nudge = last["messages"][-1]["content"]
    assert failed["is_error"] is True and "no such period" in failed["content"]
    assert nudge == {"type": "text", "text": ai_service.LAST_ROUND}
    [logged] = await calls()
    assert (logged.feature, logged.requests, logged.input_tokens, logged.output_tokens) == ("ask", 3, 300, 30)


def test_labels_the_ai_made_up_or_grouped_are_handled() -> None:
    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    m = Masker([(a, "Ann"), (b, "Bob"), (c, "Cy")])
    assert m.mask("Ann met Bob") == "Person 1 met Person 2"
    assert m.unmask("Persons 1 and 2 met Person 3") == "Ann and Bob met someone"  # Person 3 was never shown
    m.label(c)
    assert m.unmask("Persons 1, 2 and 3") == "Ann, Bob and Cy"


# ---- ratings and usage --------------------------------------------------------------------------------------------


async def test_people_rate_answers_and_admins_see_usage(admin: httpx.AsyncClient, client_as: ClientFactory) -> None:
    staff = await client_as("finance_manager")
    subject = str(uuid.uuid4())
    body = {"feature": "company_brief", "subject_id": subject, "rating": -1, "comment": "Missed the big customer"}
    res = await staff.put(f"{API}/ai/feedback", json={**body, "model": "claude-opus-5-5", "prompt_version": "2"})
    assert res.status_code == 200, res.text
    await staff.put(f"{API}/ai/feedback", json={**body, "rating": 1, "model": "claude-opus-5-5", "prompt_version": "2"})
    await admin.put(f"{API}/ai/feedback", json={"feature": "company_brief", "subject_id": subject, "rating": 1})
    mine = (
        await staff.get(f"{API}/ai/feedback/mine", params={"feature": "company_brief", "subject_ids": subject})
    ).json()
    assert [(m["rating"], m["comment"]) for m in mine] == [(1, "Missed the big customer")]
    assert (await staff.put(f"{API}/ai/feedback", json={**body, "rating": 0})).status_code == 422

    async with SessionLocal() as s:
        s.add(
            AiCall(
                feature="company_brief",
                provider="anthropic",
                model="claude-opus-5-5",
                requests=1,
                input_tokens=10_000,
                output_tokens=2_000,
                cost_usd=D("0.08"),
                duration_ms=20_000,
                ok=True,
            )
        )
        s.add(
            AiCall(
                feature="ask",
                provider="anthropic",
                model="new-model",
                requests=2,
                input_tokens=5,
                output_tokens=5,
                cost_usd=None,
                duration_ms=1_000,
                ok=False,
                error="busy",
            )
        )
        await s.commit()  # fmt: skip
    assert (await staff.get(f"{API}/settings/ai/usage")).status_code == 403
    u = (await admin.get(f"{API}/settings/ai/usage", params={"days": 30})).json()
    assert (u["calls"], u["failed"], D(u["cost_usd"]), u["unpriced_calls"]) == (2, 1, D("0.08"), 1)
    assert [f["feature"] for f in u["features"]] == ["company_brief", "ask"]
    assert u["last_error"] == "busy"
    by_version = {(r["prompt_version"], r["model"]): (r["up"], r["down"]) for r in u["ratings"]}
    assert by_version == {("2", "claude-opus-5-5"): (1, 0), (None, None): (1, 0)}
    [comment] = u["comments"]
    assert comment["comment"] == "Missed the big customer" and comment["rating"] == 1

    assert (
        await staff.delete(f"{API}/ai/feedback", params={"feature": "company_brief", "subject_id": subject})
    ).status_code == 204
    assert (
        await staff.get(f"{API}/ai/feedback/mine", params={"feature": "company_brief", "subject_ids": subject})
    ).json() == []


# ---- Ask the ERP --------------------------------------------------------------------------------------------------


class FakeAsk:
    """Looks up what the question names, then answers in labels."""

    def __init__(self) -> None:
        self.users: list[str] = []
        self.tools: list[list[str]] = []

    async def __call__(self, cfg: Any, *, user: str, tools: list, call: Any, **_: Any) -> ai_service.ToolRun:
        self.users.append(user)
        self.tools.append([t.name for t in tools])
        label = m.group(0) if (m := re.search(r"Person \d+", user)) else None
        money = await call("money_by_period", {"periods": 2})
        person = await call("employee", {"person": label}) if label else ""
        found = re.search(r"Person \d+", person)
        answer = (
            f"Income is in [Overview](/reports/overview). {found.group(0) if found else ''} is fine; Person 99 owns it."
        )
        assert "[MONEY]" in money
        return ai_service.ToolRun(answer, "claude-haiku-5-5", [{"tool": "money_by_period", "args": {}, "ok": True}])


@pytest.fixture
def fake_ask(monkeypatch: pytest.MonkeyPatch) -> FakeAsk:
    fake = FakeAsk()
    monkeypatch.setattr(ai_service, "run_tools", fake)
    monkeypatch.setattr(ai_api, "run_tools", fake)
    return fake


async def test_questions_are_answered_from_the_reports_without_names(
    admin: httpx.AsyncClient, client_as: ClientFactory, fake_ask: FakeAsk
) -> None:
    await employee("Employee B")
    question = {"question": "How is Employee B doing this month?"}
    assert (await admin.post(f"{API}/reports/ask", json=question)).status_code == 422  # no AI yet
    await use_ai(admin)

    res = await admin.post(f"{API}/reports/ask", json=question)
    assert res.status_code == 202, res.text
    q = (await admin.get(f"{API}/reports/ask/{res.json()['id']}")).json()
    assert q["status"] == "ready", q
    assert q["answer"] == "Income is in [Overview](/reports/overview). Employee B is fine; someone owns it."
    assert q["calls"] == [{"tool": "money_by_period", "label": "Money per month", "ok": True}]
    assert q["conversation_id"] == q["id"] and q["prompt_version"] == "3"
    [sent] = fake_ask.users
    assert "Employee B" not in sent and re.search(r"How is Person \d+ doing", sent)
    assert {"money_by_period", "watchlist", "projects", "bids", "team"} <= set(fake_ask.tools[0])

    follow = await admin.post(f"{API}/reports/ask", json={"question": "And last month?", "conversation_id": q["id"]})
    assert follow.json()["conversation_id"] == q["id"]
    assert fake_ask.users[1].startswith("Earlier in this conversation:") and "Employee B" not in fake_ask.users[1]
    assert [x["question"] for x in (await admin.get(f"{API}/reports/ask")).json()] == [
        "And last month?",
        question["question"],
    ]

    finance = await client_as("finance_manager")
    assert (await finance.get(f"{API}/reports/ask/{q['id']}")).status_code == 404  # only the asker sees it
    tools = {t["name"] for t in (await finance.get(f"{API}/reports/ask/setup")).json()["tools"]}
    assert "money_by_period" in tools and "team" not in tools  # finance doesn't review weekly reports

    staff = await client_as("employee")  # everyone's platform bids, and their own figures
    assert [t["name"] for t in (await staff.get(f"{API}/reports/ask/setup")).json()["tools"]] == [
        "bids",
        "my_performance",
        "my_money",
    ]
    nobody = await client_as(None)  # no lookups, but questions about using the ERP, or general ones, still work
    assert (await nobody.get(f"{API}/reports/ask/setup")).json()["tools"] == []
    assert (await nobody.post(f"{API}/reports/ask", json=question)).status_code == 202

    assert (await admin.delete(f"{API}/reports/ask/conversations/{q['id']}")).status_code == 204
    assert (await admin.get(f"{API}/reports/ask")).json() == []


class FakeLookups:
    """Calls the lookups it is told to and keeps what they returned."""

    def __init__(self, calls: list[tuple[str, dict[str, Any]]]) -> None:
        self.calls = calls
        self.tools: list[str] = []
        self.results: dict[str, str] = {}

    async def __call__(self, cfg: Any, *, user: str, tools: list, call: Any, **_: Any) -> ai_service.ToolRun:
        self.tools = [t.name for t in tools]
        self.user = user
        for name, args in self.calls:
            try:
                self.results[name] = await call(name, args)
            except ValueError as e:
                self.results[name] = f"Error: {e}"
        return ai_service.ToolRun("Done.", "claude-haiku-5-5", [])


async def test_employees_ask_about_their_own_figures(
    admin: httpx.AsyncClient, client_as: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    await use_ai(admin)
    me = await client_as("employee")
    b = await employee("Employee B", user_id=me.user_id)  # type: ignore[attr-defined]
    other = await employee("Colleague C")
    mine_co, theirs_co = await customer("Mine Co"), await customer("Theirs Co")
    mine = await project("Mine App", mine_co, [(b, D(100))])
    theirs = await project("Theirs App", theirs_co, [(other, D(100))])
    for party, proj, amount in ((mine_co, mine, "2000.00"), (theirs_co, theirs, "9000.00")):
        day = (TODAY - timedelta(days=10)).isoformat()
        await create_and_submit(
            admin, await receipt_body(party_id=party, project_id=proj, posting_date=day, amount=amount)
        )

    fake = FakeLookups([("my_performance", {}), ("my_money", {}), ("customers", {}), ("money_by_period", {})])
    monkeypatch.setattr(ai_service, "run_tools", fake)
    monkeypatch.setattr(ai_api, "run_tools", fake)
    setup = (await me.get(f"{API}/reports/ask/setup")).json()
    assert [t["name"] for t in setup["tools"]] == ["bids", "my_performance", "my_money"]
    res = await me.post(
        f"{API}/reports/ask",
        json={
            "question": "How am I doing?",
            "pages": [{"label": "My Performance", "href": "/reports/me", "group": "Performance"}],
            "page": {"label": "Employee B", "href": "/reports/me"},
        },
    )
    assert (await me.get(f"{API}/reports/ask/{res.json()['id']}")).json()["status"] == "ready"
    assert "- Performance › My Performance: /reports/me" in fake.user
    assert re.search(r'asking from the page "Person \d+" \(/reports/me\)', fake.user)  # names masked here too
    assert re.search(r"The person asking is Person \d+\.", fake.user) and "Employee B" not in fake.user
    bad = {"question": "Hi", "pages": [{"label": "Evil", "href": "https://evil.example"}]}
    assert (await me.post(f"{API}/reports/ask", json=bad)).status_code == 422  # only the ERP's own paths

    perf, money = fake.results["my_performance"], fake.results["my_money"]
    assert "Your own figures" in perf and "Mine App" in perf and "2,000.00" in perf
    assert "Mine Co: 2,000.00" in money
    for text in (perf, money):
        assert "Theirs" not in text and "9,000.00" not in text and "11,000.00" not in text
    assert fake.results["customers"] == "Error: There is no customers lookup"  # the company's figures aren't offered
    assert fake.results["money_by_period"] == "Error: There is no money_by_period lookup"

    # Finance sees the company's figures, not "my" ones.
    finance = await client_as("finance_manager")
    names = {t["name"] for t in (await finance.get(f"{API}/reports/ask/setup")).json()["tools"]}
    assert {"customers", "expenses_by_category"} <= names and not any(n.startswith("my_") for n in names)


async def test_a_project_manager_asks_about_their_own_projects(
    admin: httpx.AsyncClient, client_as: ClientFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    await use_ai(admin)
    pm = await client_as("project_manager")
    p = await employee("Manager P", user_id=pm.user_id)  # type: ignore[attr-defined]
    await project("Their Own", None, [(p, D(100))])
    await project("Someone Else's", None, [])

    fake = FakeLookups([("projects", {}), ("project", {"name": "Someone Else's"})])
    monkeypatch.setattr(ai_service, "run_tools", fake)
    monkeypatch.setattr(ai_api, "run_tools", fake)
    await pm.post(f"{API}/reports/ask", json={"question": "Which projects am I on?"})
    assert {"projects", "project", "my_performance", "my_money", "my_weekly_reports"} <= set(fake.tools)
    assert "1 project you are on" in fake.results["projects"] and "Their Own" in fake.results["projects"]
    assert "Someone Else" not in fake.results["projects"]
    assert fake.results["project"].startswith('No project called "Someone Else\'s" among the projects you are on')
