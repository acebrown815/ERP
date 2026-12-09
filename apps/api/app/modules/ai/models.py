import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, SmallInteger, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Authored, Base, Timestamps, UUIDPk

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


class AiCall(UUIDPk, Base):
    """One use of the AI service (Settings → AI → Usage): which feature, which model, how many tokens, and what it
    probably cost. A run that calls tools (Ask the ERP) is one row with its requests added up."""

    __tablename__ = "ai_calls"
    __table_args__ = (Index("ix_ai_calls_created", "created_at"),)

    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    feature: Mapped[str] = mapped_column(String(40))  # company_brief, watchlist_explain, ask, ...
    prompt_version: Mapped[str | None] = mapped_column(String(20))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(100))  # the one that answered (a fallback model, if one did)
    requests: Mapped[int] = mapped_column(SmallInteger, default=1)
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))  # None: a model without a known price
    duration_ms: Mapped[int] = mapped_column(default=0)
    ok: Mapped[bool] = mapped_column(default=True)
    error: Mapped[str | None] = mapped_column(String(300))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


RATINGS = (-1, 1)


class AiFeedback(UUIDPk, Timestamps, Base):
    """Thumbs up or down from one person on one AI answer (a brief, an explanation, an answer in Ask the ERP), with the
    model and prompt version that made it, so a prompt change can be judged by what people thought of it."""

    __tablename__ = "ai_feedback"
    __table_args__ = (
        UniqueConstraint("feature", "subject_id", "user_id"),
        CheckConstraint(f"rating IN {RATINGS}", name="rating_valid"),
    )

    feature: Mapped[str] = mapped_column(String(40))
    subject_id: Mapped[uuid.UUID]  # the brief, the finding, the question
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    rating: Mapped[int] = mapped_column(SmallInteger)
    comment: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(20))
