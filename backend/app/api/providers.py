"""AI providers API: presets, connection management, connectivity test, usage."""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.base import ChatMessage, LLMError
from app.ai.presets import PRESETS, get_preset
from app.ai.registry import build_provider, record_usage, usage_today
from app.db import AIProvider, get_session
from app.security import require_admin

router = APIRouter(prefix="/api/ai", tags=["ИИ-провайдеры"])


def _mask(key: Optional[str]) -> Optional[str]:
    if not key:
        return None
    return key[:4] + "…" + key[-4:] if len(key) > 10 else "••••"


def provider_dict(p: AIProvider, usage: Dict[int, dict]) -> Dict[str, Any]:
    preset = get_preset(p.preset)
    return {
        "id": p.id, "preset": p.preset, "preset_title": preset.title, "name": p.name, "base_url": p.base_url,
        "model": p.model, "extra": p.extra or {}, "enabled": p.enabled, "is_default": p.is_default,
        "has_key": bool(p.api_key), "key_preview": _mask(p.api_key), "requires_key": preset.requires_key,
        "free_quota": preset.free_quota, "geo": preset.geo, "usage_today": usage.get(p.id),
    }


@router.get("/presets")
def presets():
    return [p.to_dict() for p in PRESETS]


@router.get("/providers")
def list_providers(s: Session = Depends(get_session)):
    usage = usage_today()
    return [provider_dict(p, usage) for p in s.scalars(select(AIProvider).order_by(AIProvider.id))]


class ProviderIn(BaseModel):
    preset: str
    name: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    extra: Optional[Dict[str, Any]] = None
    enabled: bool = True
    is_default: bool = False


class ProviderPatch(BaseModel):
    name: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = None  # omitted → keep, "" → remove
    model: Optional[str] = None
    extra: Optional[Dict[str, Any]] = None
    enabled: Optional[bool] = None
    is_default: Optional[bool] = None


def _make_default(s: Session, provider_id: int) -> None:
    s.execute(update(AIProvider).values(is_default=False))
    s.execute(update(AIProvider).where(AIProvider.id == provider_id).values(is_default=True))


@router.post("/providers", status_code=201, dependencies=[Depends(require_admin)])
def create_provider(body: ProviderIn, s: Session = Depends(get_session)):
    preset = get_preset(body.preset)
    model = (body.model or preset.default_model).strip()
    base_url = (body.base_url or preset.base_url).strip()
    if not model:
        raise HTTPException(422, "Укажите модель")
    if not base_url.startswith(("http://", "https://")) or base_url in ("https://", "http://"):
        raise HTTPException(422, "Укажите адрес API (base URL)")
    if preset.requires_key and not body.api_key:
        raise HTTPException(422, f"Для {preset.title} нужен ключ: {preset.key_hint}")
    extra = {f.key: f.default for f in preset.extra_fields if f.default}
    extra.update({k: v for k, v in (body.extra or {}).items() if v not in (None, "")})
    missing = [f.title for f in preset.extra_fields if f.required and not extra.get(f.key)]
    if missing:
        raise HTTPException(422, f"Заполните: {', '.join(missing)}")
    row = AIProvider(preset=preset.id, name=(body.name or preset.title).strip(), base_url=base_url,
                     api_key=(body.api_key or "").strip() or None, model=model, extra=extra,
                     enabled=body.enabled, is_default=False)
    s.add(row)
    s.flush()
    has_default = s.scalars(select(AIProvider).where(AIProvider.is_default.is_(True))).first() is not None
    if body.is_default or not has_default:
        _make_default(s, row.id)
    s.commit()
    s.refresh(row)
    return provider_dict(row, usage_today())


@router.put("/providers/{provider_id}", dependencies=[Depends(require_admin)])
def update_provider(provider_id: int, body: ProviderPatch, s: Session = Depends(get_session)):
    row = s.get(AIProvider, provider_id)
    if row is None:
        raise HTTPException(404, "Провайдер не найден")
    data = body.model_dump(exclude_unset=True)
    if "api_key" in data:
        row.api_key = (data.pop("api_key") or "").strip() or None
    if data.pop("is_default", None):
        _make_default(s, provider_id)
    if "extra" in data:
        row.extra = {**(row.extra or {}), **(data.pop("extra") or {})}
    for key, value in data.items():
        if value is not None:
            setattr(row, key, value.strip() if isinstance(value, str) else value)
    s.commit()
    s.refresh(row)
    return provider_dict(row, usage_today())


@router.delete("/providers/{provider_id}", status_code=204, dependencies=[Depends(require_admin)])
def delete_provider(provider_id: int, s: Session = Depends(get_session)):
    row = s.get(AIProvider, provider_id)
    if row is None:
        raise HTTPException(404, "Провайдер не найден")
    was_default = row.is_default
    s.delete(row)
    s.flush()
    if was_default:
        other = s.scalars(select(AIProvider).where(AIProvider.enabled.is_(True)).order_by(AIProvider.id)).first()
        if other:
            other.is_default = True
    s.commit()


@router.post("/providers/{provider_id}/test", dependencies=[Depends(require_admin)])
def test_provider(provider_id: int, s: Session = Depends(get_session)):
    row = s.get(AIProvider, provider_id)
    if row is None:
        raise HTTPException(404, "Провайдер не найден")
    provider = build_provider(row)
    try:
        resp = provider.chat([ChatMessage("user", "Ответь одним словом по-русски: какого цвета небо днём?")],
                             max_tokens=400, temperature=0.1)
    except LLMError as exc:
        record_usage(row.id, None, error=True)
        return {"ok": False, "error": exc.message}
    except Exception as exc:
        record_usage(row.id, None, error=True)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    record_usage(row.id, resp)
    return {"ok": True, "latency_ms": resp.latency_ms, "model": resp.model, "answer": resp.text.strip()[:200],
            "tokens": resp.prompt_tokens + resp.completion_tokens}


@router.get("/providers/{provider_id}/models", dependencies=[Depends(require_admin)])
def provider_models(provider_id: int, s: Session = Depends(get_session)):
    row = s.get(AIProvider, provider_id)
    if row is None:
        raise HTTPException(404, "Провайдер не найден")
    try:
        models = build_provider(row).list_models()
    except LLMError as exc:
        raise HTTPException(502, exc.message) from None
    except Exception as exc:
        raise HTTPException(502, f"{type(exc).__name__}: {exc}") from None
    preset = get_preset(row.preset)
    if row.preset in ("openrouter", "kilo"):
        free = [m for m in models if m.endswith(":free") or m.endswith("/free")]
        models = free or models
    return {"models": models or preset.models}
