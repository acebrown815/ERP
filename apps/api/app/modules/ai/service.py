"""Calls to the AI service chosen under Settings → AI: Anthropic (Claude) or OpenAI.

One job for now: turning a weekly report's plan into the separate tasks it commits to (extract_plan_items).
Everything that calls a model goes through complete_json, so tests replace that one function.
"""

import json
import uuid
from dataclasses import dataclass
from typing import Any

import anthropic
import openai
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PreconditionFailed, ValidationFailed, field_error
from app.modules.ai.models import PROVIDERS, AiSettings
from app.modules.audit import api as audit

log = structlog.get_logger()

DEFAULT_MODELS = {"anthropic": "claude-opus-5-5", "openai": "gpt-4.1"}
# Claude models that take `output_config.effort`, and those whose refusals the API can retry on another model.
EFFORT_MODELS = ("claude-opus-5", "claude-sonnet-5", "claude-haiku-5", "claude-fable-5", "claude-mythos-5")
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}
TIMEOUT_SECONDS = 120.0


class AiUnavailable(Exception):
    """The AI service couldn't answer (no key, refused key, network, refusal). The message is shown to admins."""


@dataclass(frozen=True)
class AiConfig:
    provider: str
    api_key: str
    model: str


# ---- settings ------------------------------------------------------------------------------------------------------


async def settings_row(session: AsyncSession) -> AiSettings | None:
    return (await session.execute(select(AiSettings))).scalars().first()


async def config(session: AsyncSession) -> AiConfig | None:
    """The AI service to use, or None when none is set up (features then work without AI)."""
    row = await settings_row(session)
    if row is None or not row.api_key:
        return None
    return AiConfig(row.provider, row.api_key, row.model or DEFAULT_MODELS[row.provider])


async def save(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    version: int | None,
    provider: str,
    api_key: str | None,
    model: str | None,
) -> AiSettings:
    """`api_key` None keeps the saved key; "" removes it."""
    if provider not in PROVIDERS:
        raise ValidationFailed("Unknown provider", errors=[field_error("provider", "Choose Anthropic or OpenAI")])
    row = await settings_row(session)
    if row is None:
        row = AiSettings(provider=provider, created_by=actor_id)
        session.add(row)
    elif version is not None and row.version != version:
        raise PreconditionFailed()
    else:
        row.version += 1
    if row.provider != provider and api_key is None:
        api_key = ""  # a key belongs to one provider
    row.provider, row.model, row.updated_by = provider, (model or "").strip() or None, actor_id
    if api_key is not None:
        row.api_key = api_key.strip() or None
    await session.flush()
    await audit.record(
        session,
        actor_id=actor_id,
        action="update",
        entity_type="ai_settings",
        entity_id=row.id,
        after={"provider": provider, "model": row.model, "api_key": "changed" if api_key is not None else "kept"},
    )
    return row


# ---- calling a model -------------------------------------------------------------------------------------------------


async def complete_json(
    cfg: AiConfig, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, effort: str = "low"
) -> Any:
    """One request; the answer as JSON matching `schema`. Raises AiUnavailable. `effort` (Claude): how much the model
    thinks first; "low" for extraction, "medium" for analysis."""
    try:
        if cfg.provider == "anthropic":
            return await _anthropic(cfg, system=system, user=user, schema=schema, max_tokens=max_tokens, effort=effort)
        return await _openai(cfg, system=system, user=user, schema=schema, max_tokens=max_tokens)
    except (anthropic.AuthenticationError, openai.AuthenticationError) as e:
        raise AiUnavailable(f"The API key was refused: {_reason(e)}") from e
    except (anthropic.PermissionDeniedError, openai.PermissionDeniedError) as e:
        raise AiUnavailable(f"The API key may not use this model: {_reason(e)}") from e
    except (anthropic.NotFoundError, openai.NotFoundError) as e:
        raise AiUnavailable(f"Unknown model '{cfg.model}'") from e
    except (anthropic.RateLimitError, openai.RateLimitError) as e:
        raise AiUnavailable("The AI service is busy (rate limit): try again in a minute") from e
    except (anthropic.APIStatusError, openai.APIStatusError) as e:
        raise AiUnavailable(f"The AI service answered {e.status_code}: {_reason(e)}") from e
    except (anthropic.APIConnectionError, openai.APIConnectionError) as e:
        raise AiUnavailable("The AI service could not be reached") from e
    except json.JSONDecodeError as e:
        raise AiUnavailable("The AI service's answer wasn't readable") from e


