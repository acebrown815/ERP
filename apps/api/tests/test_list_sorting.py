"""Paginated lists sort on the server (`?sort=<column>&desc=true`): the whole list, not the page on screen."""

import uuid
from decimal import Decimal

from app.core.sorting import sort_items
from tests.factories import customer, employee, project, receipt_body

API = "/api/v1"
D = Decimal


def idem() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


async def _names(c, path: str, key: str, **params) -> list[str]:  # type: ignore[no-untyped-def]
    res = await c.get(f"{API}{path}", params=params)
    assert res.status_code == 200, res.text
    return [row[key] for row in res.json()["items"]]


async def test_payments_sort_by_amount_and_party_across_pages(admin) -> None:  # type: ignore[no-untyped-def]
    bravo, alpha, charlie = await customer("Bravo"), await customer("alpha"), await customer("Charlie")
    for party, amount in ((bravo, "500.00"), (alpha, "9000.00"), (charlie, "20.00")):
        created = (
            await admin.post(f"{API}/payment-entries", json=await receipt_body(party_id=party, amount=amount))
        ).json()
        assert (await admin.post(f"{API}/payment-entries/{created['id']}/submit", headers=idem())).status_code == 200

    # One row a page: each page is the next in the whole list's order.
    biggest = [
        (await _names(admin, "/payment-entries", "amount", sort="amount", desc="true", page=p, page_size=1))[0]
        for p in (1, 2, 3)
    ]
    assert [D(a) for a in biggest] == [D(9000), D(500), D(20)]
    assert await _names(admin, "/payment-entries", "party_name", sort="party") == ["alpha", "Bravo", "Charlie"]
    assert await _names(admin, "/payment-entries", "party_name", sort="party", desc="true") == [
        "Charlie",
        "Bravo",
        "alpha",
    ]


async def test_unknown_sort_is_refused(admin) -> None:  # type: ignore[no-untyped-def]
    res = await admin.get(f"{API}/payment-entries", params={"sort": "password_hash"})
    assert res.status_code == 422 and res.json()["errors"][0]["field"] == "sort"


async def test_projects_parties_and_employees_sort(admin) -> None:  # type: ignore[no-untyped-def]
    a = await employee("Zoe Manager")
    b = await employee("adam manager")
    acme = await customer("Acme")
    await project("Beta site", acme, [], manager_id=a)
    await project("alpha app", acme, [], manager_id=b)
    assert await _names(admin, "/projects", "name", sort="name") == ["alpha app", "Beta site"]
    assert await _names(admin, "/projects", "name", sort="manager", desc="true") == ["Beta site", "alpha app"]
    assert (await admin.get(f"{API}/projects", params={"sort": "status"})).status_code == 200

    await customer("zeta")
    names = await _names(admin, "/parties", "name", sort="name", desc="true", kind="customer")
    assert names == ["zeta", "Acme"]

    people = await _names(admin, "/employees", "full_name", sort="full_name", desc="true")
    assert people.index("Zoe Manager") < people.index("adam manager")
    assert (await admin.get(f"{API}/employees", params={"sort": "type"})).status_code == 200
    assert (await admin.get(f"{API}/employees", params={"sort": "dept"})).status_code == 200


async def test_journal_users_audit_and_bids_sort(admin) -> None:  # type: ignore[no-untyped-def]
    for path, key in (
        ("/journal-entries", "total"),
        ("/users", "full_name"),
        ("/users", "status"),
        ("/audit-logs", "actor_user_id"),
        ("/platform-bids", "amount"),
        ("/dev-search/tokens/everyone/page", "last_used_at"),
    ):
        res = await admin.get(f"{API}{path}", params={"sort": key, "desc": "true"})
        assert res.status_code == 200, (path, res.text)
    dev = await admin.get(f"{API}/dev-search/candidates", params={"sort": "location_desc"})
    assert dev.status_code == 200, dev.text


def test_sort_items_puts_empty_values_last_both_ways() -> None:
    rows = [{"v": 2}, {"v": None}, {"v": 10}, {"v": 1}]
    keys = {"v": lambda r: r["v"]}
    assert [r["v"] for r in sort_items(rows, "v", False, keys)] == [1, 2, 10, None]
    assert [r["v"] for r in sort_items(rows, "v", True, keys)] == [10, 2, 1, None]
    assert sort_items(rows, None, False, keys) is rows


async def test_a_hire_cant_sort_projects_by_the_value_they_never_see(admin, client_as) -> None:  # type: ignore[no-untyped-def]
    from tests.test_hired_managers_flow import _hire, _manager, _own_project

    manager = await _manager(client_as, "Avery Manager")
    hire = await _hire(admin, client_as)
    await _own_project(manager, hire=hire)
    assert (await hire.client.get(f"{API}/projects", params={"sort": "name"})).status_code == 200
    res = await hire.client.get(f"{API}/projects", params={"sort": "value"})
    assert res.status_code == 422 and res.json()["errors"][0]["field"] == "sort"
    assert (await manager.client.get(f"{API}/projects", params={"sort": "value"})).status_code == 200
