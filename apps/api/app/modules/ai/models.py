from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Authored, Base, UUIDPk

PROVIDERS = ("anthropic", "openai")


class AiSettings(UUIDPk, Authored, Base):
    """The AI service the app uses (Settings → AI). Single row. The API key is never returned by the API."""

    __tablename__ = "ai_settings"
    __table_args__ = (
        CheckConstraint("singleton", name="singleton_true"),
        CheckConstraint(f"provider IN {PROVIDERS}", name="provider_valid"),
    )

    singleton: Mapped[bool] = mapped_column(default=True, unique=True)
    provider: Mapped[str] = mapped_column(String(20), default="anthropic")
    api_key: Mapped[str | None] = mapped_column(String(500))
    model: Mapped[str | None] = mapped_column(String(100))  # empty: the provider's default (service.DEFAULT_MODELS)
    version: Mapped[int] = mapped_column(default=1)
