"""Practice pipeline API with server-side gating (ADR-006).

check → pseudocode → translate → run. Every step refuses to run (HTTP 409) unless the previous step
succeeded for the same attempt. Each new version of the flowchart starts a new attempt.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Attempt, Task, TestCase, get_session, session_scope
from app.jobs import Job, jobs
from app.modules.base import ModuleError, RunContext
from app.modules.registry import get_module

router = APIRouter(prefix="/api/practice", tags=["Практика"])

ORDER = ["created", "checked_failed", "checked", "pseudocode", "translated", "tested"]
STEP_TITLES = {"checked": "проверка схемы", "pseudocode": "генерация псевдокода", "translated": "перевод в код"}


def _gate(attempt: Attempt, required: str) -> None:
    if ORDER.index(attempt.status) < ORDER.index(required) or attempt.status == "checked_failed":
        raise HTTPException(409, {
            "message": f"Сначала нужно успешно выполнить шаг «{STEP_TITLES[required]}» и устранить ошибки",
            "required_step": required,
        })


def _engine_allowed(module_id: str, engine: Optional[str]) -> None:
    """Practice may forbid AI engines (PRACTICE_AI_ENGINES=0): their output is not deterministic and a
    malicious flowchart label could steer an AI translator into producing harmful code."""
    if not engine:
        return
    eng = get_module(module_id).engines.get(engine)
    if eng is None or eng.info.kind.value != "ai":
        return
    if not settings.practice_ai_engines:
        raise HTTPException(403, {"message": "ИИ-движки в практике отключены администратором (PRACTICE_AI_ENGINES=0)"})
    if module_id == "code_translator" and not settings.practice_ai_code:
        raise HTTPException(403, {"message": "Перевод кода с помощью ИИ в практике отключён администратором (PRACTICE_AI_CODE=0)"})


def _attempt(s: Session, attempt_id: int) -> Attempt:
    attempt = s.get(Attempt, attempt_id)
    if attempt is None:
        raise HTTPException(404, "Попытка не найдена — проверьте схему заново")
    return attempt


def attempt_dict(a: Attempt) -> Dict[str, Any]:
    return {
        "id": a.id, "task_id": a.task_id, "status": a.status, "validation": a.validation,
        "pseudocode": a.pseudocode, "pseudocode_meta": a.pseudocode_meta, "language": a.language, "code": a.code,
        "translation_meta": a.translation_meta, "test_report": a.test_report,
        "created_at": a.created_at.isoformat(), "updated_at": a.updated_at.isoformat(),
    }


class CheckIn(BaseModel):
    task_id: int
    flowchart: Dict[str, Any]
    engine: str = "algorithm"
    provider_id: Optional[int] = None


@router.post("/check")
def check(body: CheckIn, s: Session = Depends(get_session)):
    task = s.get(Task, body.task_id)
    if task is None:
        raise HTTPException(404, f"Задача №{body.task_id} не найдена")
    _engine_allowed("schema_validator", body.engine)
    module = get_module("schema_validator")
    ctx = RunContext(provider_id=body.provider_id)
    try:
        report = module.run({"flowchart": body.flowchart, "task_statement": task.statement,
                             "input_spec": task.input_spec}, body.engine, ctx)
    except ModuleError as exc:
        raise HTTPException(422, exc.message) from None
    attempt = Attempt(task_id=task.id, flowchart=body.flowchart, status="checked" if report.ok else "checked_failed",
                      validation={**report.model_dump(mode="json"), "llm_usage": ctx.llm_usage})
    s.add(attempt)
    s.commit()
    return {"attempt_id": attempt.id, "status": attempt.status, "report": attempt.validation}


@router.get("/attempts/{attempt_id}")
def get_attempt(attempt_id: int, s: Session = Depends(get_session)):
    return attempt_dict(_attempt(s, attempt_id))


@router.get("/tasks/{task_id}/latest")
def latest_attempt(task_id: int, s: Session = Depends(get_session)):
    a = s.scalars(select(Attempt).where(Attempt.task_id == task_id).order_by(Attempt.id.desc())).first()
    return attempt_dict(a) if a else None


class StepIn(BaseModel):
    engine: Optional[str] = None
    provider_id: Optional[int] = None


@router.post("/attempts/{attempt_id}/pseudocode")
def pseudocode(attempt_id: int, body: StepIn, s: Session = Depends(get_session)):
    attempt = _attempt(s, attempt_id)
    _gate(attempt, "checked")
    _engine_allowed("pseudocode_generator", body.engine)
    task = s.get(Task, attempt.task_id)
    ctx = RunContext(provider_id=body.provider_id)
    try:
        result = get_module("pseudocode_generator").run(
            {"flowchart": attempt.flowchart, "task_statement": task.statement if task else None}, body.engine, ctx)
    except ModuleError as exc:
        raise HTTPException(422, {"message": exc.message, **exc.details}) from None
    attempt.pseudocode = result.text
    attempt.pseudocode_meta = {**result.model_dump(mode="json"), "llm_usage": ctx.llm_usage}
    attempt.status = "pseudocode"
    attempt.code = attempt.language = attempt.translation_meta = attempt.test_report = None
    s.commit()
    return attempt_dict(attempt)


class TranslateIn(StepIn):
    language: str = "python"


@router.post("/attempts/{attempt_id}/translate")
def translate(attempt_id: int, body: TranslateIn, s: Session = Depends(get_session)):
    attempt = _attempt(s, attempt_id)
    _gate(attempt, "pseudocode")
    _engine_allowed("code_translator", body.engine)
    task = s.get(Task, attempt.task_id)
    ctx = RunContext(provider_id=body.provider_id)
    try:
        result = get_module("code_translator").run(
            {"pseudocode": attempt.pseudocode, "language": body.language,
             "input_spec": task.input_spec if task else None}, body.engine, ctx)
    except ModuleError as exc:
        raise HTTPException(422, exc.message) from None
    attempt.language = result.language
    attempt.code = result.code
    attempt.translation_meta = {**result.model_dump(mode="json"), "llm_usage": ctx.llm_usage}
    attempt.test_report = None
    attempt.status = "translated" if result.compiled else "pseudocode"
    s.commit()
    return attempt_dict(attempt)


@router.post("/attempts/{attempt_id}/run")
def run_tests(attempt_id: int, body: StepIn):
    with session_scope() as s:
        attempt = _attempt(s, attempt_id)
        _gate(attempt, "translated")
        task = s.get(Task, attempt.task_id)
        tests = s.scalars(select(TestCase).where(TestCase.task_id == attempt.task_id).order_by(TestCase.idx)).all()
        if not tests:
            raise HTTPException(409, {"message": "У задачи нет тестов — сначала сгенерируйте их в банке задач",
                                      "required_step": "tests"})
        payload = {
            "language": attempt.language, "source": attempt.code,
            "tests": [{"idx": t.idx, "input": t.input, "expected": t.expected, "category": t.category} for t in tests],
            "time_limit_ms": task.time_limit_ms if task else settings.default_time_limit_ms,
            "memory_limit_mb": task.memory_limit_mb if task else settings.default_memory_limit_mb,
        }
    module = get_module("code_runner")
    runner_engine = settings.force_runner_engine or body.engine

    def work(ctx: RunContext, job: Job):
        ctx.stage("run", "running")
        report = module.run(payload, runner_engine, ctx)
        ctx.stage("run", "done", f"пройдено {report.passed}/{report.total} ({report.percent}%)")
        with session_scope() as s2:
            a = s2.get(Attempt, attempt_id)
            if a is not None and a.code == payload["source"]:
                a.test_report = report.model_dump(mode="json")
                a.status = "tested"
        return report

    job = jobs.submit("run_tests", f"Прогон тестов (попытка {attempt_id})", work,
                      [("run", "Прогон программы на тестах")], meta={"attempt_id": attempt_id})
    return {"job_id": job.id}
