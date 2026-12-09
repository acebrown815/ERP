"""Calls to the AI service chosen under Settings → AI: Anthropic (Claude) or OpenAI.

Everything that calls a model goes through complete_json (one request, a JSON answer) or run_tools (a model that
looks things up with tools before it answers, for Ask the ERP), so tests replace those two functions. Both record
each use in the usage log (AiCall): the feature, model, tokens and an estimated cost.
"""

import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import anthropic
import openai
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PreconditionFailed, ValidationFailed, field_error
from app.modules.ai.models import PROVIDERS, AiCall, AiSettings
from app.modules.audit import api as audit

log = structlog.get_logger()

DEFAULT_MODELS = {"anthropic": "claude-opus-5-5", "openai": "gpt-4.1"}
# Claude models that take `output_config.effort`, and those whose refusals the API can retry on another model.
EFFORT_MODELS = ("claude-opus-5", "claude-sonnet-5", "claude-haiku-5", "claude-fable-5", "claude-mythos-5")
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}
TIMEOUT_SECONDS = 120.0


# USD per million tokens (input, output), as published by each provider (Anthropic's as of November 2026). A model
# not listed has no estimated cost; a dated or "-latest" name is priced by the longest listed prefix.
PRICES: dict[str, tuple[Decimal, Decimal]] = {
    "claude-fable-5-2": (Decimal(8), Decimal(40)),
    "claude-mythos-5-2": (Decimal(8), Decimal(40)),
    "claude-fable-5-1": (Decimal(10), Decimal(50)),
    "claude-mythos-5-1": (Decimal(10), Decimal(50)),
    "claude-fable-5": (Decimal(10), Decimal(50)),
    "claude-opus-5-5": (Decimal(4), Decimal(20)),
    "claude-opus-5": (Decimal(5), Decimal(25)),
    "claude-opus-4": (Decimal(5), Decimal(25)),
    "claude-sonnet-5-5": (Decimal(2), Decimal(10)),
    "claude-sonnet-5": (Decimal(2), Decimal(10)),
    "claude-sonnet-4-6": (Decimal(3), Decimal(15)),
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),
    "claude-haiku-4-5": (Decimal(1), Decimal(5)),
    "gpt-4.1-nano": (Decimal("0.10"), Decimal("0.40")),
    "gpt-4.1-mini": (Decimal("0.40"), Decimal("1.60")),
    "gpt-4.1": (Decimal(2), Decimal(8)),
}
MILLION = Decimal(1_000_000)


def cost(model: str, input_tokens: int, output_tokens: int) -> Decimal | None:
    """The estimated price of a request in USD, or None for a model without a known price."""
    key = max((k for k in PRICES if model.startswith(k)), key=len, default=None)
    if key is None:
        return None
    pin, pout = PRICES[key]
    return ((pin * input_tokens + pout * output_tokens) / MILLION).quantize(Decimal("0.000001"))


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


@dataclass
class Usage:
    """What one use of the service took, added up over its requests."""

    model: str
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, model: str, input_tokens: int | None, output_tokens: int | None) -> None:
        self.model = model or self.model
        self.requests += 1
        self.input_tokens += input_tokens or 0
        self.output_tokens += output_tokens or 0


async def _record(
    cfg: AiConfig,
    usage: Usage,
    *,
    feature: str,
    prompt_version: str | None,
    user_id: uuid.UUID | None,
    started: float,
    error: str | None,
) -> None:
    """Adds the use to the log, in its own transaction: a failed request is logged too, and logging never breaks the
    feature that called the AI."""
    from app.core.db import SessionLocal

    try:
        async with SessionLocal() as session:
            session.add(
                AiCall(
                    feature=feature[:40],
                    prompt_version=prompt_version,
                    provider=cfg.provider,
                    model=(usage.model or cfg.model)[:100],
                    requests=max(usage.requests, 1),
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cost_usd=cost(usage.model or cfg.model, usage.input_tokens, usage.output_tokens),
                    duration_ms=int((time.monotonic() - started) * 1000),
                    ok=error is None,
                    error=error[:300] if error else None,
                    user_id=user_id,
                )
            )
            await session.commit()
    except Exception:
        log.warning("ai.usage_not_recorded", feature=feature, exc_info=True)


