"""Application settings (environment driven, no extra dependency)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _load_dotenv() -> None:
    """Minimal .env loader (KEY=VALUE lines); real environment always wins."""
    for candidate in (PROJECT_DIR / ".env", BACKEND_DIR / ".env"):
        if not candidate.is_file():
            continue
        for line in candidate.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", str(PROJECT_DIR / "data"))))
    database_url: str = ""
    frontend_dist: Path = field(
        default_factory=lambda: Path(os.getenv("FRONTEND_DIST", str(PROJECT_DIR / "frontend" / "dist")))
    )
    cors_origins: list = field(
        default_factory=lambda: [o for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o]
    )
    # Code execution
    runner_workers: int = field(default_factory=lambda: _env_int("RUNNER_WORKERS", 4))
    default_time_limit_ms: int = field(default_factory=lambda: _env_int("DEFAULT_TIME_LIMIT_MS", 2000))
    default_memory_limit_mb: int = field(default_factory=lambda: _env_int("DEFAULT_MEMORY_LIMIT_MB", 256))
    docker_sandbox_image: str = field(default_factory=lambda: os.getenv("SANDBOX_IMAGE", "ai-modules:latest"))
    # Test generation
    default_test_count: int = field(default_factory=lambda: _env_int("DEFAULT_TEST_COUNT", 100))
    # AI
    llm_timeout_s: int = field(default_factory=lambda: _env_int("LLM_TIMEOUT_S", 90))
    seed_keyless_providers: bool = field(default_factory=lambda: _env_bool("SEED_KEYLESS_PROVIDERS", True))
    # Access control (optional; see docs/ru/deployment.md "Безопасность")
    admin_token: str = field(default_factory=lambda: os.getenv("ADMIN_TOKEN", "").strip())
    practice_ai_engines: bool = field(default_factory=lambda: _env_bool("PRACTICE_AI_ENGINES", True))
    # AI *code translation* in practice: AI-written code is executed by the judge (prompt injection risk)
    practice_ai_code: bool = field(default_factory=lambda: _env_bool("PRACTICE_AI_CODE", True))
    force_runner_engine: str = field(default_factory=lambda: os.getenv("FORCE_RUNNER_ENGINE", "").strip())
    # Tests of this project
    testing: bool = field(default_factory=lambda: _env_bool("APP_TESTING", False))

    def __post_init__(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        # the stdlib-only judge sandbox reads DATA_DIR from the environment (launcher cache in $DATA_DIR/bin)
        os.environ.setdefault("DATA_DIR", str(self.data_dir))
        if not self.database_url:
            self.database_url = os.getenv("DATABASE_URL", f"sqlite:///{self.data_dir / 'app.db'}")


settings = Settings()
