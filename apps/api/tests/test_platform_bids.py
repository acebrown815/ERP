"""All bids: platform bids (everyone reads them, people change their own), the bids sheet's job-board applications
next to them, tabs of the sheet assigned to a platform, how far bids get, and CSV import."""

from collections.abc import Iterator

import httpx
import pytest

from app.main import app
from app.modules.bidding.cache import SnapshotCache, registered_tab_consumers
from app.modules.bidding.deps import get_cache
from app.modules.bidding.sheets import BidTab
from app.modules.platform_bids.importer import TAB_HEADER_ROW, parse, parse_tab
from tests import factories
from tests.bidding_fixtures import BID_HEADER, bid_row
from tests.conftest import ClientFactory

API = "/api/v1"
BIDS = f"{API}/platform-bids"


class People:
    def __init__(self) -> None:
        self.ana: httpx.AsyncClient
        self.ana_id: str
        self.ben: httpx.AsyncClient
        self.ben_id: str


@pytest.fixture
async def people(client_as: ClientFactory) -> People:
    p = People()
    p.ana = await client_as("employee")
    p.ana_id = await factories.employee("Ana Bidder", user_id=p.ana.user_id)  # type: ignore[attr-defined]
    p.ben = await client_as("employee")
    p.ben_id = await factories.employee("Ben Bidder", user_id=p.ben.user_id)  # type: ignore[attr-defined]
    return p


async def platform(client: httpx.AsyncClient, name: str) -> dict:
    found = [p for p in (await client.get(f"{API}/bid-platforms")).json() if p["name"] == name]
    assert found, name
    return found[0]


def bid(platform_id: str, **kw: object) -> dict:
    out: dict = {
        "platform_id": platform_id,
        "bid_date": "2026-11-10",
        "title": "Build a Next.js dashboard",
        "url": "https://www.upwork.com/jobs/~01",
        "client": "Acme",
        "rate_type": "fixed",
        "amount": "800",
        "connects": 16,
    }
    out.update(kw)
    return out


async def test_platforms_are_seeded_and_everyone_reads_them(people: People) -> None:
    names = [p["name"] for p in (await people.ana.get(f"{API}/bid-platforms")).json()]
    assert names[:2] == ["Job boards", "Upwork"] and {"micro1", "Outlier", "Other"} <= set(names)
    upwork = await platform(people.ana, "Upwork")
    assert upwork["uses_connects"] is True and upwork["kind"] == "freelance"
    assert (await platform(people.ana, "micro1"))["kind"] == "ai_training"


async def test_people_record_their_own_and_read_everyones(people: People) -> None:
    upwork = await platform(people.ana, "Upwork")
    res = await people.ana.post(BIDS, json=bid(upwork["id"]))
    assert res.status_code == 201, res.text
    mine = res.json()
    assert mine["employee_name"] == "Ana Bidder" and mine["platform_name"] == "Upwork"
    assert mine["connects"] == 16 and mine["status"] == "submitted" and mine["can_edit"] is True

    # Ben sees Ana's bid, and can't change or delete it.
    seen = (await people.ben.get(BIDS)).json()
    assert seen["total"] == 1 and seen["items"][0]["can_edit"] is False
    res = await people.ben.patch(f"{BIDS}/{mine['id']}", json={"version": mine["version"], "status": "hired"})
    assert res.status_code == 403
    assert (await people.ben.delete(f"{BIDS}/{mine['id']}")).status_code == 403
    # Nor record one as Ana.
    res = await people.ben.post(BIDS, json=bid(upwork["id"], employee_id=people.ana_id))
    assert res.status_code == 403

    # Ana changes and deletes her own.
    res = await people.ana.patch(f"{BIDS}/{mine['id']}", json={"version": mine["version"], "status": "viewed"})
    assert res.status_code == 200 and res.json()["status"] == "viewed"
    assert (await people.ana.delete(f"{BIDS}/{mine['id']}")).status_code == 204
    assert (await people.ana.get(BIDS)).json()["total"] == 0


async def test_an_administrator_records_for_anyone(admin: httpx.AsyncClient, people: People) -> None:
    upwork = await platform(admin, "Upwork")
    res = await admin.post(BIDS, json=bid(upwork["id"], employee_id=people.ben_id))
    assert res.status_code == 201, res.text
    assert res.json()["employee_name"] == "Ben Bidder"
    assert (await admin.get(f"{BIDS}/options")).json()["record_for_others"] is True
    assert (await people.ana.get(f"{BIDS}/options")).json()["record_for_others"] is False


