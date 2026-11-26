"""In-process background jobs with stages, progress and logs (polled by the UI).

Single-process design (see docs/internal/decisions.md, ADR-001): jobs live in memory, the server must
run with ONE worker process. Finished jobs are kept for a while so the UI can fetch results.
"""
from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel

from app.modules.base import ModuleError, RunContext

MAX_JOBS = 300
MAX_LOGS = 500


@dataclass
class Stage:
    id: str
    title: str
    status: str = "pending"  # pending | running | done | failed | skipped
    detail: str = ""
    started: Optional[float] = None
    elapsed_ms: Optional[float] = None


@dataclass
class Job:
    id: str
    kind: str
    title: str
    status: str = "queued"  # queued | running | done | failed | cancelled
    progress: float = 0.0
    message: str = ""
    stages: List[Stage] = field(default_factory=list)
    logs: List[Dict[str, Any]] = field(default_factory=list)
    result: Any = None
    error: Optional[str] = None
    error_details: Dict[str, Any] = field(default_factory=dict)
    meta: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    cancel_requested: bool = False

    def stage(self, stage_id: str) -> Optional[Stage]:
        return next((s for s in self.stages if s.id == stage_id), None)


class JobManager:
    def __init__(self, workers: int = 4):
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="job")
        self.jobs: Dict[str, Job] = {}
        self.lock = threading.Lock()

    # -- creation ------------------------------------------------------------------------------
    def submit(self, kind: str, title: str, fn: Callable[[RunContext, Job], Any],
               stages: Optional[List[Tuple[str, str]]] = None, meta: Optional[Dict[str, Any]] = None,
               provider_id: Optional[int] = None) -> Job:
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, title=title,
                  stages=[Stage(sid, stitle) for sid, stitle in (stages or [])], meta=meta or {})
        with self.lock:
            self.jobs[job.id] = job
            if len(self.jobs) > MAX_JOBS:
                for old in sorted(self.jobs.values(), key=lambda j: j.created_at)[: len(self.jobs) - MAX_JOBS]:
                    if old.status not in ("queued", "running"):
                        self.jobs.pop(old.id, None)
        self.pool.submit(self._run, job, fn, provider_id)
        return job

    def _ctx(self, job: Job, provider_id: Optional[int]) -> RunContext:
        def on_progress(frac: float, message: str) -> None:
            job.progress = round(frac, 4)
            if message:
                job.message = message

        def on_log(level: str, message: str) -> None:
            if level == "debug":
                return
            job.logs.append({"t": round(time.time() - job.created_at, 2), "level": level, "message": message})
            if len(job.logs) > MAX_LOGS:
                del job.logs[: len(job.logs) - MAX_LOGS]

        def on_stage(stage_id: str, status: str, detail: str) -> None:
            st = job.stage(stage_id)
            if st is None:
                st = Stage(stage_id, stage_id)
                job.stages.append(st)
            now = time.perf_counter()
            if status == "running":
                st.started = now
            elif st.started is not None:
                st.elapsed_ms = round((now - st.started) * 1000, 1)
            st.status, st.detail = status, detail or st.detail
            on_log("error" if status == "failed" else "info",
                   f"{st.title}: {_STATUS_RU.get(status, status)}" + (f" — {detail}" if detail else ""))

        return RunContext(provider_id=provider_id, on_progress=on_progress, on_log=on_log, on_stage=on_stage,
                          is_cancelled=lambda: job.cancel_requested)

    def _run(self, job: Job, fn: Callable[[RunContext, Job], Any], provider_id: Optional[int]) -> None:
        job.status = "running"
        job.started_at = time.time()
        ctx = self._ctx(job, provider_id)
        try:
            result = fn(ctx, job)
            job.result = result.model_dump(mode="json") if isinstance(result, BaseModel) else result
            job.status = "cancelled" if job.cancel_requested else "done"
            job.progress = 1.0
        except ModuleError as exc:
            job.status = "cancelled" if job.cancel_requested else "failed"
            job.error, job.error_details = exc.message, exc.details
            ctx.log(exc.message, "error")
        except Exception as exc:  # pragma: no cover - unexpected bug: keep the server alive
            job.status = "failed"
            job.error = f"Внутренняя ошибка: {type(exc).__name__}: {exc}"
            ctx.log(job.error, "error")
            job.meta["traceback"] = traceback.format_exc()[-4000:]
        finally:
            for st in job.stages:
                if st.status == "running":
                    st.status = "failed" if job.status == "failed" else "done"
            job.finished_at = time.time()

    # -- queries -------------------------------------------------------------------------------
    def get(self, job_id: str) -> Optional[Job]:
        return self.jobs.get(job_id)

    def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if job and job.status in ("queued", "running"):
            job.cancel_requested = True
            return True
        return False

    def to_dict(self, job: Job, since: int = 0, include_result: bool = True) -> Dict[str, Any]:
        elapsed = ((job.finished_at or time.time()) - (job.started_at or job.created_at)) * 1000
        return {
            "id": job.id, "kind": job.kind, "title": job.title, "status": job.status,
            "progress": job.progress, "message": job.message,
            "stages": [{"id": s.id, "title": s.title, "status": s.status, "detail": s.detail,
                        "elapsed_ms": s.elapsed_ms} for s in job.stages],
            "logs": job.logs[since:], "log_count": len(job.logs),
            "result": job.result if include_result and job.status in ("done", "cancelled") else None,
            "error": job.error, "error_details": job.error_details, "meta": {k: v for k, v in job.meta.items() if k != "traceback"},
            "elapsed_ms": round(elapsed, 1),
        }


_STATUS_RU = {"running": "выполняется", "done": "готово", "failed": "ошибка", "skipped": "пропущено"}

jobs = JobManager()
