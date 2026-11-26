"""Concrete providers: OpenAI-compatible HTTP API and Sber GigaChat (OAuth)."""
from __future__ import annotations

import base64
import threading
import time
import uuid
from typing import Dict, List, Optional

import httpx

from .base import ChatMessage, LLMError, LLMProvider, LLMResponse

RETRY_STATUSES = {408, 409, 425, 429, 500, 502, 503, 504}


def _error_text(resp: httpx.Response) -> str:
    try:
        data = resp.json()
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            return str(err.get("message") or err)
        if err:
            return str(err)
        return str(data.get("message") or data)[:300]
    except Exception:
        return resp.text[:300]


def _post_with_retries(client: httpx.Client, url: str, *, headers: Dict, json: Dict, retries: int = 2) -> httpx.Response:
    delay = 2.0
    for attempt in range(retries + 1):
        try:
            resp = client.post(url, headers=headers, json=json)
        except httpx.TimeoutException:
            if attempt == retries:
                raise LLMError("Превышено время ожидания ответа от ИИ", retryable=True)
            time.sleep(delay)
            delay *= 2
            continue
        except httpx.HTTPError as exc:
            raise LLMError(f"Сетевая ошибка при обращении к ИИ: {exc}", retryable=True)
        if resp.status_code in RETRY_STATUSES and attempt < retries:
            retry_after = resp.headers.get("retry-after")
            try:
                wait = min(20.0, float(retry_after)) if retry_after else delay
            except ValueError:
                wait = delay
            time.sleep(wait)
            delay *= 2
            continue
        return resp
    return resp  # pragma: no cover