async def test_connects_only_on_platforms_that_use_them(people: People) -> None:
    micro1 = await platform(people.ana, "micro1")
    res = await people.ana.post(BIDS, json=bid(micro1["id"], kind="application", connects=10, url=None))
    assert res.status_code == 201, res.text
    assert res.json()["connects"] is None and res.json()["kind"] == "application"


async def test_a_bid_cant_be_in_the_future_or_on_an_unknown_platform(people: People) -> None:
    upwork = await platform(people.ana, "Upwork")
    res = await people.ana.post(BIDS, json=bid(upwork["id"], bid_date="2099-01-01"))
    assert res.status_code == 422 and res.json()["errors"][0]["field"] == "bid_date"
    res = await people.ana.post(BIDS, json=bid("00000000-0000-0000-0000-000000000000"))
    assert res.status_code == 422 and res.json()["errors"][0]["field"] == "platform_id"


async def test_the_funnel_counts_how_far_each_bid_got(people: People) -> None:
    upwork = await platform(people.ana, "Upwork")
    micro1 = await platform(people.ana, "micro1")

    async def move(b: dict, *statuses: str) -> dict:
        for s in statuses:
            res = await people.ana.patch(f"{BIDS}/{b['id']}", json={"version": b["version"], "status": s})
            assert res.status_code == 200, res.text
            b = res.json()
        return b

    a = (await people.ana.post(BIDS, json=bid(upwork["id"], url="https://www.upwork.com/jobs/~a"))).json()
    b = (await people.ana.post(BIDS, json=bid(upwork["id"], url="https://www.upwork.com/jobs/~b"))).json()
    (await people.ben.post(BIDS, json=bid(micro1["id"], url=None, title="AI trainer", amount=None))).json()
    await move(a, "viewed", "interview", "declined")  # reached the interview, then lost
    await move(b, "replied", "hired")

    s = (await people.ben.get(f"{BIDS}/stats")).json()
    t = s["total"]
    assert (t["bids"], t["viewed"], t["replied"], t["interview"], t["hired"], t["open"]) == (3, 2, 2, 2, 1, 1)
    assert t["connects"] == 32 and t["won"] == {"USD": "800.0000"}
    assert t["hire_rate"] == "0.333" and t["connects_per_hire"] == "32.0"
    up = next(p for p in s["platforms"] if p["name"] == "Upwork")
    assert (up["bids"], up["hired"], up["response_rate"]) == (2, 1, "1.000")
    assert [(p["name"], p["bids"]) for p in s["people"]] == [("Ana Bidder", 2), ("Ben Bidder", 1)]
    assert s["weeks"] == [{"week_start": "2026-11-09", "bids": 3, "replied": 2, "hired": 1}]

    # Filters apply to the figures too.
    only_ben = (await people.ana.get(f"{BIDS}/stats", params={"employee_id": people.ben_id})).json()
    assert only_ben["total"]["bids"] == 1


CSV = """Date,Platform,Account,Type,Job title,Job link,Client,Rate type,Amount,Currency,Connects,Status,Notes
2026-11-10,Upwork,Main profile,Proposal,React dashboard,https://www.upwork.com/jobs/~x1,Acme,Fixed,"$1,200",USD,16,Viewed,first
11/11/2026,micro1,,Application,AI trainer (coding),,micro1,Hourly,25,usd,,Submitted,
2026-11-12,Nowhere,,Proposal,Bad platform,,,,,,,,
not a date,Upwork,,Proposal,Bad date,,,,,,,Maybe,
"""


