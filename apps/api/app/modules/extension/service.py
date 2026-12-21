"""BidBot extension releases: an admin uploads the packed zip, everyone with bidding access downloads it and loads it
in Chrome (chrome://extensions → Load unpacked)."""

import json
import re
import uuid
import zipfile
from typing import Any

from fastapi import UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound, ValidationFailed, field_error
from app.modules.attachments import api as attachments
from app.modules.audit import api as audit
from app.modules.auth.api import CurrentUser
from app.modules.extension.models import ExtensionRelease

MAX_BYTES = 50 * 1024 * 1024
# Chrome's own rule for a manifest version: one to four numbers, separated by dots.
VERSION = re.compile(r"^\d{1,9}(\.\d{1,9}){0,3}$")


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _invalid(message: str) -> ValidationFailed:
    return ValidationFailed("Not a BidBot extension zip", errors=[field_error("file", message)])


def read_manifest(path: str) -> dict[str, Any]:
    """The extension's manifest.json, at the top of the zip or inside the one folder the zip holds."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.rsplit("/", 1)[-1] == "manifest.json" and n.count("/") <= 1]
            if not names:
                raise _invalid("The zip has no manifest.json. Pack the extension with npm run pack.")
            manifest = json.loads(zf.read(min(names, key=lambda n: n.count("/"))))
    except zipfile.BadZipFile as e:
        raise _invalid("The file isn't a zip.") from e
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise _invalid("The manifest.json in the zip can't be read.") from e
    if not isinstance(manifest, dict) or not isinstance(manifest.get("manifest_version"), int):
        raise _invalid("The manifest.json in the zip isn't a browser extension's.")
    version = manifest.get("version")
    if not isinstance(version, str) or not VERSION.match(version):
        raise _invalid("The manifest.json in the zip has no valid version.")
    return manifest


async def releases(session: AsyncSession) -> list[ExtensionRelease]:
    """Newest version first."""
    rows = (await session.execute(select(ExtensionRelease))).scalars()
    return sorted(rows, key=lambda r: version_key(r.version), reverse=True)


async def get(session: AsyncSession, release_id: uuid.UUID) -> ExtensionRelease:
    row = await session.get(ExtensionRelease, release_id)
    if row is None:
        raise NotFound("Release not found")
    return row


async def upload(session: AsyncSession, *, user: CurrentUser, file: UploadFile, notes: str | None) -> ExtensionRelease:
    storage = attachments.get_storage()
    key = f"extension/{uuid.uuid4()}.zip"
    size, sha256 = await storage.save(key, file, MAX_BYTES)
    path = storage.path_for(key)
    try:
        manifest = read_manifest(str(path))
        version = manifest["version"]
        if (await session.execute(select(ExtensionRelease.id).where(ExtensionRelease.version == version))).first():
            raise Conflict(
                f"Version {version} is already uploaded. Raise the version in manifest.json, pack again and upload."
            )
        name = str(manifest.get("name") or "BidBot")[:120]
        row = ExtensionRelease(
            version=version,
            name=name,
            filename=f"{re.sub(r'[^A-Za-z0-9._-]+', '-', name)}-{version}.zip",
            size=size,
            sha256=sha256,
            object_key=key,
            notes=(notes or "").strip() or None,
            uploaded_by=user.id,
        )
        session.add(row)
        await session.flush()
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    await audit.record(
        session,
        actor_id=user.id,
        action="extension.uploaded",
        entity_type="extension_release",
        entity_id=row.id,
        after={"version": version, "size": size, "sha256": sha256},
    )
    return row


async def downloaded(session: AsyncSession, *, user: CurrentUser, row: ExtensionRelease) -> None:
    await audit.record(
        session,
        actor_id=user.id,
        action="extension.downloaded",
        entity_type="extension_release",
        entity_id=row.id,
        after={"version": row.version},
    )


async def delete(session: AsyncSession, *, user: CurrentUser, release_id: uuid.UUID) -> str:
    """Removes the release; returns its file's storage key, for the caller to delete once committed."""
    row = await get(session, release_id)
    await audit.record(
        session,
        actor_id=user.id,
        action="extension.deleted",
        entity_type="extension_release",
        entity_id=row.id,
        before={"version": row.version, "sha256": row.sha256},
    )
    await session.delete(row)
    await session.flush()
    return row.object_key


def remove_file(key: str) -> None:
    attachments.get_storage().path_for(key).unlink(missing_ok=True)
