"""Catalogue of supported AI providers.

Selection criteria (user requirement): a free token/request quota AND no known territorial
restrictions for users from Russia. Facts were checked on 2026-10-30, see docs/ru/ai-providers.md
for sources. Providers that block RU (Groq, Gemini, OpenAI, Anthropic, Cerebras…) are intentionally
absent; any other OpenAI-compatible service can still be added through the "custom" preset.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional


@dataclass
class ExtraField:
    key: str
    title: str
    default: Optional[str] = None
    required: bool = False


@dataclass
class Preset:
    id: str
    title: str
    kind: str  # openai | gigachat
    base_url: str
    default_model: str
    models: List[str]
    requires_key: bool
    free_quota: str
    geo: str
    signup_url: str
    docs_url: str
    key_hint: str = ""
    rpm: Optional[float] = None  # client-side throttle
    concurrency: int = 4
    env_key: Optional[str] = None
    extra_fields: List[ExtraField] = field(default_factory=list)
    json_mode: bool = True
    notes: str = ""

    def to_dict(self) -> Dict:
        return asdict(self)


PRESETS: List[Preset] = [
    Preset(
        id="gigachat",
        title="GigaChat (Сбер)",
        kind="gigachat",
        base_url="https://gigachat.devices.sberbank.ru/api/v1",
        default_model="GigaChat-2-Max",
        models=["GigaChat-2", "GigaChat-2-Pro", "GigaChat-2-Max", "GigaChat-3-Ultra"],
        requires_key=True,
        free_quota="Freemium для физлиц на 12 месяцев: 250 млн токенов Lite, 40 млн Pro, 25 млн Max, 50 млн Ultra; 1 поток",
        geo="Российский сервис, доступен из РФ без ограничений",
        signup_url="https://developers.sber.ru/studio",
        docs_url="https://developers.sber.ru/docs/ru/gigachat/api/overview",
        key_hint="Authorization key (Base64) из личного кабинета Studio → проект GigaChat API",
        concurrency=1,
        env_key="GIGACHAT_AUTH_KEY",
        extra_fields=[
            ExtraField("scope", "Scope", "GIGACHAT_API_PERS"),
            ExtraField("ca_bundle", "Путь к сертификату НУЦ Минцифры (необязательно)"),
        ],
        json_mode=False,
    ),
    Preset(
        id="openrouter",
        title="OpenRouter (бесплатные модели :free)",
        kind="openai",
        base_url="https://openrouter.ai/api/v1",
        default_model="openrouter/free",
        models=["openrouter/free", "google/gemma-4-31b-it:free", "nvidia/nemotron-3-ultra-550b-a55b:free",
                "cohere/north-mini-code:free"],
        requires_key=True,
        free_quota="20 запросов/мин, 50 запросов/день (1000/день после разового пополнения на $10); без карты",
        geo="Регистрация по e-mail/GitHub; бесплатные модели не имеют региональных ограничений",
        signup_url="https://openrouter.ai/keys",
        docs_url="https://openrouter.ai/docs",
        key_hint="API-ключ sk-or-…",
        rpm=20,
        env_key="OPENROUTER_API_KEY",
        notes="Состав бесплатных моделей меняется; маршрутизатор openrouter/free сам выбирает доступную.",
    ),
    Preset(
        id="zai",
        title="Z.ai (GLM Flash)",
        kind="openai",
        base_url="https://api.z.ai/api/paas/v4",
        default_model="glm-4.5-flash",
        models=["glm-4.5-flash", "glm-4.7-flash"],
        requires_key=True,
        free_quota="Модели GLM-4.5-Flash и GLM-4.7-Flash бесплатны (ограничение по частоте, замедление в часы пик)",
        geo="Китайская платформа, РФ не ограничена; ключ без привязки карты",
        signup_url="https://z.ai/manage-apikey/apikey-list",
        docs_url="https://docs.z.ai",
        key_hint="API key из личного кабинета z.ai",
        rpm=30,
        env_key="ZAI_API_KEY",
    ),
    Preset(
        id="kilo",
        title="Kilo Gateway (без ключа)",
        kind="openai",
        base_url="https://api.kilo.ai/api/gateway",
        default_model="cohere/north-mini-code:free",
        models=["cohere/north-mini-code:free", "kilo-auto/free", "nvidia/nemotron-3.5-super-vl:free", "openrouter/free"],
        requires_key=False,
        free_quota="Анонимно: 200 запросов/час с одного IP; бесплатные модели",
        geo="Работает без регистрации; доступность из РФ проверяйте кнопкой «Проверить»",
        signup_url="https://kilo.ai",
        docs_url="https://kilo.ai/docs/gateway",
        rpm=3.3,
        env_key="KILO_API_KEY",
    ),
    Preset(
        id="ovh",
        title="OVHcloud AI Endpoints (без ключа)",
        kind="openai",
        base_url="https://oai.endpoints.kepler.ai.cloud.ovh.net/v1",
        default_model="Mistral-Small-3.2-24B-Instruct-2506",
        models=["Mistral-Small-3.2-24B-Instruct-2506", "Qwen3.8-27B", "gpt-oss-120b", "gpt-oss-20b",
                "Meta-Llama-3_3-70B-Instruct", "Qwen3.5-397B-A17B"],
        requires_key=False,
        free_quota="Анонимно: 2 запроса/мин на модель с одного IP, без лимита токенов",
        geo="Работает без регистрации; доступность из РФ проверяйте кнопкой «Проверить»",
        signup_url="https://endpoints.ai.cloud.ovh.net",
        docs_url="https://help.ovhcloud.com/csm/en-public-cloud-ai-endpoints-capabilities",
        rpm=2,
        concurrency=1,
        env_key="OVH_AI_ENDPOINTS_TOKEN",
    ),
    Preset(
        id="cloudflare",
        title="Cloudflare Workers AI",
        kind="openai",
        base_url="https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        default_model="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        models=["@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/meta/llama-4-scout-17b-16e-instruct",
                "@cf/mistralai/mistral-small-3.1-24b-instruct"],
        requires_key=True,
        free_quota="10 000 «нейронов» в день бесплатно",
        geo="Регистрация без карты; доступность из РФ может зависеть от провайдера связи",
        signup_url="https://dash.cloudflare.com/profile/api-tokens",
        docs_url="https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/",
        key_hint="API Token с правом Workers AI",
        env_key="CLOUDFLARE_API_TOKEN",
        extra_fields=[ExtraField("account_id", "Account ID", required=True)],
        json_mode=False,
    ),
    Preset(
        id="ollama",
        title="Ollama (локальная модель)",
        kind="openai",
        base_url="http://localhost:11434/v1",
        default_model="qwen2.5-coder:7b",
        models=["qwen2.5-coder:7b", "qwen3:8b", "llama3.1:8b"],
        requires_key=False,
        free_quota="Без квот — модель работает на вашем компьютере/сервере",
        geo="Без территориальных ограничений (локально)",
        signup_url="https://ollama.com/download",
        docs_url="https://github.com/ollama/ollama/blob/main/docs/openai.md",
        concurrency=1,
        env_key="OLLAMA_BASE_URL",
    ),
    Preset(
        id="custom",
        title="Другой OpenAI-совместимый API",
        kind="openai",
        base_url="https://",
        default_model="",
        models=[],
        requires_key=False,
        free_quota="Зависит от сервиса",
        geo="Зависит от сервиса",
        signup_url="",
        docs_url="",
        key_hint="Bearer-токен, если требуется",
    ),
]

PRESETS_BY_ID: Dict[str, Preset] = {p.id: p for p in PRESETS}


def get_preset(preset_id: str) -> Preset:
    return PRESETS_BY_ID.get(preset_id) or PRESETS_BY_ID["custom"]
