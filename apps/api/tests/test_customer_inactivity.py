"""Customers with no payment, open project or edit for the company's set period become inactive (nightly)."""

import uuid
from collections.abc import Iterator
from datetime import date, datetime

import httpx
import pytest
from sqlalchemy import select, text

from app.core import clock
from app.core.db import SessionLocal
from app.modules.audit.models import AuditLog
from app.modules.parties import api as parties
from app.worker import nightly_customers_job
from tests.factories import customer, employee, project, receipt_body

PE = "/api/v1/payment-entries"
LONG_AGO = datetime(2026, 1, 5, 10, 0)


@pytest.fixture(autouse=True)
def today() -> Iterator[None]:
    clock.freeze(date(2026, 11, 20))
    yield
    clock.freeze(None)


async def backdate(*party_ids: str) -> None:
    """As if the records were added (and last edited) in January."""
    async with SessionLocal() as s:
        await s.execute(
            text("UPDATE parties SET created_at = :t, updated_at = :t WHERE id = ANY(:ids)"),
            {"t": LONG_AGO, "ids": [uuid.UUID(i) for i in party_ids]},
        )
        await s.commit()


async def active(party_id: str) -> bool:
    async with SessionLocal() as s:
        return (await parties.get(s, uuid.UUID(party_id))).is_active


async def set_policy(admin: httpx.AsyncClient, months: str) -> None:
    company = (await admin.get("/api/v1/settings/company")).json()
    res = await admin.patch(
        "/api/v1/settings/company",
        json={"version": company["version"], "policies": {"customer_inactive_after_months": months}},
    )
    assert res.status_code == 200, res.text


async def test_quiet_customers_become_inactive_after_six_months(admin: httpx.AsyncClient) -> None:
    quiet = await customer("Quiet Co")
    paying = await customer("Paying Co")
    with_project = await customer("Project Co")
    new = await customer("New Co")
    supplier = await customer("Old Supplier", kind="supplier")

    dev = await employee("Dana Dev")
    await project("Ongoing build", with_project, [(dev, None)])
    receipt = (await admin.post(PE, json=await receipt_body(party_id=paying))).json()
    res = await admin.post(f"{PE}/{receipt['id']}/submit", headers={"Idempotency-Key": uuid.uuid4().hex})
    assert res.status_code == 200, res.text
    await backdate(quiet, paying, with_project, supplier)

    assert await nightly_customers_job() == 1
    assert not await active(quiet)
    assert await active(paying)  # paid on 10 November
    assert await active(with_project)  # an open project
    assert await active(new)  # added today
    assert await active(supplier)  # only customers

    async with SessionLocal() as s:
        row = (await s.execute(select(AuditLog).where(AuditLog.action == "party.auto_deactivated"))).scalar_one()
    assert row.entity_id == quiet and row.actor_user_id is None
    assert "2026-01-05" in row.after["reason"]

    # Switched back on by hand: a fresh six months, so tonight's run leaves it alone.
    p = (await admin.get(f"/api/v1/parties/{quiet}")).json()
    res = await admin.patch(f"/api/v1/parties/{quiet}", json={"version": p["version"], "is_active": True})
    assert res.status_code == 200, res.text
    assert await nightly_customers_job() == 0
    assert await active(quiet)


async def test_the_period_follows_the_company_setting(admin: httpx.AsyncClient) -> None:
    quiet = await customer("Quiet Co")
    await backdate(quiet)  # 10 months ago

    await set_policy(admin, "12")
    assert await nightly_customers_job() == 0
    await set_policy(admin, "off")
    assert await nightly_customers_job() == 0
    assert await active(quiet)

    await set_policy(admin, "6")
    assert await nightly_customers_job() == 1
    assert not await active(quiet)


async def test_only_known_periods_are_accepted(admin: httpx.AsyncClient) -> None:
    company = (await admin.get("/api/v1/settings/company")).json()
    res = await admin.patch(
        "/api/v1/settings/company",
        json={"version": company["version"], "policies": {"customer_inactive_after_months": "3"}},
    )
    assert res.status_code == 422


async def test_imported_customers_count_from_their_last_payment(admin: httpx.AsyncClient) -> None:
    """Added to the system today, but last paid in March: the import date is not a sign of life."""
    imported = await customer("Imported Co")
    edited = await customer("Edited Co")
    for party in (imported, edited):
        body = await receipt_body(party_id=party, posting_date="2026-03-02")
        receipt = (await admin.post(PE, json=body)).json()
        res = await admin.post(f"{PE}/{receipt['id']}/submit", headers={"Idempotency-Key": uuid.uuid4().hex})
        assert res.status_code == 200, res.text
    # Someone fixed this one's email after adding it: that counts as recent activity.
    p = (await admin.get(f"/api/v1/parties/{edited}")).json()
    res = await admin.patch(f"/api/v1/parties/{edited}", json={"version": p["version"], "email": "ap@edited.example"})
    assert res.status_code == 200, res.text

    assert await nightly_customers_job() == 1
    assert not await active(imported)
    assert await active(edited)
