"""Intelligent modules API: metadata, single runs and side-by-side comparison."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.core.fcj import json_schema
from app.core.languages import languages_info
from app.db import Attempt, Task, TestCase, session_scope
from app.jobs import Job, jobs
from app.modules.base import RunContext, Variant
from app.modules.registry import MODULES, PIPELINES, get_module, used_by
from app.modules.validator.rules import CATEGORY_TITLES, load_rules
from app.security import require_admin

router = APIRouter(prefix="/api", tags=["Модули"])


def _module(module_id: str):
    if module_id not in MODULES:
        raise HTTPException(404, f"Модуль «{module_id}» не найден")
    return get_module(module_id)


@router.get("/modules")
def list_modules():
    out = []
    for m in MODULES.values():
        info = m.describe()
        info["used_by"] = used_by(m.id)
        out.append(info)
    return {"modules": out, "pipelines": PIPELINES}


@router.get("/modules/{module_id}")
def module_info(module_id: str):
    info = _module(module_id).describe()
    info["used_by"] = used_by(module_id)
    return info


class RunIn(BaseModel):
    input: Dict[str, Any]
    engine: Optional[str] = None
    provider_id: Optional[int] = None


@router.post("/modules/{module_id}/run", dependencies=[Depends(require_admin)])
def run_module(module_id: str, body: RunIn):
    module = _module(module_id)

    def work(ctx: RunContext, job: Job):
        out, run = module.run_timed(body.input, Variant(engine=body.engine or module.default_engine,
                                                        provider_id=body.provider_id), ctx)
        return run

    job = jobs.submit("module_run", f"{module.title}: запуск", work, provider_id=body.provider_id,
                      meta={"module": module_id})
    return {"job_id": job.id}


class CompareIn(BaseModel):
    input: Dict[str, Any]
    variants: Optional[List[Variant]] = None


@router.post("/modules/{module_id}/compare", dependencies=[Depends(require_admin)])
def compare_module(module_id: str, body: CompareIn):
    module = _module(module_id)

    def work(ctx: RunContext, job: Job):
        return module.compare(body.input, body.variants, ctx)

    job = jobs.submit("module_compare", f"{module.title}: сравнение движков", work, meta={"module": module_id})
    return {"job_id": job.id}


@router.get("/modules/{module_id}/sample-input")
def sample_input(module_id: str, task_id: int, language: str = "python"):
    """Build a ready-to-run input for a module from a task of the bank and its latest practice attempt."""
    _module(module_id)
    with session_scope() as s:
        task = s.get(Task, task_id)
        if task is None:
            raise HTTPException(404, f"Задача №{task_id} не найдена")
        attempts = s.scalars(select(Attempt).where(Attempt.task_id == task_id).order_by(Attempt.id.desc())).all()
        tests = s.scalars(select(TestCase).where(TestCase.task_id == task_id).order_by(TestCase.idx)).all()
        base = {"statement": task.statement, "reference_code": task.reference_code,
                "reference_language": task.reference_language}

        example = _example_flowchart(task.id, task.title)

        def need(pred, what: str):
            found = next((a for a in attempts if pred(a)), None)
            if found is not None:
                return found
            if example is not None:  # demo fallback: reference flowchart of an example task
                return _example_attempt(example, language, task.input_spec)
            raise HTTPException(409, f"Для задачи №{task_id} ещё нет {what} — постройте и проверьте схему в «Практике»")

        if module_id == "spec_analyzer":
            return base
        if module_id == "test_generator":
            return {**base, "input_spec": task.input_spec, "count": 100, "time_limit_ms": task.time_limit_ms,
                    "memory_limit_mb": task.memory_limit_mb, "mutation_analysis": task.reference_language == "python"}
        if module_id == "schema_validator":
            a = need(lambda a: bool(a.flowchart), "схемы")
            return {"flowchart": a.flowchart, "task_statement": task.statement, "input_spec": task.input_spec}
        if module_id == "pseudocode_generator":
            a = need(lambda a: a.status not in ("created", "checked_failed"), "проверенной схемы")
            return {"flowchart": a.flowchart, "task_statement": task.statement}
        if module_id == "code_translator":
            a = need(lambda a: bool(a.pseudocode), "псевдокода")
            return {"pseudocode": a.pseudocode, "language": language, "input_spec": task.input_spec,
                    "tests": [{"input": t.input, "expected": t.expected} for t in tests[:50]]}
        if module_id == "code_runner":
            a = need(lambda a: bool(a.code), "сгенерированного кода")
            return {"language": a.language, "source": a.code, "time_limit_ms": task.time_limit_ms,
                    "memory_limit_mb": task.memory_limit_mb, "include_io": False,
                    "tests": [{"idx": t.idx, "input": t.input, "expected": t.expected, "category": t.category}
                              for t in tests]}
    raise HTTPException(404, "Неизвестный модуль")


def _example_flowchart(task_id: int, title: str) -> Optional[dict]:
    import json

    from app.config import PROJECT_DIR

    for path in sorted((PROJECT_DIR / "examples" / "schemas").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if (data.get("meta") or {}).get("title") == title:
            return data
    return None


def _example_attempt(flowchart: dict, language: str, input_spec: Optional[str]) -> Attempt:
    """An unsaved Attempt-like object built from an example flowchart (structural pseudocode + transpiled code)."""
    pseudo = get_module("pseudocode_generator").run({"flowchart": flowchart}).text
    code = get_module("code_translator").run({"pseudocode": pseudo, "language": language, "input_spec": input_spec}).code
    return Attempt(flowchart=flowchart, status="translated", pseudocode=pseudo, language=language, code=code)


@router.get("/rules")
def rules():
    return {"categories": CATEGORY_TITLES, "rules": [r.model_dump() for r in load_rules()]}


@router.get("/schema/fcj")
def fcj_schema():
    return json_schema()


@router.get("/languages")
def languages():
    return languages_info()


@router.get("/auth/status")
def auth_status(authorization: Optional[str] = Header(None), x_admin_token: Optional[str] = Header(None)):
    from app.config import settings
    from app.security import token_valid

    return {"admin_required": bool(settings.admin_token), "admin": token_valid(authorization, x_admin_token),
            "practice_ai_engines": settings.practice_ai_engines, "practice_ai_code": settings.practice_ai_code,
            "force_runner_engine": settings.force_runner_engine or None}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, since: int = 0):
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "Задача не найдена (сервер мог быть перезапущен)")
    return jobs.to_dict(job, since)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    return {"cancelled": jobs.cancel(job_id)}