class OpenAICompatibleProvider(LLMProvider):
    """Any `/chat/completions` endpoint: OpenRouter, Z.ai, OVHcloud, Kilo, Cloudflare, Ollama, …"""

    def _base_url(self) -> str:
        url = self.config.base_url.rstrip("/")
        for key, value in (self.config.extra or {}).items():
            url = url.replace("{" + key + "}", str(value))
        return url

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        if self.config.preset == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/angelo_jack/ai-modules"
            headers["X-Title"] = "AI Modules Flowchart Trainer"
        return headers

    def _chat(self, messages: List[ChatMessage], *, temperature: float, max_tokens: int, json_mode: bool) -> LLMResponse:
        payload: Dict = {
            "model": self.config.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode and (self.config.extra or {}).get("json_mode", True):
            payload["response_format"] = {"type": "json_object"}
        if self.config.preset in ("openrouter", "kilo"):
            payload["reasoning"] = {"effort": "low"}  # OpenRouter-style hint; ignored by models without reasoning
        url = f"{self._base_url()}/chat/completions"
        with httpx.Client(timeout=self.timeout) as client:
            for attempt in range(2):
                resp = _post_with_retries(client, url, headers=self._headers(), json=payload)
                if resp.status_code == 400 and "response_format" in payload:
                    payload.pop("response_format")  # some backends do not support JSON mode — retry without it
                    resp = _post_with_retries(client, url, headers=self._headers(), json=payload)
                if resp.status_code >= 400:
                    raise LLMError(
                        f"{self.config.name}: HTTP {resp.status_code} — {_error_text(resp)}",
                        status=resp.status_code, retryable=resp.status_code in RETRY_STATUSES,
                    )
                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    raise LLMError(f"{self.config.name}: пустой ответ модели ({str(data)[:200]})")
                message = choices[0].get("message") or {}
                text = message.get("content") or ""
                reason = choices[0].get("finish_reason")
                if text.strip():
                    break
                if reason == "length" and attempt == 0:
                    # reasoning models may spend the whole budget on thinking — retry with a bigger budget
                    payload["max_tokens"] = min(32000, max_tokens * 3)
                    continue
                raise LLMError(f"{self.config.name}: модель вернула пустой текст (finish_reason={reason})", retryable=True)
        usage = data.get("usage") or {}
        return LLMResponse(
            text=text, model=data.get("model") or self.config.model, provider=self.config.name,
            prompt_tokens=int(usage.get("prompt_tokens") or 0), completion_tokens=int(usage.get("completion_tokens") or 0),
        )

    def list_models(self) -> List[str]:
        with httpx.Client(timeout=20) as client:
            resp = client.get(f"{self._base_url()}/models", headers=self._headers())
        if resp.status_code >= 400:
            raise LLMError(f"{self.config.name}: HTTP {resp.status_code} — {_error_text(resp)}", status=resp.status_code)
        data = resp.json()
        items = data.get("data") if isinstance(data, dict) else data
        return sorted({m.get("id") for m in items or [] if isinstance(m, dict) and m.get("id")})


class GigaChatProvider(LLMProvider):
    """Sber GigaChat: OAuth (authorization key → access token, 30 min) + chat/completions.

    TLS: Sber endpoints use the Russian Trusted Root CA. Set extra.ca_bundle to the CA file path,
    or extra.verify_ssl=false (default false so the integration works out of the box).
    """

    AUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
    _tokens: Dict[str, tuple] = {}
    _lock = threading.Lock()

    def _verify(self):
        extra = self.config.extra or {}
        if extra.get("ca_bundle"):
            return extra["ca_bundle"]
        return bool(extra.get("verify_ssl", False))

    def _auth_key(self) -> str:
        key = (self.config.api_key or "").strip()
        if not key:
            raise LLMError("GigaChat: не указан ключ авторизации (Authorization key)")
        if ":" in key:  # client_id:client_secret given instead of the base64 key
            key = base64.b64encode(key.encode()).decode()
        return key

    def _token(self) -> str:
        key = self._auth_key()
        with self._lock:
            cached = self._tokens.get(key)
            if cached and cached[1] - 60 > time.time():
                return cached[0]
            scope = (self.config.extra or {}).get("scope", "GIGACHAT_API_PERS")
            with httpx.Client(timeout=30, verify=self._verify()) as client:
                resp = client.post(
                    self.AUTH_URL,
                    headers={
                        "Authorization": f"Basic {key}", "RqUID": str(uuid.uuid4()),
                        "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
                    },
                    data={"scope": scope},
                )
            if resp.status_code >= 400:
                raise LLMError(f"GigaChat OAuth: HTTP {resp.status_code} — {_error_text(resp)}", status=resp.status_code)
            data = resp.json()
            token = data["access_token"]
            expires = float(data.get("expires_at", 0)) / 1000 or time.time() + 1500
            self._tokens[key] = (token, expires)
            return token

    def _chat(self, messages: List[ChatMessage], *, temperature: float, max_tokens: int, json_mode: bool) -> LLMResponse:
        payload = {
            "model": self.config.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": max(0.01, temperature),
            "max_tokens": max_tokens,
        }
        headers = {"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json"}
        with httpx.Client(timeout=self.timeout, verify=self._verify()) as client:
            resp = _post_with_retries(client, f"{self.config.base_url.rstrip('/')}/chat/completions", headers=headers, json=payload)
        if resp.status_code >= 400:
            raise LLMError(f"GigaChat: HTTP {resp.status_code} — {_error_text(resp)}", status=resp.status_code)
        data = resp.json()
        text = data["choices"][0]["message"].get("content") or ""
        usage = data.get("usage") or {}
        return LLMResponse(
            text=text, model=data.get("model") or self.config.model, provider=self.config.name,
            prompt_tokens=int(usage.get("prompt_tokens") or 0), completion_tokens=int(usage.get("completion_tokens") or 0),
        )

    def list_models(self) -> List[str]:
        headers = {"Authorization": f"Bearer {self._token()}"}
        with httpx.Client(timeout=20, verify=self._verify()) as client:
            resp = client.get(f"{self.config.base_url.rstrip('/')}/models", headers=headers)
        if resp.status_code >= 400:
            raise LLMError(f"GigaChat: HTTP {resp.status_code} — {_error_text(resp)}", status=resp.status_code)
        return sorted(m["id"] for m in resp.json().get("data", []))
