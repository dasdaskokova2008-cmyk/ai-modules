"""High-level helpers used by AI engines: prompt templates, JSON answers with validation/repair."""
from __future__ import annotations

import json
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, List, Optional, Tuple, Type

from pydantic import BaseModel, ValidationError

from app.modules.base import ModuleError, RunContext

from . import registry
from .base import ChatMessage, LLMError, LLMResponse

PROMPTS_DIR = Path(__file__).with_name("prompts")

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
_FENCE_RE = re.compile(r"```(?:[a-zA-Z0-9_+\-]*)?\s*\n(.*?)```", re.S)


@lru_cache(maxsize=32)
def _template(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def render(name: str, **values: Any) -> str:
    text = _template(name)
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", str(value if value is not None else ""))
    return text


def strip_reasoning(text: str) -> str:
    return _THINK_RE.sub("", text or "").strip()


def extract_json(text: str) -> Any:
    text = strip_reasoning(text)
    candidates = [m.group(1) for m in _FENCE_RE.finditer(text)] + [text]
    decoder = json.JSONDecoder()
    for cand in candidates:
        cand = cand.strip()
        for i, ch in enumerate(cand):
            if ch in "{[":
                try:
                    obj, _ = decoder.raw_decode(cand[i:])
                    return obj
                except json.JSONDecodeError:
                    continue
    raise ValueError("в ответе не найден JSON")


def extract_json_objects(text: str) -> List[dict]:
    """All JSON objects that can be decoded from the text, scanning left to right without overlaps.

    Used to salvage partially broken answers (e.g. a model put an expression inside one array item)."""
    text = strip_reasoning(text)
    decoder = json.JSONDecoder()
    out: List[dict] = []
    i = 0
    while i < len(text):
        if text[i] == "{":
            try:
                obj, end = decoder.raw_decode(text[i:])
            except json.JSONDecodeError:
                i += 1
                continue
            if isinstance(obj, dict):
                out.append(obj)
            i += end
            continue
        i += 1
    return out


def extract_code(text: str) -> str:
    text = strip_reasoning(text)
    blocks = [m.group(1) for m in _FENCE_RE.finditer(text)]
    if blocks:
        return max(blocks, key=len).strip("\n")
    return text.strip()


def _call(ctx: RunContext, messages: List[ChatMessage], *, json_mode: bool, max_tokens: int, temperature: float) -> LLMResponse:
    for attempt in range(2):
        try:
            resp, row = registry.chat(messages, ctx.provider_id, json_mode=json_mode, temperature=temperature,
                                      max_tokens=max_tokens)
            break
        except LLMError as exc:
            if exc.retryable and attempt == 0 and not ctx.is_cancelled():
                ctx.log(f"Временная ошибка ИИ ({exc.message[:120]}) — повторяю запрос", "warning")
                time.sleep(2)
                continue
            raise ModuleError(f"Ошибка ИИ: {exc.message}") from None
    ctx.llm_usage.append({
        "provider": f"{row.name} / {row.model}", "provider_id": row.id, "latency_ms": resp.latency_ms,
        "prompt_tokens": resp.prompt_tokens, "completion_tokens": resp.completion_tokens,
    })
    ctx.log(
        f"ИИ {row.name} ({resp.model}): ответ за {resp.latency_ms / 1000:.1f} с, "
        f"токены {resp.prompt_tokens}+{resp.completion_tokens}"
    )
    return resp


def ask_json(
    ctx: RunContext, system: str, user: str, model: Optional[Type[BaseModel]] = None, *,
    max_tokens: int = 4096, temperature: float = 0.2, retries: int = 1,
) -> Tuple[Any, LLMResponse]:
    messages = [ChatMessage("system", system), ChatMessage("user", user)]
    last_error = ""
    for attempt in range(retries + 1):
        resp = _call(ctx, messages, json_mode=True, max_tokens=max_tokens, temperature=temperature)
        try:
            data = extract_json(resp.text)
            if model is not None:
                data = model.model_validate(data)
            return data, resp
        except (ValueError, ValidationError) as exc:
            last_error = str(exc)[:500]
            ctx.log(f"Ответ ИИ не соответствует формату (попытка {attempt + 1}): {last_error[:200]}", "warning")
            messages += [
                ChatMessage("assistant", resp.text[:6000]),
                ChatMessage("user", f"The answer is not valid JSON for the required schema: {last_error}. "
                                    "Reply again with ONLY the JSON object, no comments."),
            ]
    raise ModuleError(f"ИИ вернул ответ в неверном формате: {last_error[:300]}")


def ask_text(ctx: RunContext, system: str, user: str, *, max_tokens: int = 4096, temperature: float = 0.2,
             json_mode: bool = False) -> Tuple[str, LLMResponse]:
    resp = _call(ctx, [ChatMessage("system", system), ChatMessage("user", user)], json_mode=json_mode,
                 max_tokens=max_tokens, temperature=temperature)
    return resp.text, resp


def ai_availability(ctx: RunContext) -> Tuple[bool, str]:
    try:
        registry.get_provider_row(ctx.provider_id)
    except LLMError as exc:
        return False, exc.message
    return True, ""