async def test_csv_import_previews_then_saves_and_updates(people: People) -> None:
    preview = await people.ana.post(f"{BIDS}/import", json={"csv": CSV})
    assert preview.status_code == 200, preview.text
    p = preview.json()
    assert (p["rows"], p["created"], p["updated"], p["committed"]) == (4, 2, 0, False)
    messages = {e["line"]: e["message"] for e in p["errors"]}
    assert "Platform 'Nowhere' isn't in the list" in messages[4]
    assert any("isn't a date" in e["message"] for e in p["errors"] if e["line"] == 5)
    assert any("Status 'Maybe'" in e["message"] for e in p["errors"] if e["line"] == 5)
    assert (await people.ana.get(BIDS)).json()["total"] == 0  # a preview saves nothing

    saved = (await people.ana.post(f"{BIDS}/import", json={"csv": CSV, "commit": True})).json()
    assert (saved["created"], saved["committed"]) == (2, True)
    items = {b["title"]: b for b in (await people.ana.get(BIDS)).json()["items"]}
    assert items["React dashboard"]["amount"] == "1200.0000" and items["React dashboard"]["status"] == "viewed"
    assert items["React dashboard"]["account"] == "Main profile" and items["React dashboard"]["connects"] == 16
    trainer = items["AI trainer (coding)"]
    assert (trainer["bid_date"], trainer["currency"], trainer["rate_type"]) == ("2026-11-11", "USD", "hourly")

    # The same file again changes nothing; a new status updates the bid it already is.
    again = (await people.ana.post(f"{BIDS}/import", json={"csv": CSV, "commit": True})).json()
    assert (again["created"], again["updated"], again["unchanged"]) == (0, 0, 2)
    moved = CSV.replace(",Viewed,first", ",Interview,first")
    again = (await people.ana.post(f"{BIDS}/import", json={"csv": moved, "commit": True})).json()
    assert (again["created"], again["updated"]) == (0, 1)
    assert (await people.ana.get(f"{BIDS}/stats")).json()["total"]["interview"] == 1


async def test_csv_without_the_needed_columns_is_refused(people: People) -> None:
    res = await people.ana.post(f"{BIDS}/import", json={"csv": "Name,Price\nx,1\n"})
    assert res.status_code == 422
    assert "Missing columns: Date, Title, Platform" in res.json()["errors"][0]["message"]


def test_the_template_parses_with_other_header_names() -> None:
    rows = parse("bid date,site,title,link,status\n2026-11-02,Upwork,Job,https://x.dev/j,No response\n")
    assert rows[0].errors == [] and rows[0].values["status"] == "no_response"


async def test_only_administrators_change_the_platform_list(admin: httpx.AsyncClient, people: People) -> None:
    res = await people.ana.post(f"{API}/bid-platforms", json={"name": "Contra"})
    assert res.status_code == 403
    res = await admin.post(f"{API}/bid-platforms", json={"name": "Contra", "kind": "freelance"})
    assert res.status_code == 201, res.text
    res = await admin.post(f"{API}/bid-platforms", json={"name": "contra"})
    assert res.status_code == 422
    created = (await admin.get(f"{API}/bid-platforms")).json()
    contra = next(p for p in created if p["name"] == "Contra")
    url = f"{API}/bid-platforms/{contra['id']}"
    res = await admin.patch(url, json={"version": contra["version"], "is_active": False})
    assert res.status_code == 200 and res.json()["is_active"] is False
    # An inactive platform isn't offered for new bids.
    names = [p["name"] for p in (await people.ana.get(f"{BIDS}/options")).json()["platforms"]]
    assert "Contra" not in names
    res = await people.ana.post(BIDS, json=bid(contra["id"]))
    assert res.status_code == 422


# ---- the bids sheet: job-board applications, and tabs assigned to a platform -------------------------------------


class Sheet:
    """The bids sheet, as its web app would return it; tests change its tabs, then read it again."""

    def __init__(self) -> None:
        self.tabs: list[BidTab] = []
        self.cache = SnapshotCache(
            bids_reader=self.read, jobs_reader=None, ttl_seconds=300, tab_consumers=registered_tab_consumers()
        )

    def read(self) -> list[BidTab]:
        return list(self.tabs)

    async def reread(self) -> None:
        self.cache.invalidate()
        await self.cache.get(force=True)


@pytest.fixture
def sheet() -> Iterator[Sheet]:
    s = Sheet()
    app.dependency_overrides[get_cache] = lambda: s.cache
    yield s
    app.dependency_overrides.pop(get_cache, None)


def tab_row(row: int, title: str, link: str, *, status: str = "Submitted", date: str = "2026-11-10") -> dict:
    values = {"Date": date, "Title": title, "Link": link, "Status": status, "Client": "Acme"}
    values |= {"Profile": "Main", "Type": "Proposal", "Rate type": "Fixed", "Amount": "500", "Currency": "USD"}
    values["Credits"] = "12"
    return {"row": row, **{h: values.get(h, "") for h in TAB_HEADER_ROW}}


