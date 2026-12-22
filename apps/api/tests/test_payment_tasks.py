"""A payment's task (optional): one of its project's tasks, shown on the payment, the task, the project's financials
and history, and the payment list."""

import uuid
from decimal import Decimal

import pytest

from tests.factories import customer, employee, project, receipt_body

API = "/api/v1"
PE = f"{API}/payment-entries"
D = Decimal


def idem() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


@pytest.fixture
async def setup(admin) -> dict[str, str]:  # type: ignore[no-untyped-def]
    abc = await customer("Customer ABC")
    a = await employee("Employee A")
    p = await project("ABC Web Platform", abc, [(a, D(100))])
    other = await project("Other Project", abc, [(a, D(100))])
    design = (await admin.post(f"{API}/tasks", json={"project_id": p, "title": "Design"})).json()
    build = (await admin.post(f"{API}/tasks", json={"project_id": p, "title": "Build"})).json()
    elsewhere = (await admin.post(f"{API}/tasks", json={"project_id": other, "title": "Elsewhere"})).json()
    return {
        "customer": abc,
        "project": p,
        "other": other,
        "design": design["id"],
        "design_number": design["number"],
        "build": build["id"],
        "elsewhere": elsewhere["id"],
    }


async def _submit(c, body: dict) -> dict:  # type: ignore[no-untyped-def]
    created = await c.post(PE, json=body)
    assert created.status_code == 201, created.text
    done = await c.post(f"{PE}/{created.json()['id']}/submit", headers=idem())
    assert done.status_code == 200, done.text
    return done.json()


async def test_task_choices_and_a_receipt_for_a_task(admin, setup) -> None:  # type: ignore[no-untyped-def]
    choices = (await admin.get(f"{PE}/task-choices", params={"project_id": setup["project"]})).json()
    assert {c["title"] for c in choices} == {"Design", "Build"}

    body = await receipt_body(party_id=setup["customer"], project_id=setup["project"], task_id=setup["design"])
    done = await _submit(admin, body)
    assert done["task_id"] == setup["design"]
    assert done["task_number"] == setup["design_number"] and done["task_title"] == "Design"

    listed = (await admin.get(PE, params={"task_id": setup["design"]})).json()
    assert [e["id"] for e in listed["items"]] == [done["id"]] and listed["items"][0]["task_title"] == "Design"
    assert (await admin.get(PE, params={"task_id": setup["build"]})).json()["total"] == 0
    totals = (await admin.get(f"{PE}/totals", params={"task_id": setup["design"]})).json()
    assert D(totals["received"]) == D(done["base_amount"]) and totals["count"] == 1

    csv = (await admin.get(PE, params={"format": "csv", "task_id": setup["design"]})).text
    assert f"{setup['design_number']} Design" in csv


async def test_task_must_be_on_the_payment_project(admin, setup) -> None:  # type: ignore[no-untyped-def]
    wrong = await receipt_body(party_id=setup["customer"], project_id=setup["project"], task_id=setup["elsewhere"])
    res = await admin.post(PE, json=wrong)
    assert res.status_code == 422 and any(e["field"] == "task_id" for e in res.json()["errors"])
    no_project = await receipt_body(party_id=setup["customer"], task_id=setup["design"])
    assert (await admin.post(PE, json=no_project)).status_code == 422

    # Moving a draft to another project leaves the old task off, rather than failing.
    draft = (
        await admin.post(
            PE, json=await receipt_body(party_id=setup["customer"], project_id=setup["project"], task_id=setup["build"])
        )
    ).json()
    moved = await admin.patch(f"{PE}/{draft['id']}", json={"version": draft["version"], "project_id": setup["other"]})
    assert moved.status_code == 200, moved.text
    assert moved.json()["task_id"] is None


async def test_financials_by_task_and_history(admin, setup) -> None:  # type: ignore[no-untyped-def]
    p = setup["project"]
    # No payment names a task yet: no breakdown.
    await _submit(admin, await receipt_body(party_id=setup["customer"], project_id=p, amount="1000.00"))
    assert (await admin.get(f"{API}/projects/{p}/financials/tasks")).json() == []

    await _submit(
        admin, await receipt_body(party_id=setup["customer"], project_id=p, task_id=setup["design"], amount="3000.00")
    )
    await _submit(
        admin, await receipt_body(party_id=setup["customer"], project_id=p, task_id=setup["build"], amount="500.00")
    )
    rows = (await admin.get(f"{API}/projects/{p}/financials/tasks")).json()
    assert [(r["title"], D(r["received"]), r["payments"]) for r in rows] == [
        ("Design", D(3000), 1),
        ("Build", D(500), 1),
        (None, D(1000), 1),  # the payments with no task
    ]

    history = (await admin.get(f"{API}/projects/{p}/history")).json()
    details = [e["detail"] for e in history["events"] if e["kind"] == "payment"]
    assert any(f"for {setup['design_number']} Design" in (d or "") for d in details)


async def test_deleting_the_task_clears_it_from_the_payment(admin, setup) -> None:  # type: ignore[no-untyped-def]
    done = await _submit(
        admin, await receipt_body(party_id=setup["customer"], project_id=setup["project"], task_id=setup["build"])
    )
    assert (await admin.delete(f"{API}/tasks/{setup['build']}")).status_code == 204
    again = (await admin.get(f"{PE}/{done['id']}")).json()
    assert again["task_id"] is None and again["status"] == "submitted"


async def test_the_tasks_list_shows_what_each_task_was_paid(admin, client_as, setup) -> None:  # type: ignore[no-untyped-def]
    p = setup["project"]
    for task, amount in ((setup["design"], "3000.00"), (setup["design"], "250.00"), (setup["build"], "500.00")):
        await _submit(admin, await receipt_body(party_id=setup["customer"], project_id=p, task_id=task, amount=amount))
    await _submit(admin, await receipt_body(party_id=setup["customer"], project_id=p, amount="1000.00"))  # no task
    draft = await receipt_body(party_id=setup["customer"], project_id=p, task_id=setup["build"], amount="999.00")
    assert (await admin.post(PE, json=draft)).status_code == 201  # a draft isn't counted

    got = (await admin.get(f"{API}/reports/task-revenue")).json()
    assert got["base_currency"]
    assert {r["task_id"]: D(r["received"]) for r in got["items"]} == {setup["design"]: D(3250), setup["build"]: D(500)}

    # Money is for whoever sees projects' financials: not for an employee.
    employee_client = await client_as("employee")
    assert (await employee_client.get(f"{API}/reports/task-revenue")).status_code == 403
