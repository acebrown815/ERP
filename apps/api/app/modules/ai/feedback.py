"""What people think of the AI's answers, and what the AI costs: thumbs up or down on an answer (any feature that
shows one), and Settings → AI → Usage for administrators (calls, tokens, estimated cost and the ratings, per feature
and prompt version)."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import lookup
from app.core.db import get_session
from app.modules.ai.models import AiCall, AiFeedback
from app.modules.auth.api import CurrentUser, current_user, require

router = APIRouter(tags=["ai"])

Admin = Depends(require("settings.manage"))

# Answers people can rate: the Company Brief, a Group Brief, an explanation of a Watchlist finding, an answer in Ask
# the ERP.
Feature = Literal["company_brief", "group_brief", "watchlist_explain", "ask"]


class FeedbackIn(BaseModel):
    feature: Feature
    subject_id: uuid.UUID
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=2000)
    model: str | None = Field(default=None, max_length=100)
    prompt_version: str | None = Field(default=None, max_length=20)


class FeedbackOut(BaseModel):
    subject_id: uuid.UUID
    rating: int
    comment: str | None


@router.put("/ai/feedback", response_model=FeedbackOut)
async def rate(
    body: FeedbackIn, user: CurrentUser = Depends(current_user), session: AsyncSession = Depends(get_session)
) -> FeedbackOut:
    """Your rating of one answer; rating again replaces it."""
    row = (
        await session.execute(
            select(AiFeedback).where(
                AiFeedback.feature == body.feature,
                AiFeedback.subject_id == body.subject_id,
                AiFeedback.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = AiFeedback(feature=body.feature, subject_id=body.subject_id, user_id=user.id, rating=body.rating)
        session.add(row)
    row.rating = body.rating
    row.comment = (body.comment or "").strip() or None
    row.model, row.prompt_version = body.model, body.prompt_version
    await session.commit()
    return FeedbackOut(subject_id=row.subject_id, rating=row.rating, comment=row.comment)


@router.delete("/ai/feedback", status_code=204)
async def unrate(
    feature: Feature,
    subject_id: uuid.UUID,
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await session.execute(
        delete(AiFeedback).where(
            AiFeedback.feature == feature, AiFeedback.subject_id == subject_id, AiFeedback.user_id == user.id
        )
    )
    await session.commit()


@router.get("/ai/feedback/mine", response_model=list[FeedbackOut])
async def my_ratings(
    feature: Feature,
    subject_ids: list[uuid.UUID] = Query(default=[], max_length=200),
    user: CurrentUser = Depends(current_user),
    session: AsyncSession = Depends(get_session),
) -> list[FeedbackOut]:
    """Your ratings of these answers, to show which thumb you pressed."""
    if not subject_ids:
        return []
    rows = await session.execute(
        select(AiFeedback).where(
            AiFeedback.feature == feature, AiFeedback.subject_id.in_(subject_ids), AiFeedback.user_id == user.id
        )
    )
    return [FeedbackOut(subject_id=r.subject_id, rating=r.rating, comment=r.comment) for r in rows.scalars()]


# ---- Settings → AI → Usage ------------------------------------------------------------------------------------------


class FeatureUsage(BaseModel):
    feature: str
    calls: int
    failed: int
    requests: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal | None  # None: only models without a known price
    avg_seconds: float


class DayUsage(BaseModel):
    day: date
    calls: int
    cost_usd: Decimal | None


class Ratings(BaseModel):
    feature: str
    prompt_version: str | None
    model: str | None
    up: int
    down: int


class Comment(BaseModel):
    feature: str
    rating: int
    comment: str
    by: str
    at: datetime
    prompt_version: str | None


class UsageOut(BaseModel):
    days: int
    since: date
    calls: int
    failed: int
    cost_usd: Decimal | None
    unpriced_calls: int  # calls with a model that has no known price (not in cost_usd)
    features: list[FeatureUsage]
    by_day: list[DayUsage]
    ratings: list[Ratings]
    comments: list[Comment]
    last_error: str | None


@router.get("/settings/ai/usage", response_model=UsageOut)
async def usage(
    days: int = Query(default=30, ge=1, le=365), _: CurrentUser = Admin, session: AsyncSession = Depends(get_session)
) -> UsageOut:
    since_at = datetime.now(UTC) - timedelta(days=days)
    window = AiCall.created_at >= since_at
    failed = func.sum(case((AiCall.ok.is_(False), 1), else_=0))
    rows = (
        await session.execute(
            select(
                AiCall.feature,
                func.count(),
                failed,
                func.sum(AiCall.requests),
                func.sum(AiCall.input_tokens),
                func.sum(AiCall.output_tokens),
                func.sum(AiCall.cost_usd),
                func.avg(AiCall.duration_ms),
            )
            .where(window)
            .group_by(AiCall.feature)
        )
    ).all()
    features = sorted(
        (
            FeatureUsage(
                feature=f,
                calls=n,
                failed=int(bad or 0),
                requests=int(req or 0),
                input_tokens=int(tin or 0),
                output_tokens=int(tout or 0),
                cost_usd=money,
                avg_seconds=round(float(ms or 0) / 1000, 1),
            )
            for f, n, bad, req, tin, tout, money, ms in rows
        ),
        key=lambda x: (-(x.cost_usd or 0), -x.calls),
    )
    day = func.date(AiCall.created_at)
    by_day = [
        DayUsage(day=d, calls=n, cost_usd=c)
        for d, n, c in (
            await session.execute(
                select(day, func.count(), func.sum(AiCall.cost_usd)).where(window).group_by(day).order_by(day)
            )
        ).all()
    ]
    unpriced = (
        await session.execute(select(func.count()).where(window, AiCall.cost_usd.is_(None), AiCall.requests > 0))
    ).scalar_one()
    last_error = (
        await session.execute(
            select(AiCall.error).where(window, AiCall.ok.is_(False)).order_by(AiCall.created_at.desc()).limit(1)
        )
    ).scalar_one_or_none()

    ratings = [
        Ratings(feature=f, prompt_version=v, model=m, up=int(up or 0), down=int(down or 0))
        for f, v, m, up, down in (
            await session.execute(
                select(
                    AiFeedback.feature,
                    AiFeedback.prompt_version,
                    AiFeedback.model,
                    func.sum(case((AiFeedback.rating > 0, 1), else_=0)),
                    func.sum(case((AiFeedback.rating < 0, 1), else_=0)),
                )
                .where(AiFeedback.updated_at >= since_at)
                .group_by(AiFeedback.feature, AiFeedback.prompt_version, AiFeedback.model)
                .order_by(AiFeedback.feature, AiFeedback.prompt_version.desc())
            )
        ).all()
    ]
    commented = list(
        (
            await session.execute(
                select(AiFeedback)
                .where(AiFeedback.updated_at >= since_at, AiFeedback.comment.is_not(None))
                .order_by(AiFeedback.updated_at.desc())
                .limit(30)
            )
        ).scalars()
    )
    names = await lookup.resolve(session, "user", [c.user_id for c in commented])
    total = [f.cost_usd for f in features if f.cost_usd is not None]
    return UsageOut(
        days=days,
        since=since_at.date(),
        calls=sum(f.calls for f in features),
        failed=sum(f.failed for f in features),
        cost_usd=sum(total, Decimal(0)) if total else None,
        unpriced_calls=unpriced,
        features=features,
        by_day=by_day,
        ratings=ratings,
        comments=[
            Comment(
                feature=c.feature,
                rating=c.rating,
                comment=c.comment or "",
                by=names.get(c.user_id, "?"),
                at=c.updated_at,
                prompt_version=c.prompt_version,
            )
            for c in commented
        ],
        last_error=last_error,
    )
