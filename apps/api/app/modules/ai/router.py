"""Settings → AI: which AI service the app uses. Administrators only (settings.manage); the key is never returned."""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.errors import ValidationFailed, field_error
from app.modules.ai import service
from app.modules.auth.api import CurrentUser, require

router = APIRouter(prefix="/settings/ai", tags=["ai"])

Admin = Depends(require("settings.manage"))
Provider = Literal["anthropic", "openai"]


class AiSettingsOut(BaseModel):
    provider: Provider
    model: str | None  # None: the provider's default
    default_models: dict[str, str]
    has_key: bool
    key_hint: str | None  # the key's last 4 characters, to recognise it
    version: int | None


class AiSettingsIn(BaseModel):
    version: int | None = None
    provider: Provider
    api_key: str | None = Field(default=None, max_length=500)  # None: keep the saved key; "": remove it
    model: str | None = Field(default=None, max_length=100)


class AiTestOut(BaseModel):
    ok: bool
    message: str
    items: list[str]


async def _out(session: AsyncSession) -> AiSettingsOut:
    row = await service.settings_row(session)
    return AiSettingsOut(
        provider=row.provider if row else "anthropic",  # type: ignore[arg-type]
        model=row.model if row else None,
        default_models=service.DEFAULT_MODELS,
        has_key=bool(row and row.api_key),
        key_hint=row.api_key[-4:] if row and row.api_key else None,
        version=row.version if row else None,
    )


@router.get("", response_model=AiSettingsOut)
async def get_ai_settings(_: CurrentUser = Admin, session: AsyncSession = Depends(get_session)) -> AiSettingsOut:
    return await _out(session)


@router.put("", response_model=AiSettingsOut)
async def save_ai_settings(
    body: AiSettingsIn, user: CurrentUser = Admin, session: AsyncSession = Depends(get_session)
) -> AiSettingsOut:
    await service.save(
        session, actor_id=user.id, version=body.version, provider=body.provider, api_key=body.api_key, model=body.model
    )
    await session.commit()
    return await _out(session)


SAMPLE_PLAN = (
    "<h3>Website for Acme</h3><ul><li><p><strong>Mon:</strong> finish the login page</p></li>"
    "<li><p><strong>Wed:</strong> demo to the client</p></li></ul><p>Upwork: send 10 proposals.</p>"
)


@router.post("/test", response_model=AiTestOut)
async def test_ai_settings(_: CurrentUser = Admin, session: AsyncSession = Depends(get_session)) -> AiTestOut:
    """Reads a small sample plan with the saved settings, to check the key and model work."""
    cfg = await service.config(session)
    if cfg is None:
        raise ValidationFailed("No key", errors=[field_error("api_key", "Save an API key first")])
    try:
        items = await service.extract_plan_items(cfg, SAMPLE_PLAN)
    except service.AiUnavailable as e:
        return AiTestOut(ok=False, message=str(e), items=[])
    return AiTestOut(ok=True, message=f"{cfg.model} read the sample plan as {len(items)} tasks", items=items)
