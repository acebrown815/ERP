"""ContactOut: an administrator sets the company key; anyone with GitHub access counts (free), searches (profiles
without contact details) and reveals the emails of the ones they choose, saved to the shared developer list."""

import json
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from app.modules.dev_search import contactout
from tests.conftest import ClientFactory

DS = "/api/v1/dev-search"
CO = f"{DS}/contactout"
KEY = "co-key-1234567890"


def li(name: str) -> str:
    return f"https://www.linkedin.com/in/{name}"


class FakeContactOut:
    """Answers like ContactOut: three people match; ann and bob have emails, cid has none."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.answer_with: int | None = None  # an HTTP status for every call
        self.emails = {li("ann"): ["ann@example.com"], li("bob"): ["bob@example.com"], li("cid"): []}

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["token"] == KEY or request.url.path == "/v1/stats"
        body = json.loads(request.content) if request.content else {}
        self.calls.append((request.url.path, body))
        if request.headers["token"] != KEY:
            return httpx.Response(401, json={"message": "Bad credentials"})
        if self.answer_with == 403:
            return httpx.Response(403, json={"message": "You're out of credits, please email your sales manager"})
        if self.answer_with == 429:
            return httpx.Response(429, headers={"retry-after": "30"}, json={"message": "Rate limit reached"})
        path = request.url.path
        if path == "/v1/stats":
            return httpx.Response(
                200,
                json={
                    "usage": {"count": 5, "quota": 95, "remaining": 90, "phone_remaining": 10, "search_remaining": 480}
                },
            )
        if path == "/v1/people/count":
            return httpx.Response(
                200,
                json={
                    "status_code": 200,
                    "total_results": 3,
                    "estimated_personal_emails": 1,
                    "estimated_work_emails": 2,
                    "estimated_phones": 0,
                },
            )
        if path == "/v1/people/search":
            profiles = {
                li(n): {
                    "full_name": n.title() + " Lee",
                    "title": "Senior Python Developer",
                    "headline": f"{n} builds APIs",
                    "company": {"name": "Acme"},
                    "location": "Austin, Texas",
                    "skills": ["python", "django"],
                    "seniority": "senior",
                    "contact_availability": {"personal_email": n != "cid", "work_email": False, "phone": False},
                    "contact_info": {"emails": [], "phones": []},
                }
                for n in ("ann", "bob", "cid")
            }
            return httpx.Response(
                200,
                json={
                    "status_code": 200,
                    "metadata": {"page": 1, "page_size": 25, "total_results": 3},
                    "profiles": profiles,
                },
            )
        if path == "/v1/people/linkedin/batch":
            return httpx.Response(
                200, json={"status_code": 200, "profiles": {u: self.emails.get(u, []) for u in body["profiles"]}}
            )
        return httpx.Response(404, json={"status_code": 404, "message": "Not Found"})


@pytest.fixture
def co() -> Iterator[FakeContactOut]:
    fake = FakeContactOut()
    contactout.transport = httpx.MockTransport(fake.handler)
    yield fake
    contactout.transport = None


FILTERS = {"job_title": ["Python Developer"], "location": ["Texas"], "seniority": ["senior"]}


def chosen(person: dict[str, Any]) -> dict[str, Any]:
    keep = ("linkedin_url", "name", "title", "headline", "company", "location")
    return {**{k: person[k] for k in keep}, "found_keyword": "Python Developer", "found_location": "Texas"}


async def test_the_key_is_set_by_an_administrator_checked_and_never_shown(
    admin: httpx.AsyncClient, client_as: ClientFactory, co: FakeContactOut
) -> None:
    employee = await client_as("employee")
    state = (await employee.get(CO)).json()
    assert state["configured"] is False and state["can_manage"] is False
    refused = await employee.post(f"{CO}/count", json=FILTERS)
    assert refused.status_code == 409 and refused.json()["type"] == "contactout_no_key"
    assert (await employee.put(f"{CO}/key", json={"key": KEY})).status_code == 403

    wrong = await admin.put(f"{CO}/key", json={"key": "not-the-right-key"})
    assert wrong.status_code == 422 and "refused" in wrong.text
    saved = await admin.put(f"{CO}/key", json={"key": KEY})
    assert saved.status_code == 200, saved.text
    state = saved.json()
    assert (state["configured"], state["hint"], state["can_manage"]) == (True, KEY[-4:], True)
    assert state["credits"] == {"email": 90, "phone": 10, "search": 480, "error": None}
    assert KEY not in saved.text and KEY not in (await employee.get(CO)).text

    assert (await admin.delete(f"{CO}/key")).status_code == 204
    assert (await employee.get(CO)).json()["configured"] is False


async def test_count_search_then_reveal_only_the_ones_chosen(
    admin: httpx.AsyncClient, client_as: ClientFactory, co: FakeContactOut
) -> None:
    await admin.put(f"{CO}/key", json={"key": KEY})
    me = await client_as("employee")

    # Free: how many, before spending anything.
    assert (await me.post(f"{CO}/count", json=FILTERS)).json() == {"total": 3, "with_email": 2, "with_phone": 0}
    assert (await me.post(f"{CO}/count", json={})).status_code == 422  # some filter is needed

    # A page of people: no emails asked for, each says whether one exists.
    page = (await me.post(f"{CO}/search", json={**FILTERS, "page": 1})).json()
    sent = next(b for p, b in co.calls if p == "/v1/people/search")
    assert sent["reveal_info"] is False and sent["page_size"] == 25 and sent["job_title"] == ["Python Developer"]
    assert page["total"] == 3 and [p["name"] for p in page["people"]] == ["Ann Lee", "Bob Lee", "Cid Lee"]
    assert [p["has_email"] for p in page["people"]] == [True, True, False]
    assert all(p["candidate_id"] is None for p in page["people"]) and "@" not in json.dumps(page)
    assert "company_filter" not in sent  # only sent with companies

    # Companies match current or past employers unless narrowed.
    await me.post(f"{CO}/count", json={"company": ["Acme"]})
    await me.post(f"{CO}/count", json={"company": ["Acme"], "company_filter": "past"})
    assert [b["company_filter"] for p, b in co.calls if p == "/v1/people/count" and "company" in b] == ["both", "past"]
    assert (await me.post(f"{CO}/count", json={"company": ["Acme"], "company_filter": "later"})).status_code == 422

    # Reveal ann and cid: ann is saved with her email; cid has none.
    ann, bob, cid = page["people"]
    r = (await me.post(f"{CO}/reveal", json={"profiles": [chosen(ann), chosen(cid)]})).json()
    assert r == {"saved": 1, "saved_urls": [li("ann")], "no_email": 1, "already": 0, "same_email": 0}
    devs = (await me.get(f"{DS}/candidates", params={"email_source": "contactout"})).json()["items"]
    assert [(d["name"], d["email"], d["source"], d["email_source"], d["title"], d["login"]) for d in devs] == [
        ("Ann Lee", "ann@example.com", "contactout", "contactout", "Senior Python Developer", None)
    ]
    assert devs[0]["linkedin_url"] == li("ann") and devs[0]["found_keyword"] == "Python Developer"
    sources = (await me.get(f"{DS}/candidates/email-sources")).json()
    assert sources == {"profile": 0, "commit": 0, "contactout": 1, "csv": 0}

    # Searched again: ann shows as already saved; revealing her again asks ContactOut for nothing.
    again = (await me.post(f"{CO}/search", json={**FILTERS, "page": 1})).json()
    assert again["people"][0]["candidate_id"] == devs[0]["id"]
    batches = [b for p, b in co.calls if p == "/v1/people/linkedin/batch"]
    r = (await me.post(f"{CO}/reveal", json={"profiles": [chosen(ann), chosen(bob)]})).json()
    assert r == {"saved": 1, "saved_urls": [li("bob")], "no_email": 0, "already": 1, "same_email": 0}
    assert [b["profiles"] for b in [b for p, b in co.calls if p == "/v1/people/linkedin/batch"][len(batches) :]] == [
        [li("bob")]
    ]

    # In the audit log: each search (how many profiles) and each reveal, with who did it.
    logs = (await admin.get("/api/v1/audit-logs", params={"action": "github.contactout.", "page_size": 20})).json()
    actions = [(e["action"], e["actor_user_id"]) for e in reversed(logs["items"])]
    assert [a for a, _ in actions] == [
        "github.contactout.search",
        "github.contactout.reveal",
        "github.contactout.search",
        "github.contactout.reveal",
    ]
    assert {u for _, u in actions} == {me.user_id}  # type: ignore[attr-defined]
    assert logs["items"][-1]["after"]["profiles"] == 3

    # The CSV says where they came from.
    csv = (await me.get(f"{DS}/candidates/export")).text.splitlines()
    header = csv[0].split(",")
    assert header[header.index("email_commit_url") + 1 : header.index("email_commit_url") + 4] == [
        "source",
        "linkedin_url",
        "title",
    ]
    assert any(",contactout,https://www.linkedin.com/in/ann,Senior Python Developer," in line for line in csv)


async def test_an_email_already_in_the_list_is_not_saved_twice(admin: httpx.AsyncClient, co: FakeContactOut) -> None:
    await admin.put(f"{CO}/key", json={"key": KEY})
    co.emails[li("bob")] = ["ann@example.com"]  # the same person, two LinkedIn profiles
    page = (await admin.post(f"{CO}/search", json=FILTERS)).json()
    ann, bob, _ = page["people"]
    r = (await admin.post(f"{CO}/reveal", json={"profiles": [chosen(ann), chosen(bob)]})).json()
    assert r == {"saved": 1, "saved_urls": [li("ann")], "no_email": 0, "already": 0, "same_email": 1}


async def test_out_of_credits_and_the_rate_limit_are_said_plainly(admin: httpx.AsyncClient, co: FakeContactOut) -> None:
    await admin.put(f"{CO}/key", json={"key": KEY})
    co.answer_with = 403
    out = await admin.post(f"{CO}/search", json=FILTERS)
    assert out.status_code == 409 and out.json()["type"] == "contactout_out_of_credits"
    assert (await admin.get(CO)).json()["credits"]["error"]  # the state still loads, saying why
    co.answer_with = 429
    limited = await admin.post(f"{CO}/count", json=FILTERS)
    assert limited.status_code == 429 and "30 seconds" in limited.text


# ---- developers uploaded from a CSV file (a ContactOut export, or any list) ----------------------------------------

EXPORT = "\ufeff"  # the byte-order mark Excel puts first
EXPORT += """First Name,Last Name,Job Title,Company,City,Country,LinkedIn URL,Personal Email,Work Email,Email Status
Ann,Lee,Senior Python Developer,Acme,Austin,United States,https://www.linkedin.com/in/ann/?trk=x,,ann@acme.com,valid
Bob,Kim,Backend Engineer,Beta,Berlin,Germany,linkedin.com/in/bob,bob.kim@gmail.com,bob@beta.io,valid
Cid,Roe,Go Developer,Gamma,,,https://www.linkedin.com/in/cid,,,
Ann,Lee,Senior Python Developer,Acme,Austin,United States,https://www.linkedin.com/in/ann,,ann@acme.com,valid
"""


async def test_a_csv_file_is_previewed_then_added_for_everyone_without_duplicates(
    admin: httpx.AsyncClient, client_as: ClientFactory, co: FakeContactOut
) -> None:
    me = await client_as("employee")
    body = {"csv": EXPORT, "source": "contactout", "label": "Python devs", "location": "US & Germany"}

    preview = (await me.post(f"{DS}/candidates/import", json=body)).json()
    assert (preview["rows"], preview["new"], preview["already"], preview["duplicates"]) == (4, 2, 0, 1)
    assert preview["errors"] == [{"line": 4, "message": "No email"}] and preview["committed"] is False
    assert preview["columns"]["email"] == "Personal Email, Work Email"  # personal first; not "Email Status"
    assert [(p["name"], p["email"], p["location"], p["linkedin_url"]) for p in preview["preview"]] == [
        ("Ann Lee", "ann@acme.com", "Austin, United States", li("ann")),
        ("Bob Kim", "bob.kim@gmail.com", "Berlin, Germany", li("bob")),
    ]
    assert (await me.get(f"{DS}/candidates")).json()["total"] == 0  # nothing saved by a preview

    done = (await me.post(f"{DS}/candidates/import", json={**body, "commit": True})).json()
    assert (done["new"], done["committed"]) == (2, True)
    devs = (await admin.get(f"{DS}/candidates", params={"email_source": "contactout", "sort": "name"})).json()["items"]
    assert [
        (d["name"], d["title"], d["company"], d["source"], d["found_keyword"], d["found_location"]) for d in devs
    ] == [
        ("Ann Lee", "Senior Python Developer", "Acme", "contactout", "Python devs", "US & Germany"),
        ("Bob Kim", "Backend Engineer", "Beta", "contactout", "Python devs", "US & Germany"),
    ]
    assert devs[0]["profile_url"] == li("ann") and devs[0]["found_by"] == str(me.user_id)  # type: ignore[attr-defined]

    # The same file again adds nothing; ContactOut search shows them as already saved, so they're never revealed.
    again = (await me.post(f"{DS}/candidates/import", json={**body, "commit": True})).json()
    assert (again["new"], again["already"]) == (0, 2)
    await admin.put(f"{CO}/key", json={"key": KEY})
    page = (await me.post(f"{CO}/search", json={**FILTERS, "page": 1})).json()
    assert page["people"][0]["candidate_id"] == devs[0]["id"]

    logs = (await admin.get("/api/v1/audit-logs", params={"action": "github.developers.import"})).json()
    assert [e["after"]["added"] for e in logs["items"]] == [0, 2]


async def test_any_list_with_an_email_column_can_be_uploaded_as_its_own_source(admin: httpx.AsyncClient) -> None:
    text = "Name;E-mail;Location;Website\nDee Fox;dee@fox.dev;Lagos;https://www.linkedin.com/in/dee\nEve;nope;;\n"
    r = (await admin.post(f"{DS}/candidates/import", json={"csv": text, "source": "csv", "commit": True})).json()
    assert (r["new"], r["errors"]) == (1, [{"line": 3, "message": "No email"}])
    dev = (await admin.get(f"{DS}/candidates", params={"email_source": "csv"})).json()["items"][0]
    assert (dev["name"], dev["email"], dev["email_source"], dev["linkedin_url"], dev["found_keyword"]) == (
        "Dee Fox",
        "dee@fox.dev",
        "csv",
        li("dee"),
        "CSV import",
    )
    sources = (await admin.get(f"{DS}/candidates/email-sources")).json()
    assert sources == {"profile": 0, "commit": 0, "contactout": 0, "csv": 1}

    bad = await admin.post(f"{DS}/candidates/import", json={"csv": "Name,Phone\nAnn,123\n"})
    assert bad.status_code == 422 and "No email column" in bad.text