def test_the_main_columns_come_first_and_the_rest_is_optional() -> None:
    assert TAB_HEADER_ROW[:3] == ["Date", "Title", "Link"]
    # A tab with only the main columns: Status submitted, no rate, Type left to the platform.
    rows = parse_tab(
        ["Date", "Title", "Link"], [{"row": 2, "Date": "2026-11-10", "Title": "Data labeling", "Link": ""}], "micro1"
    )
    v = rows[0].values
    assert rows[0].errors == [] and (v["status"], v["rate_type"], v["kind"], v["url"]) == (
        "submitted",
        "none",
        None,
        None,
    )
    # Old column names still work.
    old = parse("Date,Platform,Job title,Job link,Connects\n2026-11-10,Upwork,Dashboard,https://x.dev/j,8\n")[0]
    assert old.errors == [] and (old.values["title"], old.values["url"], old.values["connects"]) == (
        "Dashboard",
        "https://x.dev/j",
        8,
    )


async def test_a_bid_with_only_the_main_columns_gets_sensible_defaults(
    people: People, sheet: "Sheet", admin: httpx.AsyncClient
) -> None:
    await profile(people.ana, "Ana Upwork", "Ana micro1")
    main = ["Date", "Title", "Link"]
    upwork = {"row": 2, "Date": "2026-11-10", "Title": "Shopify fix", "Link": "https://www.upwork.com/jobs/~m1"}
    micro1 = {"row": 2, "Date": "2026-11-11", "Title": "AI trainer", "Link": ""}
    sheet.tabs = [BidTab("Ana Upwork", main, [upwork]), BidTab("Ana micro1", main, [micro1])]
    for tab, name in (("Ana Upwork", "Upwork"), ("Ana micro1", "micro1")):
        await admin.put(
            f"{BIDS}/sheet-tabs", json={"tab_name": tab, "platform_id": (await platform(admin, name))["id"]}
        )
    await sheet.reread()
    items = {b["title"]: b for b in (await people.ana.get(BIDS)).json()["items"]}
    assert (items["Shopify fix"]["kind"], items["Shopify fix"]["status"], items["Shopify fix"]["rate_type"]) == (
        "proposal",
        "submitted",
        "none",
    )
    assert items["AI trainer"]["kind"] == "application" and items["AI trainer"]["url"] is None


async def profile(client: httpx.AsyncClient, *names: str) -> None:
    res = await client.put(f"{API}/bidding/me/profile", json={"profile_names": list(names)})
    assert res.status_code == 200, res.text


async def test_job_board_applications_are_listed_with_the_other_bids(
    people: People, sheet: Sheet, client_as: ClientFactory
) -> None:
    sheet.tabs = [
        BidTab(
            "Ana Jobs", BID_HEADER, [bid_row(2, "https://x.dev/1", date="2026-11-02", title="Backend", company="Acme")]
        )
    ]
    await profile(people.ana, "Ana Jobs")
    upwork = await platform(people.ana, "Upwork")
    await people.ana.post(BIDS, json=bid(upwork["id"]))

    items = (await people.ana.get(BIDS)).json()["items"]
    assert [(b["source"], b["platform_name"]) for b in items] == [("app", "Upwork"), ("job_board", "Job boards")]
    job = items[1]
    assert (job["employee_name"], job["client"], job["kind"], job["can_edit"]) == (
        "Ana Bidder",
        "Acme",
        "application",
        False,
    )
    assert job["sheet_tab"] == "Ana Jobs" and job["in_job_list"] is False

    # Job-board applications follow the bidding pages' rule: an employee sees their own, a manager everyone's.
    assert [b["source"] for b in (await people.ben.get(BIDS)).json()["items"]] == ["app"]
    manager = await client_as("project_manager")
    assert (await manager.get(BIDS)).json()["total"] == 2

    # They count as bids, but have no status: the rates are of the tracked ones.
    s = (await people.ana.get(f"{BIDS}/stats")).json()
    assert (s["total"]["bids"], s["total"]["tracked"]) == (2, 1)
    boards = next(p for p in s["platforms"] if p["name"] == "Job boards")
    assert (boards["bids"], boards["tracked"], boards["response_rate"]) == (1, 0, None)
    only_boards = (await people.ana.get(BIDS, params={"platform_id": job["platform_id"]})).json()
    assert [b["source"] for b in only_boards["items"]] == ["job_board"]


