"""Exporting developers to Google Sheets: each person's webhooks (an Apps Script web app), exports sent by the
background worker in batches, and which developers went where. The script is faked with an httpx.MockTransport that
answers like Apps Script: a 302 to script.googleusercontent.com, whose GET carries the JSON reply."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from app.core.db import SessionLocal
from app.modules.dev_search import sheets
from app.modules.dev_search.models import DevCandidate
from tests.conftest import ClientFactory, new_client

DS = "/api/v1/dev-search"
URL = "https://script.google.com/macros/s/AKfycbx" + "a" * 40 + "/exec"
OTHER_URL = "https://script.google.com/macros/s/AKfycby" + "b" * 40 + "/exec"


class FakeSheet:
    """Keeps the rows it got (by email, like the script) and answers {ok, target, added, skipped}."""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.bodies: list[dict[str, Any]] = []
        self.secret: str | None = None
        self.old_script = False  # an older doPost: no "target" in its answer
        self.fail_times = 0  # answer with an HTML error page this many times
        self.sign_in = False  # deployed for "Only myself" / "Anyone with a Google account": Google's login page
        self._pending: dict[str, Any] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.host == "script.google.com":
            assert request.method == "POST"
            if self.sign_in:
                return httpx.Response(401, html="<!DOCTYPE html><html>Sign in - Google Accounts</html>")
            body = json.loads(request.content)
            self.bodies.append(body)
            if self.fail_times:
                self.fail_times -= 1
                return httpx.Response(200, html="<html>Sorry, unable to open the file at this time.</html>")
            reply: dict[str, Any]
            if self.secret and body.get("secret") != self.secret:
                reply = {"ok": False, "error": "unauthorized"}
            else:
                added = skipped = 0
                for u in body["users"]:
                    if u["email"] in self.rows:
                        skipped += 1
                    else:
                        self.rows[u["email"]] = u
                        added += 1
                reply = {"ok": True, "added": added, "skipped": skipped}
                if not self.old_script:
                    reply["target"] = body.get("target")
            key = str(len(self.bodies))
            self._pending[key] = reply
            return httpx.Response(302, headers={"location": f"https://script.googleusercontent.com/echo?k={key}"})
        assert request.method == "GET"  # the redirect is followed as a GET, like a browser
        return httpx.Response(200, json=self._pending.pop(request.url.params["k"]))


@pytest.fixture
def sheet(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSheet]:
    fake = FakeSheet()
    monkeypatch.setattr(sheets, "transport", httpx.MockTransport(fake.handler))
    monkeypatch.setattr(sheets, "BATCH", 2)
    yield fake


async def developers(*logins: str, commit: tuple[str, ...] = ()) -> dict[str, str]:
    async with SessionLocal() as s:
        rows = [
            DevCandidate(
                login=login,
                name="=HYPERLINK(evil)" if login == "eve" else login.title(),
                email=f"{login}@example.com",
                email_commit_url=f"https://github.com/{login}/p/commit/{'a' * 40}" if login in commit else None,
                profile_url=f"https://github.com/{login}",
                found_location="Texas",
                found_keyword="python",
            )
            for login in logins
        ]
        s.add_all(rows)
        await s.commit()
        return {r.login: str(r.id) for r in rows}


async def drain(n: int = 20, now: datetime | None = None) -> None:
    for _ in range(n):
        if not await sheets.export_once(SessionLocal, now):
            return


async def test_webhooks_are_private_checked_and_their_secret_never_returned(
    admin: httpx.AsyncClient, client_as: ClientFactory, sheet: FakeSheet
) -> None:
    for bad in ("https://example.com/hook", "http://script.google.com/macros/s/x/exec", URL + "?x=1"):
        res = await admin.post(f"{DS}/webhooks", json={"label": "x", "url": bad})
        assert res.status_code == 422, bad
    added = await admin.post(f"{DS}/webhooks", json={"label": "Texas", "url": URL, "secret": "s3cret"})
    assert added.status_code == 201, added.text
    hook = added.json()
    assert hook["has_secret"] is True and "s3cret" not in added.text

    sheet.secret = "s3cret"
    tested = (await admin.post(f"{DS}/webhooks/{hook['id']}/test")).json()
    assert (tested["last_used_at"] is not None, tested["last_error"]) == (True, None)
    assert sheet.bodies[-1] == {"target": "github", "users": [], "secret": "s3cret"}
    sheet.secret = "changed"
    tested = (await admin.post(f"{DS}/webhooks/{hook['id']}/test")).json()
    assert "IMPORT_SECRET" in tested["last_error"]
    sheet.secret = None
    sheet.sign_in = True  # not deployed for Anyone: says what to change
    assert "Who has access to Anyone" in (await admin.post(f"{DS}/webhooks/{hook['id']}/test")).json()["last_error"]
    sheet.sign_in = False
    sheet.old_script = True
    assert "out of date" in (await admin.post(f"{DS}/webhooks/{hook['id']}/test")).json()["last_error"]

    # Someone else neither sees nor uses it.
    other = await client_as("employee")
    assert (await other.get(f"{DS}/webhooks")).json() == []
    assert (await other.post(f"{DS}/webhooks/{hook['id']}/test")).status_code == 404
    assert (await other.post(f"{DS}/exports", json={"webhook_id": hook["id"], "ids": []})).status_code == 404
    assert (await other.delete(f"{DS}/webhooks/{hook['id']}")).status_code == 404

    renamed = await admin.patch(f"{DS}/webhooks/{hook['id']}", json={"label": "Ohio", "secret": ""})
    assert (renamed.json()["label"], renamed.json()["has_secret"]) == ("Ohio", False)
    assert (await admin.delete(f"{DS}/webhooks/{hook['id']}")).status_code == 204
    assert (await admin.get(f"{DS}/webhooks")).json() == []


async def test_an_export_goes_in_batches_and_shows_where_each_developer_went(
    admin: httpx.AsyncClient, client_as: ClientFactory, sheet: FakeSheet
) -> None:
    ids = await developers("ann", "bob", "cid", "eve", commit=("bob",))
    hook = (await admin.post(f"{DS}/webhooks", json={"label": "Texas sheet", "url": URL})).json()
    sheet.rows["cid@example.com"] = {}  # already in the sheet

    started = await admin.post(
        f"{DS}/exports",
        json={"webhook_id": hook["id"], "ids": [ids["ann"], ids["bob"], ids["cid"], ids["eve"], ids["ann"]]},
    )
    assert started.status_code == 201, started.text
    export = started.json()
    assert (export["status"], export["total"], export["sent"]) == ("queued", 4, 0)  # each once

    await drain()
    done = (await admin.get(f"{DS}/exports/{export['id']}")).json()
    assert (done["status"], done["sent"], done["added"], done["skipped"]) == ("done", 4, 3, 1)
    assert [len(b["users"]) for b in sheet.bodies] == [2, 2]  # BATCH = 2
    assert all(b["target"] == "github" and "secret" not in b for b in sheet.bodies)
    bob = sheet.rows["bob@example.com"]
    assert (bob["email_source"], bob["username"], bob["country"], bob["keyword"]) == (
        "commit",
        "bob",
        "Texas",
        "python",
    )
    assert bob["commit_url"].startswith("https://github.com/bob/") and bob["exported_by"]
    # Where to look at their code: the commit's repository, or (a profile email) their repositories.
    assert bob["repository"] == "https://github.com/bob/p"
    assert sheet.rows["ann@example.com"]["repository"] == "https://github.com/ann?tab=repositories"
    assert sheet.rows["eve@example.com"]["name"] == "'=HYPERLINK(evil)"  # never run as a formula
    hook = (await admin.get(f"{DS}/webhooks")).json()[0]
    assert hook["last_result"] == "3 added, 1 already in the sheet"
    # All its exports so far, for the list of sheets.
    assert (hook["exports"], hook["total_added"], hook["total_skipped"]) == (1, 3, 1)

    # Everyone sees where developers went; filters by exported (by anyone, or me).
    employee = await client_as("employee")
    rows = {c["login"]: c for c in (await employee.get(f"{DS}/candidates")).json()["items"]}
    assert [(e["label"], e["mine"]) for e in rows["ann"]["exports"]] == [("Texas sheet", False)]

    async def logins(who: httpx.AsyncClient, exported: str) -> list[str]:
        res = await who.get(f"{DS}/candidates", params={"exported": exported})
        return sorted(c["login"] for c in res.json()["items"])

    await developers("dee")
    assert await logins(employee, "none") == ["dee"]
    assert await logins(employee, "any") == ["ann", "bob", "cid", "eve"]
    assert await logins(employee, "not_me") == ["ann", "bob", "cid", "dee", "eve"]
    assert await logins(admin, "me") == ["ann", "bob", "cid", "eve"]
    history = (await admin.get(f"{DS}/exports")).json()
    assert history["total"] == 1 and history["items"][0]["webhook_label"] == "Texas sheet"


async def test_exporting_every_match_marks_them_contacted_and_a_failing_sheet_is_retried(
    admin: httpx.AsyncClient, client_as: ClientFactory, sheet: FakeSheet
) -> None:
    ids = await developers("ann", "bob", "cid", "dee")
    hook = (await admin.post(f"{DS}/webhooks", json={"label": "S", "url": OTHER_URL})).json()
    await admin.post(f"{DS}/candidates/status", json={"status": "seen", "ids": [ids["ann"]]})
    await admin.post(f"{DS}/candidates/status", json={"status": "replied", "ids": [ids["bob"]]})
    await admin.post(f"{DS}/candidates/status", json={"status": "not_fit", "ids": [ids["dee"]]})
    other = await client_as("employee")
    await other.post(f"{DS}/candidates/status", json={"status": "seen", "ids": [ids["cid"]]})

    async def my_marks(who: httpx.AsyncClient) -> dict[str, str | None]:
        return {c["login"]: c["my_status"] for c in (await who.get(f"{DS}/candidates")).json()["items"]}

    sheet.fail_times = 2
    started = await admin.post(
        f"{DS}/exports", params={"q": "example.com"}, json={"webhook_id": hook["id"], "all_matching": True}
    )
    assert started.status_code == 201, started.text
    assert started.json()["total"] == 4
    logged = (await admin.get("/api/v1/audit-logs", params={"action": "github.developers.export"})).json()["items"]
    assert [e["after"] for e in logged] == [{"sheet": hook["label"], "developers": 4}] and logged[0]["actor_name"]
    before = {"ann": "seen", "bob": "replied", "cid": None, "dee": "not_fit"}
    assert await my_marks(admin) == before  # nothing changes until the sheet has them

    now = datetime.now(UTC)
    await drain(now=now)  # the first batch fails, and waits a minute
    state = (await admin.get(f"{DS}/exports/{started.json()['id']}")).json()
    assert (state["status"], state["sent"]) == ("running", 0) and "didn't answer as expected" in state["error"]
    assert await my_marks(admin) == before  # a failed batch changes no one
    await drain(now=now + timedelta(minutes=2))  # fails again, waits
    await drain(now=now + timedelta(minutes=4))  # then goes through
    state = (await admin.get(f"{DS}/exports/{started.json()['id']}")).json()
    assert (state["status"], state["added"], state["error"]) == ("done", 4, None)
    # In the sheet: the exporter's status becomes Contacted only where they had none; any status set stays.
    assert await my_marks(admin) == {"ann": "seen", "bob": "replied", "cid": "contacted", "dee": "not_fit"}
    assert (await my_marks(other))["cid"] == "seen"

    # A sheet that keeps failing fails the export, with why.
    sheet.fail_times = 10
    again = (await admin.post(f"{DS}/exports", json={"webhook_id": hook["id"], "ids": [ids["ann"]]})).json()
    for minutes in (0, 2, 4):
        await drain(now=now + timedelta(minutes=10 + minutes))
    failed = (await admin.get(f"{DS}/exports/{again['id']}")).json()
    assert failed["status"] == "failed" and failed["finished_at"] and "didn't answer" in failed["error"]
    assert (await admin.post(f"{DS}/exports", json={"webhook_id": hook["id"], "ids": []})).status_code == 422


async def test_the_sheet_script_can_be_downloaded_by_anyone_with_github_access(client_as: ClientFactory) -> None:
    employee = await client_as("employee")
    res = await employee.get(f"{DS}/sheet-script")
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/plain")
    assert 'filename="AI-Collaboration-Email_Invitation_Sender.gs"' in res.headers["content-disposition"]
    # The version that takes exported developers (target "github") and says so in its answer.
    assert "function doPost(e)" in res.text and "target: 'github'" in res.text
    assert (await (await client_as(None)).get(f"{DS}/sheet-script")).status_code == 403  # GitHub access only
    async with new_client() as anonymous:
        assert (await anonymous.get(f"{DS}/sheet-script")).status_code == 401  # signed in only