async def complete_json(
    cfg: AiConfig,
    *,
    system: str,
    user: str,
    schema: dict[str, Any],
    max_tokens: int,
    effort: str = "low",
    feature: str = "other",
    prompt_version: str | None = None,
    user_id: uuid.UUID | None = None,
) -> Any:
    """One request; the answer as JSON matching `schema`. Raises AiUnavailable. `effort` (Claude): how much the model
    thinks first; "low" for extraction, "medium" for analysis. `feature` and `prompt_version` go to the usage log."""
    usage = Usage(cfg.model)
    started = time.monotonic()
    error: str | None = None
    try:
        if cfg.provider == "anthropic":
            request = _anthropic(
                cfg, system=system, user=user, schema=schema, max_tokens=max_tokens, effort=effort, usage=usage
            )
        else:
            request = _openai(cfg, system=system, user=user, schema=schema, max_tokens=max_tokens, usage=usage)
        return await _guarded(cfg, request)
    except AiUnavailable as e:
        error = str(e)
        raise
    finally:
        await _record(
            cfg, usage, feature=feature, prompt_version=prompt_version, user_id=user_id, started=started, error=error
        )


async def _guarded(cfg: AiConfig, request: Awaitable[Any]) -> Any:
    """Awaits the provider call; its failures become AiUnavailable with a reason an admin can act on."""
    try:
        return await request
    except AiUnavailable:
        raise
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
    cfg: AiConfig, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, effort: str, usage: Usage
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
    usage.add(response.model, *_anthropic_tokens(response))
    if response.stop_reason == "refusal":
        raise AiUnavailable("The AI service declined this request")
    if response.stop_reason == "max_tokens":
        raise AiUnavailable("The AI service's answer was cut off")
    text = next((b.text for b in response.content if b.type == "text"), "")
    return json.loads(text)


def _anthropic_tokens(response: Any) -> tuple[int, int]:
    u = response.usage
    read = (getattr(u, "cache_read_input_tokens", None) or 0) + (getattr(u, "cache_creation_input_tokens", None) or 0)
    return (u.input_tokens or 0) + read, u.output_tokens or 0


def _openai_tokens(response: Any) -> tuple[int, int]:
    u = response.usage
    return (u.prompt_tokens or 0, u.completion_tokens or 0) if u else (0, 0)


async def _openai(
    cfg: AiConfig, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, usage: Usage
) -> Any:
    client = openai.AsyncOpenAI(api_key=cfg.api_key, timeout=TIMEOUT_SECONDS, max_retries=2)
    response = await client.chat.completions.create(
        model=cfg.model,
        max_completion_tokens=max_tokens,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format={"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": True}},
    )
    usage.add(response.model, *_openai_tokens(response))
    choice = response.choices[0]
    if choice.finish_reason == "length":
        raise AiUnavailable("The AI service's answer was cut off")
    if getattr(choice.message, "refusal", None):
        raise AiUnavailable("The AI service declined this request")
    return json.loads(choice.message.content or "")


# ---- a model with tools ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Tool:
    """One thing the model may look up: its name, what it does (the model reads this to choose), and its arguments as
    a JSON schema."""

    name: str
    description: str
    schema: dict[str, Any]


@dataclass
class ToolRun:
    answer: str
    model: str
    calls: list[dict[str, Any]] = field(default_factory=list)  # [{tool, args, ok}], in the order they ran


ToolCall = Callable[[str, dict[str, Any]], Awaitable[str]]
LAST_ROUND = "That was the last lookup this question allows. Answer now, from what you have found."


async def run_tools(
    cfg: AiConfig,
    *,
    system: str,
    user: str,
    tools: list[Tool],
    call: ToolCall,
    max_rounds: int = 6,
    max_tokens: int = 8000,
    effort: str = "medium",
    feature: str = "other",
    prompt_version: str | None = None,
    user_id: uuid.UUID | None = None,
) -> ToolRun:
    """Asks the model, runs the tools it calls (`call(name, args)` answers each with text; an exception becomes an
    error it reads), and asks again until it answers in text: at most `max_rounds` rounds of lookups. Raises
    AiUnavailable."""
    usage = Usage(cfg.model)
    started = time.monotonic()
    error: str | None = None
    try:
        run = _anthropic_tools if cfg.provider == "anthropic" else _openai_tools
        result: ToolRun = await _guarded(
            cfg, run(cfg, system, user, tools, call, max_rounds, max_tokens, effort, usage)
        )
        return result
    except AiUnavailable as e:
        error = str(e)
        raise
    finally:
        await _record(
            cfg, usage, feature=feature, prompt_version=prompt_version, user_id=user_id, started=started, error=error
        )


async def _run_tool(call: ToolCall, name: str, args: Any, calls: list[dict[str, Any]]) -> tuple[str, bool]:
    if not isinstance(args, dict):
        args = {}
    try:
        text = await call(name, args)
        calls.append({"tool": name, "args": args, "ok": True})
        return text, True
    except Exception as e:  # the model reads what went wrong and can try another way
        log.info("ai.tool_failed", tool=name, error=str(e)[:200])
        calls.append({"tool": name, "args": args, "ok": False})
        return f"Error: {str(e)[:500] or type(e).__name__}", False