async def test_a_tab_assigned_to_a_platform_brings_its_bids_in(
    admin: httpx.AsyncClient, people: People, sheet: Sheet
) -> None:
    await profile(people.ana, "Ana Jobs", "Ana Upwork")
    jobs = BidTab(
        "Ana Jobs", BID_HEADER, [bid_row(2, "https://x.dev/1", date="2026-11-02", title="Backend", company="Acme")]
    )
    upwork_tab = [
        tab_row(2, "Dashboard", "https://www.upwork.com/jobs/~s1", status="Interview"),
        tab_row(3, "Broken", "", date="soon"),
    ]
    sheet.tabs = [jobs, BidTab("Ana Upwork", TAB_HEADER_ROW, upwork_tab), BidTab("Carol Upwork", TAB_HEADER_ROW, [])]
    upwork = await platform(admin, "Upwork")

    assert (await people.ana.put(f"{BIDS}/sheet-tabs", json={"tab_name": "Ana Upwork"})).status_code == 403
    res = await admin.put(f"{BIDS}/sheet-tabs", json={"tab_name": "Ana Upwork", "platform_id": upwork["id"]})
    assert res.status_code == 200, res.text
    # Saved at once; the sheet is read again in the background (a large one takes minutes).
    assert res.json()[0]["last_result"] == "Waiting for the next read of the bids sheet…"
    await admin.put(f"{BIDS}/sheet-tabs", json={"tab_name": "Carol Upwork", "platform_id": upwork["id"]})
    await sheet.reread()
    tabs = {t["tab_name"]: t for t in (await admin.get(f"{BIDS}/sheet-tabs")).json()}
    assert tabs["Ana Upwork"]["platform_name"] == "Upwork"
    # (The sheet may have been read more than once by now: then Ana's bid was already in.)
    assert tabs["Ana Upwork"]["last_result"].startswith("1 bid: ")
    assert "1 row with problems" in tabs["Ana Upwork"]["last_result"]
    assert "row 3: Date 'soon' isn't a date" in tabs["Ana Upwork"]["last_result"]
    assert "Nobody has this tab" in tabs["Carol Upwork"]["last_result"]

    items = (await people.ana.get(BIDS)).json()["items"]
    assert [(b["source"], b["title"]) for b in items] == [("sheet", "Dashboard"), ("job_board", "Backend")]
    mine = items[0]
    assert (mine["platform_name"], mine["status"], mine["connects"], mine["sheet_tab"]) == (
        "Upwork",
        "interview",
        12,
        "Ana Upwork",
    )
    assert mine["can_edit"] is False
    res = await people.ana.patch(f"{BIDS}/{mine['id']}", json={"version": mine["version"], "status": "hired"})
    assert res.status_code == 403 and "change it there" in res.json()["detail"]
    assert (await people.ana.delete(f"{BIDS}/{mine['id']}")).status_code == 403
    sources = {t["name"]: t for t in (await admin.get(f"{API}/bidding/sources")).json()["tabs"]}
    assert sources["Ana Upwork"]["platform_tab"] is True and sources["Ana Jobs"]["platform_tab"] is False

    # The sheet is the source: a change there shows on the next read; a row gone from it, goes.
    upwork_tab[0] = tab_row(2, "Dashboard", "https://www.upwork.com/jobs/~s1", status="Hired")
    upwork_tab.append(tab_row(4, "Landing page", "https://www.upwork.com/jobs/~s2"))
    await sheet.reread()
    s = (await people.ana.get(f"{BIDS}/stats")).json()["total"]
    assert (s["bids"], s["tracked"], s["interview"], s["hired"]) == (3, 2, 1, 1)
    del upwork_tab[0]
    await sheet.reread()
    titles = [b["title"] for b in (await people.ana.get(BIDS)).json()["items"] if b["source"] == "sheet"]
    assert titles == ["Landing page"]

    # Back to job boards: its platform bids go at once.
    await admin.put(f"{BIDS}/sheet-tabs", json={"tab_name": "Ana Upwork", "platform_id": None})
    await sheet.reread()  # let the background read finish inside this test
    assert [b["source"] for b in (await people.ana.get(BIDS)).json()["items"]] == ["job_board"]
    assert [t["tab_name"] for t in (await admin.get(f"{BIDS}/sheet-tabs")).json()] == ["Carol Upwork"]