def _reason(e: Exception) -> str:
    """The provider's own explanation (e.g. "The OpenAI account ... has been deactivated"), shortened."""
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        inner = body.get("error") if isinstance(body.get("error"), dict) else body
        message = inner.get("message") if isinstance(inner, dict) else None
        if message:
            return str(message).split(". If you")[0].strip()[:300]
    return (getattr(e, "message", None) or str(e))[:300]


async def _anthropic(
    cfg: AiConfig, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, effort: str
) -> Any:
    client = anthropic.AsyncAnthropic(api_key=cfg.api_key, timeout=TIMEOUT_SECONDS, max_retries=2)
    output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": schema}}
    if cfg.model.startswith(EFFORT_MODELS):
        output_config["effort"] = effort
    request: dict[str, Any] = {
        "model": cfg.model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
        "output_config": output_config,
    }
    if cfg.model in FALLBACK_MODELS:
        # A request the model declines is answered by another model in the same call, instead of failing.
        response = await client.beta.messages.create(
            **request, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
        )
    else:
        response = await client.messages.create(**request)
    if response.stop_reason == "refusal":
        raise AiUnavailable("The AI service declined this request")
    if response.stop_reason == "max_tokens":
        raise AiUnavailable("The AI service's answer was cut off")
    text = next((b.text for b in response.content if b.type == "text"), "")
    return json.loads(text)


async def _openai(cfg: AiConfig, *, system: str, user: str, schema: dict[str, Any], max_tokens: int) -> Any:
    client = openai.AsyncOpenAI(api_key=cfg.api_key, timeout=TIMEOUT_SECONDS, max_retries=2)
    response = await client.chat.completions.create(
        model=cfg.model,
        max_completion_tokens=max_tokens,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}},
    )
    choice = response.choices[0]
    if choice.finish_reason == "length":
        raise AiUnavailable("The AI service's answer was cut off")
    if getattr(choice.message, "refusal", None):
        raise AiUnavailable("The AI service declined this request")
    return json.loads(choice.message.content or "")


# ---- weekly plans ----------------------------------------------------------------------------------------------------

PLAN_SYSTEM = """You read one person's weekly work plan and list the items it commits to, so that next week they can \
mark each one as done, partly done or not done. Their marks are shown next to the lines they wrote, so each item is \
one line of the plan as written.

Rules:
- One item per line or bullet that commits to work. Never split a line into several items, even when it lists \
several tasks ("Fri: Launch, deliver user guide, update Georgia & submit Milestone 7." is one item), and never merge \
lines.
- Copy the line word for word, including a day or label in front of it ("Fri: ..."). Don't reword, shorten or \
correct it.
- Headings, section titles, dates, greetings and labels are not items. Use a heading only as context for the lines \
under it: start such an item with a short prefix naming the project, client, account or person, then the line, e.g. \
"Calisen, EMH-142: Fri: Deliver a stable MI Triage Dashboard for the EDF demo". A heading that is itself a \
commitment with nothing under it ("3. Upwork Bid - 500 connects") is an item.
- Drop exact duplicates.
- Plain text, no markdown or HTML, at most 250 characters per item, in the plan's language.
- Return an empty list when the plan contains no tasks."""

PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {"type": "string"}}},
    "required": ["items"],
    "additionalProperties": False,
}
MAX_ITEMS = 60


async def extract_plan_items(cfg: AiConfig, plan_html: str) -> list[str]:
    """The tasks a weekly plan (the editor's HTML) commits to, in order. Raises AiUnavailable."""
    answer = await complete_json(
        cfg,
        system=PLAN_SYSTEM,
        user=f"The plan, as HTML from a rich-text editor:\n\n{plan_html}",
        schema=PLAN_SCHEMA,
        max_tokens=8000,
    )
    items = answer.get("items") if isinstance(answer, dict) else None
    if not isinstance(items, list):
        raise AiUnavailable("The AI service's answer wasn't a list of tasks")
    out: list[str] = []
    for item in items:
        text = " ".join(str(item).split())[:250]
        if text and text not in out:
            out.append(text)
    log.info("ai.plan_items", provider=cfg.provider, model=cfg.model, items=len(out))
    return out[:MAX_ITEMS]
