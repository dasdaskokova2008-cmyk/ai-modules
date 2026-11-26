"""Common contract of intelligent modules.

An IntelligentModule has typed input/output (pydantic), a set of interchangeable engines and a
built-in `compare()` that runs several engines (and AI providers) on the same input and returns
timings, outputs, errors and module-specific quality metrics side by side.
"""
from __future__ import annotations

import time
import traceback
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple, Type

from pydantic import BaseModel, Field


class EngineKind(str, Enum):
    ALGORITHM = "algorithm"
    LIBRARY = "library"
    AI = "ai"
    TOOL = "tool"


KIND_TITLES = {
    "algorithm": "Алгоритм",
    "library": "Библиотеки",
    "ai": "ИИ через API",
    "tool": "Инструменты",
}


class EngineInfo(BaseModel):
    id: str
    kind: EngineKind
    title: str
    description: str
    libraries: List[str] = Field(default_factory=list)
    pros: List[str] = Field(default_factory=list)
    cons: List[str] = Field(default_factory=list)


class ModuleError(Exception):
    """User-facing failure of a module step (Russian message)."""

    def __init__(self, message: str, details: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


@dataclass
class RunContext:
    provider_id: Optional[int] = None
    options: Dict[str, Any] = field(default_factory=dict)
    on_progress: Optional[Callable[[float, str], None]] = None
    on_log: Optional[Callable[[str, str], None]] = None
    on_stage: Optional[Callable[[str, str, str], None]] = None  # (stage_id, status, detail)
    is_cancelled: Callable[[], bool] = lambda: False
    llm_usage: List[dict] = field(default_factory=list)

    def stage(self, stage_id: str, status: str, detail: str = "") -> None:
        """Report a pipeline stage: status is running | done | failed | skipped."""
        if self.on_stage:
            self.on_stage(stage_id, status, detail)

    def check_cancelled(self) -> None:
        if self.is_cancelled():
            raise ModuleError("Операция отменена пользователем")

    def progress(self, fraction: float, message: str = "") -> None:
        if self.on_progress:
            self.on_progress(max(0.0, min(1.0, fraction)), message)

    def log(self, message: str, level: str = "info") -> None:
        if self.on_log:
            self.on_log(level, message)

    def child(self, **overrides: Any) -> "RunContext":
        data = dict(
            provider_id=self.provider_id, options=dict(self.options), on_progress=self.on_progress,
            on_log=self.on_log, on_stage=self.on_stage, is_cancelled=self.is_cancelled, llm_usage=self.llm_usage,
        )
        data.update(overrides)
        return RunContext(**data)


class Engine:
    info: EngineInfo

    def availability(self, ctx: RunContext) -> Tuple[bool, str]:
        return True, ""

    def run(self, data: BaseModel, ctx: RunContext) -> BaseModel:  # pragma: no cover - abstract
        raise NotImplementedError


class Variant(BaseModel):
    engine: str = Field(description="id движка")
    provider_id: Optional[int] = Field(None, description="id ИИ-провайдера (для движков вида ai)")


class EngineRun(BaseModel):
    engine: str
    kind: str
    title: str
    provider: Optional[str] = None
    ok: bool
    elapsed_ms: float
    error: Optional[str] = None
    output: Optional[Dict[str, Any]] = None
    metrics: Dict[str, Any] = Field(default_factory=dict)
    llm_usage: List[Dict[str, Any]] = Field(default_factory=list)


class Comparison(BaseModel):
    module: str
    runs: List[EngineRun]
    summary: Dict[str, Any] = Field(default_factory=dict)


class IntelligentModule:
    id: str = ""
    title: str = ""
    description: str = ""
    Input: Type[BaseModel] = BaseModel
    Output: Type[BaseModel] = BaseModel
    depends_on: List[str] = []
    default_engine: str = ""

    def __init__(self) -> None:
        self.engines: Dict[str, Engine] = {}

    def register(self, engine: Engine) -> None:
        self.engines[engine.info.id] = engine

    # -- execution ------------------------------------------------------------------------
    def engine(self, engine_id: Optional[str]) -> Engine:
        engine_id = engine_id or self.default_engine
        if engine_id not in self.engines:
            raise ModuleError(f"У модуля «{self.title}» нет движка «{engine_id}»")
        return self.engines[engine_id]

    def parse_input(self, data: Any) -> BaseModel:
        return data if isinstance(data, self.Input) else self.Input.model_validate(data)

    def run(self, data: Any, engine_id: Optional[str] = None, ctx: Optional[RunContext] = None) -> BaseModel:
        ctx = ctx or RunContext()
        engine = self.engine(engine_id)
        ok, reason = engine.availability(ctx)
        if not ok:
            raise ModuleError(f"Движок «{engine.info.title}» недоступен: {reason}")
        return engine.run(self.parse_input(data), ctx)

    def run_timed(self, data: Any, variant: Variant, ctx: Optional[RunContext] = None) -> Tuple[Optional[BaseModel], EngineRun]:
        ctx = (ctx or RunContext()).child(provider_id=variant.provider_id, llm_usage=[])
        engine = self.engine(variant.engine)
        provider_name = _provider_name(variant.provider_id) if engine.info.kind == EngineKind.AI else None
        started = time.perf_counter()
        output: Optional[BaseModel] = None
        error: Optional[str] = None
        try:
            output = self.run(data, variant.engine, ctx)
        except ModuleError as exc:
            error = exc.message
        except Exception as exc:  # engine bug or provider failure — report, never crash comparison
            error = f"{type(exc).__name__}: {exc}"
            ctx.log(traceback.format_exc(), "debug")
        elapsed = (time.perf_counter() - started) * 1000
        run = EngineRun(
            engine=engine.info.id, kind=engine.info.kind.value, title=engine.info.title,
            provider=provider_name or (ctx.llm_usage[0].get("provider") if ctx.llm_usage else None),
            ok=error is None, elapsed_ms=round(elapsed, 2), error=error,
            output=output.model_dump(mode="json") if output is not None else None,
            llm_usage=list(ctx.llm_usage),
        )
        if output is not None:
            try:
                run.metrics = self.metrics(self.parse_input(data), output)
            except Exception as exc:  # metrics must never break a run
                run.metrics = {"metrics_error": str(exc)}
        return output, run

    def compare(self, data: Any, variants: Optional[List[Variant]] = None, ctx: Optional[RunContext] = None) -> Comparison:
        ctx = ctx or RunContext()
        variants = [v if isinstance(v, Variant) else Variant.model_validate(v) for v in (variants or [])]
        variants = variants or self.default_variants(ctx)
        runs: List[EngineRun] = []
        outputs: List[Optional[BaseModel]] = []
        for i, variant in enumerate(variants):
            ctx.progress(i / max(1, len(variants)), f"Движок {variant.engine}")
            ctx.log(f"Запуск варианта {i + 1}/{len(variants)}: {variant.engine}"
                    + (f" (провайдер {variant.provider_id})" if variant.provider_id else ""))
            out, run = self.run_timed(data, variant, ctx)
            runs.append(run)
            outputs.append(out)
            ctx.log(f"{variant.engine}: {'успешно' if run.ok else 'ошибка: ' + (run.error or '')} за {run.elapsed_ms:.0f} мс",
                    "info" if run.ok else "warning")
        ctx.progress(1.0, "Сравнение завершено")
        summary = {}
        try:
            summary = self.summarize(self.parse_input(data), runs, outputs)
        except Exception as exc:
            summary = {"summary_error": str(exc)}
        fastest = min((r for r in runs if r.ok), key=lambda r: r.elapsed_ms, default=None)
        if fastest:
            summary.setdefault("fastest", fastest.engine + (f" ({fastest.provider})" if fastest.provider else ""))
        return Comparison(module=self.id, runs=runs, summary=summary)

    def default_variants(self, ctx: RunContext) -> List[Variant]:
        variants = []
        for engine in self.engines.values():
            ok, _ = engine.availability(ctx)
            if ok or engine.info.kind == EngineKind.AI:
                variants.append(Variant(engine=engine.info.id, provider_id=ctx.provider_id))
        return variants

    # -- hooks ----------------------------------------------------------------------------
    def metrics(self, data: BaseModel, output: BaseModel) -> Dict[str, Any]:
        return {}

    def summarize(self, data: BaseModel, runs: List[EngineRun], outputs: List[Optional[BaseModel]]) -> Dict[str, Any]:
        return {}

    # -- description (API + docs) ------------------------------------------------------------
    def describe(self, ctx: Optional[RunContext] = None) -> Dict[str, Any]:
        ctx = ctx or RunContext()
        engines = []
        for e in self.engines.values():
            ok, reason = e.availability(ctx)
            engines.append({**e.info.model_dump(mode="json"), "available": ok, "unavailable_reason": reason or None,
                            "default": e.info.id == self.default_engine})
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "depends_on": list(self.depends_on),
            "input_schema": self.Input.model_json_schema(),
            "output_schema": self.Output.model_json_schema(),
            "engines": engines,
        }


def _provider_name(provider_id: Optional[int]) -> Optional[str]:
    try:
        from app.ai.registry import provider_label

        return provider_label(provider_id)
    except Exception:
        return None
