"""BidBot extension downloads: whoever manages bidding uploads the packed zip; everyone with bidding access lists and
downloads it."""

import io
import json
import shutil
import zipfile

import httpx
import pytest

from app.modules.attachments.api import get_storage
from tests.conftest import ClientFactory

E = "/api/v1/extension/releases"


@pytest.fixture(autouse=True)
def no_releases_on_disk() -> None:
    shutil.rmtree(get_storage().path_for("extension"), ignore_errors=True)


def packed(version: str = "1.0.7", *, folder: str | None = "BidBot", manifest: object | None = None) -> bytes:
    buf = io.BytesIO()
    prefix = f"{folder}/" if folder else ""
    with zipfile.ZipFile(buf, "w") as zf:
        content = manifest if manifest is not None else {"manifest_version": 3, "name": "BidBot", "version": version}
        zf.writestr(f"{prefix}manifest.json", json.dumps(content))
        zf.writestr(f"{prefix}content.js", "console.log('hi')")
    return buf.getvalue()


def upload_of(content: bytes, name: str = "BidBot.zip") -> dict:
    return {"file": (name, content, "application/zip")}


async def test_bidders_download_what_the_manager_uploads(admin: httpx.AsyncClient, client_as: ClientFactory) -> None:
    res = await admin.post(E, files=upload_of(packed("1.0.7")), data={"notes": "  First release  "})
    assert res.status_code == 201, res.text
    first = res.json()
    assert (first["version"], first["name"], first["filename"], first["notes"]) == (
        "1.0.7",
        "BidBot",
        "BidBot-1.0.7.zip",
        "First release",
    )
    # A manifest at the top of the zip works too; the list is newest version first (1.0.10 after 1.0.9).
    for version in ("1.0.10", "1.0.9"):
        assert (await admin.post(E, files=upload_of(packed(version, folder=None)))).status_code == 201

    bidder = await client_as("employee")
    listed = (await bidder.get(E)).json()
    assert [r["version"] for r in listed["items"]] == ["1.0.10", "1.0.9", "1.0.7"]
    assert listed["can_manage"] is False
    assert (await admin.get(E)).json()["can_manage"] is True

    got = await bidder.get(f"{E}/{first['id']}/download")
    assert got.status_code == 200
    assert got.content == packed("1.0.7")
    assert got.headers["content-type"] == "application/zip"
    assert 'filename="BidBot-1.0.7.zip"' in got.headers["content-disposition"]

    audit = (await admin.get("/api/v1/audit-logs", params={"entity_type": "extension_release"})).json()
    actions = {a["action"] for a in audit["items"]}
    assert {"extension.uploaded", "extension.downloaded"} <= actions


async def test_only_bidding_managers_upload_or_delete(admin: httpx.AsyncClient, client_as: ClientFactory) -> None:
    release = (await admin.post(E, files=upload_of(packed()))).json()
    bidder = await client_as("employee")
    assert (await bidder.post(E, files=upload_of(packed("2.0")))).status_code == 403
    assert (await bidder.delete(f"{E}/{release['id']}")).status_code == 403

    # No bidding access at all: no list, no download.
    accountant = await client_as("finance_manager")
    assert (await accountant.get(E)).status_code == 403
    assert (await accountant.get(f"{E}/{release['id']}/download")).status_code == 403


async def test_upload_rejects_what_isnt_an_extension(admin: httpx.AsyncClient) -> None:
    cases = {
        b"not a zip": "isn't a zip",
        packed(manifest={"name": "x", "version": "1.0"}): "isn't a browser extension",
        packed(manifest={"manifest_version": 3, "version": "1.0-beta"}): "no valid version",
    }
    no_manifest = io.BytesIO()
    with zipfile.ZipFile(no_manifest, "w") as zf:
        zf.writestr("readme.txt", "hello")
    cases[no_manifest.getvalue()] = "no manifest.json"
    for content, message in cases.items():
        res = await admin.post(E, files=upload_of(content))
        assert res.status_code == 422, res.text
        assert message in res.json()["errors"][0]["message"]

    assert (await admin.post(E, files=upload_of(packed("1.2")))).status_code == 201
    again = await admin.post(E, files=upload_of(packed("1.2")))
    assert again.status_code == 409
    assert "already uploaded" in again.json()["detail"]
    # Nothing rejected stays on disk: only the one release's file.
    assert len(list(get_storage().path_for("extension").iterdir())) == 1


async def test_delete_removes_the_release_and_its_file(admin: httpx.AsyncClient) -> None:
    release = (await admin.post(E, files=upload_of(packed("3.1")))).json()
    files = list(get_storage().path_for("extension").iterdir())
    assert (await admin.delete(f"{E}/{release['id']}")).status_code == 204
    assert (await admin.get(E)).json()["items"] == []
    assert (await admin.get(f"{E}/{release['id']}/download")).status_code == 404
    assert not any(f.exists() for f in files)
