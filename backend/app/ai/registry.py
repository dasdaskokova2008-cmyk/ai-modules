"""DB-backed provider registry: configuration, default selection, throttling, usage accounting."""
from __future__ import annotations

import datetime as dt
import os
import threading
from typing import Dict, List, Optional, Tuple

from sqlalchemy import select

from app.config import settings
from app.db import AIProvider, AIUsage, session_scope

from .base import ChatMessage, LLMError, LLMProvider, LLMResponse, ProviderConfig, RateLimiter
from .presets import PRESETS, get_preset
from .providers import GigaChatProvider, OpenAICompatibleProvider

_limiters: Dict[Tuple[int, str], RateLimiter] = {}
_lock = threading.Lock()


def _limiter(row: AIProvider) -> RateLimiter:
    preset = get_preset(row.preset)
    key = (row.id, row.model)
    with _lock:
        if key not in _limiters:
            rpm = preset.rpm
            if row.preset in {"ovh", "kilo"} and row.api_key:
                rpm = None  # keyed access has much higher limits
            _limiters[key] = RateLimiter(rpm, preset.concurrency)
        return _limiters[key]


def _config(row: AIProvider) -> ProviderConfig:
    extra = dict(row.extra or {})
    preset = get_preset(row.preset)
    extra.setdefault("json_mode", preset.json_mode)
    return ProviderConfig(
        id=row.id, preset=row.preset, name=row.name, base_url=row.base_url, model=row.model,
        api_key=row.api_key or None, extra=extra,
    )


def build_provider(row: AIProvider) -> LLMProvider:
    preset = get_preset(row.preset)
    cls = GigaChatProvider if preset.kind == "gigachat" else OpenAICompatibleProvider
    return cls(_config(row), _limiter(row), timeout=settings.llm_timeout_s)


def list_providers() -> List[AIProvider]:
    with session_scope() as s:
        return list(s.scalars(select(AIProvider).order_by(AIProvider.id)))


def get_provider_row(provider_id: Optional[int]) -> AIProvider:
    with session_scope() as s:
        if provider_id is not None:
            row = s.get(AIProvider, provider_id)
            if row is None:
                raise LLMError(f"ИИ-провайдер #{provider_id} не найден")
            if not row.enabled:
                raise LLMError(f"ИИ-провайдер «{row.name}» отключён")
            return row
        row = s.scalars(select(AIProvider).where(AIProvider.enabled.is_(True), AIProvider.is_default.is_(True))).first()
        if row is None:
            row = s.scalars(select(AIProvider).where(AIProvider.enabled.is_(True)).order_by(AIProvider.id)).first()
        if row is None:
            raise LLMError("Не подключён ни один ИИ-провайдер — добавьте его на странице «ИИ-провайдеры»")
        return row


def provider_label(provider_id: Optional[int]) -> Optional[str]:
    try:
        row = get_provider_row(provider_id)
    except LLMError:
        return None
    return f"{row.name} / {row.model}"


def record_usage(provider_id: Optional[int], resp: Optional[LLMResponse], error: bool = False) -> None:
    if provider_id is None:
        return
    day = dt.date.today().isoformat()
    with session_scope() as s:
        row = s.scalars(select(AIUsage).where(AIUsage.provider_id == provider_id, AIUsage.day == day)).first()
        if row is None:
            row = AIUsage(provider_id=provider_id, day=day, requests=0, errors=0, prompt_tokens=0, completion_tokens=0)
            s.add(row)
        row.requests += 1
        if error:
            row.errors += 1
        if resp is not None:
            row.prompt_tokens += resp.prompt_tokens
            row.completion_tokens += resp.completion_tokens


def usage_today() -> Dict[int, dict]:
    day = dt.date.today().isoformat()
    with session_scope() as s:
        rows = s.scalars(select(AIUsage).where(AIUsage.day == day)).all()
        return {
            r.provider_id: {"requests": r.requests, "errors": r.errors, "prompt_tokens": r.prompt_tokens,
                            "completion_tokens": r.completion_tokens}
            for r in rows
        }


def chat(
    messages: List[ChatMessage], provider_id: Optional[int] = None, *, json_mode: bool = False,
    temperature: float = 0.2, max_tokens: int = 4096,
) -> Tuple[LLMResponse, AIProvider]:
    row = get_provider_row(provider_id)
    provider = build_provider(row)
    try:
        resp = provider.chat(messages, json_mode=json_mode, temperature=temperature, max_tokens=max_tokens)
    except LLMError:
        record_usage(row.id, None, error=True)
        raise
    except Exception as exc:  # unexpected transport errors
        record_usage(row.id, None, error=True)
        raise LLMError(f"{row.name}: {type(exc).__name__}: {exc}")
    record_usage(row.id, resp)
    return resp, row


# --------------------------------------------------------------------------------------------
# Seeding
# --------------------------------------------------------------------------------------------


def seed_providers() -> None:
    """Create providers from env keys and (optionally) the keyless presets on first start."""
    with session_scope() as s:
        existing = {r.preset for r in s.scalars(select(AIProvider))}
        created_default = s.scalars(select(AIProvider).where(AIProvider.is_default.is_(True))).first() is not None
        to_create: List[AIProvider] = []
        for preset in PRESETS:
            if preset.id in existing or preset.id == "custom":
                continue
            env_value = os.getenv(preset.env_key) if preset.env_key else None
            extra = {f.key: f.default for f in preset.extra_fields if f.default}
            base_url = preset.base_url
            api_key = None
            if preset.id == "ollama":
                if not env_value:
                    continue
                base_url = env_value.rstrip("/") + ("" if env_value.rstrip("/").endswith("/v1") else "/v1")
            elif preset.id == "cloudflare":
                account = os.getenv("CLOUDFLARE_ACCOUNT_ID")
                if not (env_value and account):
                    continue
                api_key, extra["account_id"] = env_value, account
            elif env_value:
                api_key = env_value
            elif preset.requires_key or not settings.seed_keyless_providers:
                continue
            to_create.append(AIProvider(
                preset=preset.id, name=preset.title, base_url=base_url, api_key=api_key,
                model=os.getenv(f"{preset.id.upper()}_MODEL", preset.default_model), extra=extra, enabled=True,
            ))
        # default: first keyed provider, else OVHcloud (non-reasoning model, most reliable in our live tests),
        # then Kilo (200 req/h, but free reasoning models are slow and sometimes fail on long answers)
        order = ["gigachat", "openrouter", "zai", "cloudflare", "ollama", "ovh", "kilo"]
        to_create.sort(key=lambda r: order.index(r.preset) if r.preset in order else 99)
        if to_create and not created_default:
            to_create[0].is_default = True
        for row in to_create:
            s.add(row)
