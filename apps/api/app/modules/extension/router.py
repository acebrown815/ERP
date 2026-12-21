import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.modules.attachments import api as attachments
from app.modules.auth.api import CurrentUser, require
from app.modules.extension import service

router = APIRouter(prefix="/extension", tags=["extension"])

# Everyone who bids may download the extension; whoever manages bidding uploads new versions.
Reader = Depends(require("bidding.read"))
Manager = Depends(require("bidding.manage"))


class ReleaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: str
    name: str
    filename: str
    size: int
    sha256: str
    notes: str | None
    created_at: datetime


class ReleasesOut(BaseModel):
    items: list[ReleaseOut]
    can_manage: bool


@router.get("/releases", response_model=ReleasesOut)
async def list_releases(user: CurrentUser = Reader, session: AsyncSession = Depends(get_session)) -> ReleasesOut:
    rows = await service.releases(session)
    return ReleasesOut(items=[ReleaseOut.model_validate(r) for r in rows], can_manage=user.can("bidding.manage"))


@router.get("/releases/{release_id}/download")
async def download(
    release_id: uuid.UUID, user: CurrentUser = Reader, session: AsyncSession = Depends(get_session)
) -> FileResponse:
    row = await service.get(session, release_id)
    await service.downloaded(session, user=user, row=row)
    await session.commit()
    return FileResponse(
        attachments.get_storage().path_for(row.object_key),
        media_type="application/zip",
        filename=row.filename,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.post("/releases", response_model=ReleaseOut, status_code=201)
async def upload(
    file: UploadFile = File(...),
    notes: str | None = Form(default=None, max_length=2000),
    user: CurrentUser = Manager,
    session: AsyncSession = Depends(get_session),
) -> ReleaseOut:
    row = await service.upload(session, user=user, file=file, notes=notes)
    await session.commit()
    return ReleaseOut.model_validate(row)


@router.delete("/releases/{release_id}", status_code=204)
async def delete(
    release_id: uuid.UUID, user: CurrentUser = Manager, session: AsyncSession = Depends(get_session)
) -> Response:
    key = await service.delete(session, user=user, release_id=release_id)
    await session.commit()
    service.remove_file(key)
    return Response(status_code=204)