async def _anthropic_tools(
    cfg: AiConfig,
    system: str,
    user: str,
    tools: list[Tool],
    call: ToolCall,
    max_rounds: int,
    max_tokens: int,
    effort: str,
    usage: Usage,
) -> ToolRun:
    client = anthropic.AsyncAnthropic(api_key=cfg.api_key, timeout=TIMEOUT_SECONDS, max_retries=2)
    specs = [{"name": t.name, "description": t.description, "input_schema": t.schema} for t in tools]
    messages: list[dict[str, Any]] = [{"role": "user", "content": user}]
    calls: list[dict[str, Any]] = []
    for round_no in range(max_rounds + 1):
        request: dict[str, Any] = {
            "model": cfg.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
            "tools": specs,
            # After the last round of lookups the model must answer from what it has.
            "tool_choice": {"type": "none"} if round_no == max_rounds else {"type": "auto"},
        }
        if cfg.model.startswith(EFFORT_MODELS):
            request["output_config"] = {"effort": effort}
        if cfg.model in FALLBACK_MODELS:
            response = await client.beta.messages.create(
                **request, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
            )
        else:
            response = await client.messages.create(**request)
        usage.add(response.model, *_anthropic_tokens(response))
        if response.stop_reason == "refusal":
            raise AiUnavailable("The AI service declined this request")
        if response.stop_reason == "max_tokens":
            raise AiUnavailable("The AI service's answer was cut off")
        messages.append({"role": "assistant", "content": response.content})
        if response.stop_reason == "pause_turn":
            continue
        uses = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason != "tool_use" or not uses:
            text = "\n\n".join(b.text for b in response.content if b.type == "text").strip()
            return ToolRun(text, usage.model, calls)
        results: list[dict[str, Any]] = []
        for b in uses:  # all of a turn's results go back in one message
            text, ok = await _run_tool(call, b.name, b.input, calls)
            results.append({"type": "tool_result", "tool_use_id": b.id, "content": text, "is_error": not ok})
        if round_no + 1 == max_rounds:
            results.append({"type": "text", "text": LAST_ROUND})
        messages.append({"role": "user", "content": results})
    raise AiUnavailable("The AI service didn't finish its answer")


async def _openai_tools(
    cfg: AiConfig,
    system: str,
    user: str,
    tools: list[Tool],
    call: ToolCall,
    max_rounds: int,
    max_tokens: int,
    effort: str,
    usage: Usage,
) -> ToolRun:
    client = openai.AsyncOpenAI(api_key=cfg.api_key, timeout=TIMEOUT_SECONDS, max_retries=2)
    specs: list[Any] = [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.schema}}
        for t in tools
    ]
    messages: list[Any] = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    calls: list[dict[str, Any]] = []
    for round_no in range(max_rounds + 1):
        response = await client.chat.completions.create(
            model=cfg.model,
            max_completion_tokens=max_tokens,
            messages=messages,
            tools=specs,
            tool_choice="none" if round_no == max_rounds else "auto",
            stream=False,
        )
        usage.add(response.model, *_openai_tokens(response))
        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise AiUnavailable("The AI service's answer was cut off")
        if getattr(choice.message, "refusal", None):
            raise AiUnavailable("The AI service declined this request")
        uses = choice.message.tool_calls or []
        if not uses:
            return ToolRun((choice.message.content or "").strip(), usage.model, calls)
        messages.append(choice.message.model_dump(exclude_none=True))
        for u in uses:
            fn = getattr(u, "function", None)  # only function tools are offered
            try:
                args = json.loads(fn.arguments or "{}") if fn else {}
            except json.JSONDecodeError:
                args = {}
            text, _ok = await _run_tool(call, fn.name if fn else "", args, calls)
            messages.append({"role": "tool", "tool_call_id": u.id, "content": text})
        if round_no + 1 == max_rounds:
            messages.append({"role": "user", "content": LAST_ROUND})
    raise AiUnavailable("The AI service didn't finish its answer")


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
PLAN_PROMPT_VERSION = "1"


async def extract_plan_items(cfg: AiConfig, plan_html: str) -> list[str]:
    """The tasks a weekly plan (the editor's HTML) commits to, in order. Raises AiUnavailable."""
    answer = await complete_json(
        cfg,
        system=PLAN_SYSTEM,
        user=f"The plan, as HTML from a rich-text editor:\n\n{plan_html}",
        schema=PLAN_SCHEMA,
        max_tokens=8000,
        feature="plan_items",
        prompt_version=PLAN_PROMPT_VERSION,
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
