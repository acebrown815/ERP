import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import SessionLocal
from tests.conftest import ClientFactory


async def test_actions_are_audited_and_chain_verifies(admin, client_as: ClientFactory) -> None:  # type: ignore[no-untyped-def]
    await admin.post("/api/v1/categories", json={"group_key": "payment_method", "name": "Wise"})
    logs = (await admin.get("/api/v1/audit-logs", params={"action": "category."})).json()
    assert logs["total"] == 1
    entry = logs["items"][0]
    assert entry["action"] == "category.created"
    assert entry["actor_user_id"] == admin.user_id
    assert entry["after"]["name"] == "Wise"
    assert entry["request_id"]

    status = (await admin.get("/api/v1/audit-logs/verify")).json()
    assert status["ok"] is True and status["rows_checked"] >= 2  # login + create


async def test_audit_log_rows_cannot_be_changed_or_deleted(admin) -> None:  # type: ignore[no-untyped-def]
    async with SessionLocal() as s:
        with pytest.raises(DBAPIError, match="append-only"):
            await s.execute(text("UPDATE audit_log SET action = 'x'"))
        await s.rollback()
        with pytest.raises(DBAPIError, match="append-only"):
            await s.execute(text("DELETE FROM audit_log"))


async def test_tampering_is_detected(admin) -> None:  # type: ignore[no-untyped-def]
    await admin.post("/api/v1/categories", json={"group_key": "payment_method", "name": "Wise"})
    async with SessionLocal() as s:
        # Simulate someone with owner rights bypassing the trigger.
        await s.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_append_only"))
        await s.execute(text("UPDATE audit_log SET after = '{\"name\": \"Evil\"}' WHERE action = 'category.created'"))
        await s.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_append_only"))
        await s.commit()
    status = (await admin.get("/api/v1/audit-logs/verify")).json()
    assert status["ok"] is False and status["first_broken_id"] is not None


async def test_an_employee_reads_their_own_log_and_their_hired_managers(client_as: ClientFactory, admin) -> None:  # type: ignore[no-untyped-def]
    """Avery and Blake share a hired manager, who adds a task to each one's project. Avery sees what they did,
    and what the hire did on Avery's project (and the hire's sign-ins), but not Blake's project or anything else."""
    from tests.test_hired_managers_flow import _hire, _manager, _own_project

    avery, blake = await _manager(client_as, "Avery"), await _manager(client_as, "Blake")
    hire = await _hire(admin, client_as)
    website = await _own_project(avery, "Website", hire=hire)
    shop = await _own_project(blake, "Shop", hire=hire)
    for project, title in ((website, "Website task"), (shop, "Shop task")):
        res = await hire.client.post("/api/v1/tasks", json={"project_id": project["id"], "title": title})
        assert res.status_code == 201, res.text
    await admin.post("/api/v1/categories", json={"group": "expense_category", "name": "Travel"})

    res = await avery.client.get("/api/v1/audit-logs", params={"page_size": 100})
    assert res.status_code == 200, res.text
    rows = res.json()["items"]
    seen = {(r["action"], (r["after"] or {}).get("title") or (r["after"] or {}).get("name")) for r in rows}
    assert ("project.created", "Website") in seen
    assert ("task.created", "Website task") in seen
    assert ("task.created", "Shop task") not in seen  # the hire's work for Blake
    assert ("project.created", "Shop") not in seen
    assert not any(r["action"].startswith("category.") for r in rows)
    hire_user = hire.client.user_id  # type: ignore[attr-defined]
    assert any(r["action"] == "auth.login" and r["actor_user_id"] == hire_user for r in rows)
    mine = {("user", avery.client.user_id), ("employee", avery.id)}  # type: ignore[attr-defined]
    for r in rows:  # their own actions, changes to their own records, or their hire's
        assert r["actor_user_id"] in (avery.client.user_id, hire_user) or (r["entity_type"], r["entity_id"]) in mine, r  # type: ignore[attr-defined]
    # The chain check is for administrators.
    assert (await avery.client.get("/api/v1/audit-logs/verify")).status_code == 403

    # Without an employee record: what they did, and changes to their own sign-in.
    loner = await client_as("project_owner")
    me = loner.user_id  # type: ignore[attr-defined]
    rows = (await loner.get("/api/v1/audit-logs")).json()["items"]
    assert rows and all(r["actor_user_id"] == me or (r["entity_type"], r["entity_id"]) == ("user", me) for r in rows)
