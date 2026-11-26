"""Module «Анализ формата входных данных» (spec_analyzer)."""
from __future__ import annotations

from typing import Any, Dict, List

from pydantic import BaseModel, Field, field_validator

from app.core.inputspec import SpecError, format_spec, parse_spec
from app.modules.base import Engine, EngineInfo, EngineKind, IntelligentModule, ModuleError, RunContext

from .heuristic import HeuristicError, analyze_code, build_spec


class SpecInput(BaseModel):
    statement: str = Field(description="Условие задачи")
    reference_code: str = Field(description="Эталонное решение")
    reference_language: str = Field("python", description="Язык эталонного решения")


class SpecVariable(BaseModel):
    name: str
    type: str
    lo: float
    hi: float
    length: Any = None


class SpecResult(BaseModel):
    engine: str = Field(description="Движок, который получил результат")
    spec: str = Field(description="Спецификация входных данных на языке InputSpec")
    variables: List[SpecVariable] = Field(default_factory=list, description="Переменные: имя, тип, границы, длина массива")
    confidence: float = Field(description="Уверенность движка, 0..1")
    notes: List[str] = Field(default_factory=list, description="Замечания: что взято по умолчанию и т. п.")


def _result(engine: str, spec_text: str, confidence: float, notes: List[str]) -> SpecResult:
    try:
        spec = parse_spec(spec_text)
    except SpecError as exc:
        raise ModuleError(f"Получена некорректная спецификация: {exc}") from None
    variables = [SpecVariable(name=v.name, type=v.type, lo=v.lo, hi=v.hi,
                              length=list(v.length) if isinstance(v.length, tuple) else v.length)
                 for v in spec.all_vars()]
    return SpecResult(engine=engine, spec=format_spec(spec), variables=variables, confidence=confidence, notes=notes)


class HeuristicEngine(Engine):
    info = EngineInfo(
        id="heuristic", kind=EngineKind.LIBRARY, title="Анализ кода (ast) + регулярные выражения",
        description=(
            "Структура ввода восстанавливается из эталонного кода: для Python — синтаксическое дерево (модуль ast: "
            "input(), map(int, …split()), циклы чтения), для C++/Java — шаблоны cin/scanf/Scanner. Диапазоны значений "
            "извлекаются из условия регулярными выражениями («1 ≤ n ≤ 10^5», «|a| ≤ 10^9», «натуральные»)."
        ),
        libraries=["ast (стандартная библиотека)", "re"],
        pros=["Мгновенно и бесплатно", "Точно повторяет то, как эталон читает ввод"],
        cons=["Не понимает свободный текст условия", "Сложные схемы чтения (sys.stdin.read) не распознаёт"],
    )

    def run(self, data: SpecInput, ctx: RunContext) -> SpecResult:
        try:
            lines = analyze_code(data.reference_code, data.reference_language)
        except HeuristicError as exc:
            raise ModuleError(f"Эвристика не смогла определить формат ввода: {exc}. "
                              "Выберите ИИ-анализ или задайте спецификацию вручную") from None
        spec_text, notes, confidence = build_spec(lines, data.statement)
        ctx.log(f"Эвристика: найдено строк ввода — {len(lines)}, уверенность {confidence:.0%}")
        return _result(self.info.id, spec_text, confidence, notes)


class _AiSpec(BaseModel):
    spec: str
    notes: str = ""

    @field_validator("spec")
    @classmethod
    def _valid(cls, value: str) -> str:
        try:
            parse_spec(value)
        except SpecError as exc:
            raise ValueError(f"invalid InputSpec: {exc}") from None
        return value


class LlmEngine(Engine):
    info = EngineInfo(
        id="llm", kind=EngineKind.AI, title="ИИ-анализ условия и кода",
        description=(
            "Модель ИИ читает условие и эталонный код и записывает формат ввода на языке InputSpec. Ответ "
            "проверяется парсером спецификации; при ошибке модели сообщается причина и делается повторная попытка."
        ),
        libraries=["httpx", "внешний ИИ через API"],
        pros=["Понимает условие на естественном языке", "Работает с любым языком эталона"],
        cons=["Может ошибиться в границах", "Зависит от квоты и сети"],
    )

    def availability(self, ctx: RunContext):
        from app.ai.llm import ai_availability

        return ai_availability(ctx)

    def run(self, data: SpecInput, ctx: RunContext) -> SpecResult:
        from app.ai.llm import ask_json, render

        answer, _ = ask_json(
            ctx, render("spec"),
            render("spec_user", statement=data.statement, code=data.reference_code, language=data.reference_language),
            _AiSpec, max_tokens=6000,
        )
        notes = [answer.notes] if answer.notes else []
        return _result(self.info.id, answer.spec, 0.8, notes)


class SpecAnalyzerModule(IntelligentModule):
    id = "spec_analyzer"
    title = "Анализ формата входных данных"
    description = (
        "По условию задачи и эталонному решению определяет формат и ограничения входных данных и записывает их "
        "на языке InputSpec. Спецификация нужна генератору тестов (что и в каких пределах генерировать) и "
        "транслятору (типы переменных)."
    )
    Input = SpecInput
    Output = SpecResult
    depends_on: List[str] = []
    default_engine = "heuristic"

    def __init__(self) -> None:
        super().__init__()
        self.register(HeuristicEngine())
        self.register(LlmEngine())

    def metrics(self, data: SpecInput, output: SpecResult) -> Dict[str, Any]:
        return {"variables": len(output.variables), "lines": output.spec.count("\n") + 1,
                "confidence": output.confidence}

    def summarize(self, data, runs, outputs) -> Dict[str, Any]:
        specs = {r.engine: o.spec for r, o in zip(runs, outputs) if o is not None}
        same = len(set(specs.values())) <= 1
        names = {r.engine: sorted(v.name for v in o.variables) for r, o in zip(runs, outputs) if o is not None}
        return {"identical_specs": same, "variables_by_engine": names}
