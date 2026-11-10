"""Customers introduced by another customer (a broker), at any depth, never in a loop."""

import httpx

from tests.conftest import ClientFactory

P = "/api/v1/parties"


async def new(c: httpx.AsyncClient, name: str, kind: str = "customer", **extra: object) -> dict:  # type: ignore[type-arg]
    res = await c.post(P, json={"kind": kind, "name": name, **extra})
    assert res.status_code == 201, res.text
    return res.json()  # type: ignore[no-any-return]


async def introduce(c: httpx.AsyncClient, party: dict, by: dict | None) -> httpx.Response:  # type: ignore[type-arg]
    current = (await c.get(f"{P}/{party['id']}")).json()
    return await c.patch(
        f"{P}/{party['id']}", json={"version": current["version"], "introduced_by_party_id": by["id"] if by else None}
    )


async def test_a_broker_introduces_customers_at_any_depth(client_as: ClientFactory) -> None:
    c = await client_as("finance_manager")
    anastas = await new(c, "Anastas")
    mich = await new(c, "Mich", introduced_by_party_id=anastas["id"])
    assert mich["introduced_by_party_id"] == anastas["id"]
    friend = await new(c, "Mich's Friend")
    assert (await introduce(c, friend, mich)).status_code == 200

    introduced = (await c.get(P, params={"introduced_by": anastas["id"]})).json()["items"]
    assert [p["name"] for p in introduced] == ["Mich"]
    assert [p["name"] for p in (await c.get(P, params={"introduced_by": mich["id"]})).json()["items"]] == [
        "Mich's Friend"
    ]

    # Changes are in the audit log.
    logs = (await c.get("/api/v1/audit-logs", params={"entity_id": friend["id"]})).json()["items"]
    assert any(e["action"] == "party.updated" for e in logs)

    # And can be undone.
    assert (await introduce(c, friend, None)).json()["introduced_by_party_id"] is None


async def test_no_one_introduces_themselves_or_their_own_introducer(client_as: ClientFactory) -> None:
    c = await client_as("finance_manager")
    anastas = await new(c, "Anastas")
    mich = await new(c, "Mich", introduced_by_party_id=anastas["id"])
    friend = await new(c, "Friend", introduced_by_party_id=mich["id"])

    for party, by in ((anastas, anastas), (anastas, mich), (anastas, friend)):
        res = await introduce(c, party, by)
        assert res.status_code == 422, res.text
        assert res.json()["errors"][0]["field"] == "introduced_by_party_id"


async def test_the_introducer_is_a_customer_or_other_party(client_as: ClientFactory) -> None:
    c = await client_as("finance_manager")
    supplier = await new(c, "Hosting Inc", kind="supplier")
    agent = await new(c, "Independent Agent", kind="other")
    res = await c.post(P, json={"kind": "customer", "name": "Via supplier", "introduced_by_party_id": supplier["id"]})
    assert res.status_code == 422
    assert (await new(c, "Via agent", introduced_by_party_id=agent["id"]))["introduced_by_party_id"] == agent["id"]
