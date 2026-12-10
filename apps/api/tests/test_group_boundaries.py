"""A department manager sees their group and nothing outside it, on every page the API has.

Ana manages Engineering (with Backend under it, managed by Ben, member Cy). Dee, in Sales, works on "Outside App" for
"Outside Co", which pays 7,777, and spends 4,321 with "Outside Supplier"; nobody in either group touches any of it.
Every GET endpoint is called as each manager, plainly and with Dee's things passed as ids (in the query and in the
path), and nothing of Dee's, nor the company's totals, may come back. Endpoints are taken from the OpenAPI schema,
so a new one is checked the day it is added.
"""

import re

import httpx
import pytest

from tests.factories import customer, project, receipt_body
from tests.test_department_managers import finance, org, today  # noqa: F401  (fixtures)
from tests.test_employee_payments import expense_body
from tests.test_payments import create_and_submit

API = "/api/v1"

# What a manager may see of Dee on purpose, per endpoint, and why. Each is a decision, not a leak.
ALLOWED: dict[str, set[str]] = {
    # Everyone who records bids picks who placed one from all active staff: names only, no money.
    f"{API}/platform-bids/options": {"dee"},
}

# Dee's things by name and amount, and the company's totals: Customer ABC paid 29,000 in all (21,000 of it for
# Ana's group), and all income is 36,777.
WORDS = (
    "Outside Co",
    "Outside App",
    "Outside Supplier",
    "7,777",
    "7777.00",
    "4,321",
    "4321.00",
    "29,000",
    "29000.00",
    "36,777",
    "36777.00",
)


async def outside(books: httpx.AsyncClient, dee: str) -> dict[str, str]:
    """Dee's customer, project and payments: everything outside the groups."""
    co = await customer("Outside Co")
    supplier = await customer("Outside Supplier", kind="supplier")
    app = await project("Outside App", co, [(dee, None)])
    receipt = await create_and_submit(
        books,
        await receipt_body(
            party_id=co, project_id=app, amount="7777.00", allocations=[{"employee_id": dee, "percent": "100"}]
        ),
    )
    expense = await create_and_submit(books, await expense_body(party_id=supplier, employee_id=dee, amount="4321.00"))
    return {
        "co": co,
        "supplier": supplier,
        "app": app,
        "receipt": str(receipt["id"]),
        "expense": str(expense["id"]),
        "journal": str(receipt.get("journal_entry_id") or ""),
    }


def leaks(body: str, things: dict[str, str]) -> list[str]:
    """What of Dee's, or of the company's, is in a response: the words, and the ids by name."""
    return [w for w in WORDS if w in body] + [k for k, v in things.items() if v and v in body]


@pytest.mark.parametrize("manager", ["ana_client", "ben_client"])  # Engineering's, and Backend's inside it
async def test_a_department_manager_sees_nothing_outside_their_group(  # type: ignore[no-untyped-def]
    org,  # noqa: F811
    admin: httpx.AsyncClient,
    finance: httpx.AsyncClient,  # noqa: F811
    manager: str,
) -> None:
    me = org[manager]
    dee = org["dee"]
    things = await outside(finance, dee)
    ids = {"dee": dee, **things}
    # The probe finds Dee's things where they may be seen, and the group's own are there for the manager.
    assert leaks((await admin.get(f"{API}/payment-entries")).text, ids)
    assert "Customer ABC" in (await me.get(f"{API}/payment-entries")).text

    paths = (await admin.get("/api/openapi.json")).json()["paths"]
    query = {
        "employee_id": dee,
        "employee_ids": dee,
        "party_id": things["co"],
        "project_id": things["app"],
        "q": "Outside",
        "search": "Outside",
    }
    by_param = {
        "employee_id": dee,
        "party_id": things["co"],
        "project_id": things["app"],
        "pe_id": things["receipt"],
        "entry_id": things["journal"],
    }
    report: list[str] = []
    checked = 0
    for path, ops in sorted(paths.items()):
        if "get" not in ops or not path.startswith(API) or path.endswith(("/export", "/download")):
            continue
        params = re.findall(r"{(\w+)}", path)
        if params and not all(by_param.get(p) for p in params):
            continue
        url = path.removeprefix(API)
        for p in params:
            url = url.replace("{" + p + "}", by_param[p])
        for q in ({},) if params else ({}, query):
            res = await me.get(f"{API}{url}", params=q)
            checked += 1
            if res.status_code != 200:
                continue
            found = [x for x in leaks(res.text, ids) if x not in ALLOWED.get(path, set())]
            if found:
                report.append(f"{path}{' (with ids in the query)' if q else ''}: {found}")
    assert checked > 200  # every page, not a handful
    assert not report, "\n".join(report)
