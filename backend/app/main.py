"""FastAPI application entry point."""
from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from app.ai.registry import seed_providers
from app.api import modules as modules_api
from app.api import practice as practice_api
from app.api import providers as providers_api
from app.api import tasks as tasks_api
from app.config import PROJECT_DIR, settings
from app.db import AIProvider, Task, init_db, session_scope
from app.modules.base import ModuleError

VERSION = "1.0.0"
EXAMPLES_DIR = PROJECT_DIR / "examples" / "tasks"


def seed_examples() -> None:
    """Load example tasks on the very first start and generate their tests in the background."""
    if os.getenv("SEED_EXAMPLES", "1").lower() in ("0", "false", "no") or settings.testing:
        return
    with session_scope() as s:
        if (s.scalar(select(func.count()).select_from(Task)) or 0) > 0:
            return
    created = []
    for path in sorted(EXAMPLES_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        with session_scope() as s:
            task = Task(id=data.get("number"), title=data["title"], statement=data["statement"],
                        reference_code=data["reference_code"], reference_language=data.get("reference_language", "python"),
                        input_spec=data.get("input_spec"), input_spec_source="manual" if data.get("input_spec") else None,
                        time_limit_ms=data.get("time_limit_ms", 2000), memory_limit_mb=data.get("memory_limit_mb", 256))
            s.add(task)
            s.flush()
            created.append(task.id)
    for task_id in created:
        try:
            tasks_api.generate_tests(task_id, tasks_api.GenerateIn())
        except Exception:  # pragma: no cover - seeding must never block startup
            pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_providers()
    seed_examples()
    yield


app = FastAPI(
    title="AI Modules — тренажёр блок-схем",
    version=VERSION,
    description="Банк задач, редактор блок-схем, интеллектуальные модули проверки, генерации псевдокода, "
                "перевода в код и тестирования.",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(ModuleError)
async def module_error_handler(_request: Request, exc: ModuleError):
    return JSONResponse(status_code=422, content={"detail": {"message": exc.message, **exc.details}})


for router in (tasks_api.router, practice_api.router, modules_api.router, providers_api.router):
    app.include_router(router)


@app.get("/api/health", tags=["Служебное"])
def health():
    from app.core.languages import languages_info

    with session_scope() as s:
        providers = s.scalar(select(func.count()).select_from(AIProvider).where(AIProvider.enabled.is_(True))) or 0
        tasks = s.scalar(select(func.count()).select_from(Task)) or 0
    return {"status": "ok", "version": VERSION, "tasks": tasks, "ai_providers": providers,
            "languages": languages_info()}


# ------------------------------------------------------------------ frontend (built SPA)
dist = settings.frontend_dist
if dist.is_dir() and (dist / "index.html").is_file():
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        candidate = (dist / full_path).resolve()
        if full_path and candidate.is_file() and str(candidate).startswith(str(dist.resolve())):
            return FileResponse(candidate)
        return FileResponse(dist / "index.html")
