"""Task bank API: tasks, tests, test generation."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.inputspec import SpecError, format_spec, parse_spec
from app.core.languages import LANGUAGES, get_language
from app.db import Task, TestCase, get_session, session_scope
from app.jobs import Job, jobs
from app.modules.base import ModuleError, RunContext
from app.modules.registry import get_module
from app.modules.runner.executor import Program, verdict_for
from app.modules.testgen.module import STAGES
from app.security import require_admin

router = APIRouter(prefix="/api", tags=["Банк задач"])

PREVIEW = 300


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    statement: str = Field(min_length=1)
    reference_code: str = Field(min_length=1)
    reference_language: str = "python"
    input_spec: Optional[str] = None
    time_limit_ms: int = Field(2000, ge=100, le=20000)
    memory_limit_mb: int = Field(256, ge=16, le=2048)
    number: Optional[int] = Field(None, ge=1, description="Желаемый номер задачи в банке")


class TaskPatch(BaseModel):
    title: Optional[str] = None
    statement: Optional[str] = None
    reference_code: Optional[str] = None
    reference_language: Optional[str] = None
    input_spec: Optional[str] = None
    time_limit_ms: Optional[int] = None
    memory_limit_mb: Optional[int] = None


class GenerateIn(BaseModel):
    engine: str = "hypothesis"
    provider_id: Optional[int] = None
    spec_engine: str = "heuristic"
    count: int = Field(100, ge=1, le=500)
    seed: int = 42


class ManualTestIn(BaseModel):
    input: str
    expected: Optional[str] = None
    description: str = ""


def _check_language(lang: str) -> str:
    try:
        return get_language(lang).id
    except KeyError:
        raise HTTPException(422, f"Язык «{lang}» не поддерживается. Доступны: {', '.join(LANGUAGES)}") from None


def _check_spec(spec: Optional[str]) -> Optional[str]:
    if not spec or not spec.strip():
        return None
    try:
        return format_spec(parse_spec(spec))
    except SpecError as exc:
        raise HTTPException(422, f"Ошибка в спецификации входных данных: {exc}") from None


def task_summary(task: Task, tests_count: int) -> Dict[str, Any]:
    return {
        "id": task.id, "number": task.id, "title": task.title, "reference_language": task.reference_language,
        "tests_status": task.tests_status, "tests_count": tests_count,
        "created_at": task.created_at.isoformat(), "updated_at": task.updated_at.isoformat(),
    }


def task_full(task: Task, tests_count: int) -> Dict[str, Any]:
    return {
        **task_summary(task, tests_count), "statement": task.statement, "reference_code": task.reference_code,
        "input_spec": task.input_spec, "input_spec_source": task.input_spec_source,
        "time_limit_ms": task.time_limit_ms, "memory_limit_mb": task.memory_limit_mb, "tests_meta": task.tests_meta,
    }


def _count(s: Session, task_id: int) -> int:
    return s.scalar(select(func.count()).select_from(TestCase).where(TestCase.task_id == task_id)) or 0


def _get(s: Session, task_id: int) -> Task:
    task = s.get(Task, task_id)
    if task is None:
        raise HTTPException(404, f"Задача №{task_id} не найдена")
    return task


@router.get("/tasks")
def list_tasks(s: Session = Depends(get_session)):
    counts = dict(s.execute(select(TestCase.task_id, func.count()).group_by(TestCase.task_id)).all())
    return [task_summary(t, counts.get(t.id, 0)) for t in s.scalars(select(Task).order_by(Task.id))]


@router.get("/tasks/{task_id}")
def get_task(task_id: int, s: Session = Depends(get_session)):
    return task_full(_get(s, task_id), _count(s, task_id))


@router.post("/tasks", status_code=201, dependencies=[Depends(require_admin)])
def create_task(body: TaskIn, s: Session = Depends(get_session)):
    lang = _check_language(body.reference_language)
    spec = _check_spec(body.input_spec)
    if body.number is not None and s.get(Task, body.number) is not None:
        raise HTTPException(409, f"Номер {body.number} уже занят")
    task = Task(
        id=body.number, title=body.title.strip(), statement=body.statement, reference_code=body.reference_code,
        reference_language=lang, input_spec=spec, input_spec_source="manual" if spec else None,
        time_limit_ms=body.time_limit_ms, memory_limit_mb=body.memory_limit_mb, tests_status="none",
    )
    s.add(task)
    s.commit()
    return task_full(task, 0)


@router.put("/tasks/{task_id}", dependencies=[Depends(require_admin)])
def update_task(task_id: int, body: TaskPatch, s: Session = Depends(get_session)):
    task = _get(s, task_id)
    data = body.model_dump(exclude_unset=True)
    if "reference_language" in data:
        data["reference_language"] = _check_language(data["reference_language"])
    if "input_spec" in data:
        data["input_spec"] = _check_spec(data["input_spec"])
        task.input_spec_source = "manual" if data["input_spec"] else None
    affects_tests = any(k in data and data[k] != getattr(task, k) for k in
                        ("statement", "reference_code", "reference_language", "input_spec"))
    for key, value in data.items():
        setattr(task, key, value)
    if affects_tests and _count(s, task_id):
        task.tests_status = "outdated"
    s.commit()
    return task_full(task, _count(s, task_id))


@router.delete("/tasks/{task_id}", status_code=204, dependencies=[Depends(require_admin)])
def delete_task(task_id: int, s: Session = Depends(get_session)):
    s.delete(_get(s, task_id))
    s.commit()


def _clip(text: str) -> str:
    return text if len(text) <= PREVIEW else text[:PREVIEW] + f"… (+{len(text) - PREVIEW})"


@router.get("/tasks/{task_id}/tests")
def list_tests(task_id: int, full: bool = False, s: Session = Depends(get_session)):
    _get(s, task_id)
    rows = s.scalars(select(TestCase).where(TestCase.task_id == task_id).order_by(TestCase.idx)).all()
    return [{"id": t.id, "idx": t.idx, "category": t.category, "description": t.description, "source": t.source,
             "input": t.input if full else _clip(t.input), "expected": t.expected if full else _clip(t.expected),
             "input_size": len(t.input)} for t in rows]


@router.delete("/tasks/{task_id}/tests/{test_id}", status_code=204, dependencies=[Depends(require_admin)])
def delete_test(task_id: int, test_id: int, s: Session = Depends(get_session)):
    row = s.get(TestCase, test_id)
    if row is None or row.task_id != task_id:
        raise HTTPException(404, "Тест не найден")
    s.delete(row)
    s.commit()


@router.post("/tasks/{task_id}/tests", status_code=201, dependencies=[Depends(require_admin)])
def add_manual_test(task_id: int, body: ManualTestIn, s: Session = Depends(get_session)):
    task = _get(s, task_id)
    expected = body.expected
    if expected is None:
        lang = get_language(task.reference_language)
        with Program(lang, task.reference_code) as program:
            comp = program.compile()
            if not comp.ok:
                raise HTTPException(422, "Эталонное решение не компилируется")
            res = program.run(body.input, task.time_limit_ms * 2, task.memory_limit_mb)
        verdict, message = verdict_for(res, None, task.time_limit_ms * 2, task.memory_limit_mb)
        if verdict != "OK":
            raise HTTPException(422, f"Эталон не справился с тестом: {verdict} {message}")
        expected = res.stdout.strip() + "\n"
    idx = (s.scalar(select(func.max(TestCase.idx)).where(TestCase.task_id == task_id)) or 0) + 1
    row = TestCase(task_id=task_id, idx=idx, input=body.input if body.input.endswith("\n") else body.input + "\n",
                   expected=expected, category="Ручной тест", description=body.description, source="manual")
    s.add(row)
    if task.tests_status == "none":
        task.tests_status = "ready"
    s.commit()
    return {"id": row.id, "idx": idx, "expected": expected}


class SpecInferIn(BaseModel):
    engine: str = "heuristic"
    provider_id: Optional[int] = None


@router.post("/tasks/{task_id}/spec/infer", dependencies=[Depends(require_admin)])
def infer_spec(task_id: int, body: SpecInferIn, s: Session = Depends(get_session)):
    task = _get(s, task_id)
    module = get_module("spec_analyzer")
    try:
        return module.run({"statement": task.statement, "reference_code": task.reference_code,
                           "reference_language": task.reference_language}, body.engine,
                          RunContext(provider_id=body.provider_id)).model_dump()
    except ModuleError as exc:
        raise HTTPException(422, exc.message) from None


class SpecDraftIn(BaseModel):
    statement: str
    reference_code: str
    reference_language: str = "python"
    engine: str = "heuristic"
    provider_id: Optional[int] = None


@router.post("/spec/infer", dependencies=[Depends(require_admin)])
def infer_spec_draft(body: SpecDraftIn):
    """Infer a spec for a task that is not saved yet (task form)."""
    try:
        return get_module("spec_analyzer").run(
            {"statement": body.statement, "reference_code": body.reference_code,
             "reference_language": body.reference_language}, body.engine, RunContext(provider_id=body.provider_id),
        ).model_dump()
    except ModuleError as exc:
        raise HTTPException(422, exc.message) from None


class SpecCheckIn(BaseModel):
    spec: str


@router.post("/spec/validate")
def validate_spec(body: SpecCheckIn):
    try:
        spec = parse_spec(body.spec)
    except SpecError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "normalized": format_spec(spec),
            "variables": [{"name": v.name, "type": v.type, "lo": v.lo, "hi": v.hi,
                           "length": list(v.length) if isinstance(v.length, tuple) else v.length}
                          for v in spec.all_vars()]}


@router.post("/tasks/{task_id}/tests/generate", dependencies=[Depends(require_admin)])
def generate_tests(task_id: int, body: GenerateIn):
    with session_scope() as s:
        task = _get(s, task_id)
        if task.tests_status == "generating":
            raise HTTPException(409, "Тесты для этой задачи уже генерируются")
        previous_status = task.tests_status
        task.tests_status = "generating"
        snapshot = {
            "statement": task.statement, "reference_code": task.reference_code,
            "reference_language": task.reference_language, "input_spec": task.input_spec,
            "time_limit_ms": task.time_limit_ms, "memory_limit_mb": task.memory_limit_mb,
        }
    module = get_module("test_generator")
    stages = [("task", "Сохранение задачи")] + STAGES + [("save", "Сохранение тестов")]

    def work(ctx: RunContext, job: Job):
        ctx.stage("task", "running")
        with session_scope() as s0:  # lets the task page re-attach to the progress after a reload
            t0 = s0.get(Task, task_id)
            if t0 is not None:
                t0.tests_meta = {**(t0.tests_meta or {}), "job_id": job.id}
        ctx.stage("task", "done", f"задача №{task_id}")
        data = {**snapshot, "spec_engine": body.spec_engine, "count": body.count, "seed": body.seed}
        try:
            suite = module.run(data, body.engine, ctx)
        except Exception:
            with session_scope() as s2:
                t = s2.get(Task, task_id)
                if t is not None:
                    has_tests = _count(s2, task_id) > 0
                    t.tests_status = previous_status if has_tests and previous_status != "none" else "failed"
            raise
        ctx.stage("save", "running")
        with session_scope() as s2:
            t = s2.get(Task, task_id)
            if t is None:
                raise ModuleError("Задача удалена во время генерации")
            for old in list(t.tests):
                s2.delete(old)
            s2.flush()
            for i, test in enumerate(suite.tests, start=1):
                s2.add(TestCase(task_id=task_id, idx=i, input=test.input, expected=test.expected,
                                category=test.category[:60], description=test.description[:300], source=test.source))
            if not t.input_spec:  # remember an inferred spec so the teacher can review/edit it
                t.input_spec, t.input_spec_source = suite.spec, suite.spec_source
            usage = ctx.llm_usage
            t.tests_status = "ready"
            t.tests_meta = {
                "engine": body.engine, "provider": usage[0]["provider"] if usage else None,
                "spec_engine": suite.spec_source, "stats": suite.stats, "warnings": suite.warnings,
                "llm_usage": usage, "job_id": job.id,
            }
        ctx.stage("save", "done", f"{len(suite.tests)} тестов")
        return {"task_id": task_id, "tests": len(suite.tests), "spec": suite.spec, "spec_source": suite.spec_source,
                "stats": suite.stats, "warnings": suite.warnings}

    job = jobs.submit("generate_tests", f"Генерация тестов для задачи №{task_id}", work, stages,
                      meta={"task_id": task_id, "engine": body.engine}, provider_id=body.provider_id)
    return {"job_id": job.id}
