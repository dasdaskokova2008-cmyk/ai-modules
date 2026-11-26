"""Provider-agnostic LLM interface."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ChatMessage:
    role: str  # system | user | assistant
    content: str


@dataclass
class LLMResponse:
    text: str
    model: str
    provider: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0


class LLMError(Exception):
    def __init__(self, message: str, status: Optional[int] = None, retryable: bool = False):
        super().__init__(message)
        self.message = message
        self.status = status
        self.retryable = retryable


@dataclass
class ProviderConfig:
    id: Optional[int]
    preset: str
    name: str
    base_url: str
    model: str
    api_key: Optional[str] = None
    extra: Dict = field(default_factory=dict)


class RateLimiter:
    """Client-side throttle: minimal interval between requests + max concurrency."""

    def __init__(self, rpm: Optional[float], concurrency: int):
        self.interval = 60.0 / rpm if rpm else 0.0
        self.sem = threading.Semaphore(max(1, concurrency))
        self.lock = threading.Lock()
        self.next_at = 0.0

    def __enter__(self):
        self.sem.acquire()
        if self.interval:
            with self.lock:
                now = time.monotonic()
                wait = self.next_at - now
                self.next_at = max(now, self.next_at) + self.interval
            if wait > 0:
                time.sleep(wait)
        return self

    def __exit__(self, *exc):
        self.sem.release()
        return False


class LLMProvider:
    """Base class. Subclasses implement `_chat` and optionally `list_models`."""

    def __init__(self, config: ProviderConfig, limiter: Optional[RateLimiter] = None, timeout: float = 90):
        self.config = config
        self.limiter = limiter or RateLimiter(None, 4)
        self.timeout = timeout

    @property
    def label(self) -> str:
        return f"{self.config.name} / {self.config.model}"

    def chat(
        self,
        messages: List[ChatMessage],
        *,
        temperature: float = 0.2,
        max_tokens: int = 4096,
        json_mode: bool = False,
    ) -> LLMResponse:
        with self.limiter:
            started = time.perf_counter()
            resp = self._chat(messages, temperature=temperature, max_tokens=max_tokens, json_mode=json_mode)
            resp.latency_ms = round((time.perf_counter() - started) * 1000, 1)
            return resp

    def _chat(self, messages: List[ChatMessage], *, temperature: float, max_tokens: int, json_mode: bool) -> LLMResponse:
        raise NotImplementedError  # pragma: no cover

    def list_models(self) -> List[str]:
        return []
