"""Module «Перевод псевдокода в язык программирования» (code_translator)."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.inputspec import SpecError, parse_spec, type_hints
from app.core.languages import LANGUAGES, get_language, language_status
from app.core.pseudo import PseudocodeError, parse_program
from app.modules.base import Engine, EngineInfo, EngineKind, IntelligentModule, ModuleError, RunContext
from app.modules.runner.executor import Program

from .emitters import emit
from app.core.typeinfer import infer


class TranslatorInput(BaseModel):
    pseudocode: str = Field(description="Псевдокод (результат модуля генерации псевдокода)")
    language: str = Field(description="Целевой язык: python | cpp | java | javascript")
    input_spec: Optional[str] = Field(None, description="Спецификация входных данных задачи — подсказка типов")
    tests: Optional[List[Dict[str, Any]]] = Field(
        None, description="Необязательно (для сравнения): тесты {input, expected}, на которых проверить результат"
    )


class TranslationResult(BaseModel):
    language: str = Field(description="Язык программы")
    engine: str = Field(description="Движок перевода")
    code: str = Field(description="Сгенерированный исходный код")
    compiled: bool = Field(description="Код успешно скомпилирован/прошёл проверку синтаксиса")
    compile_output: str = Field("", description="Сообщения компилятора")
    compile_ms: float = Field(0, description="Время компиляции/проверки, мс")
    lines: int = Field(0, description="Строк кода")
    types: Dict[str, str] = Field(default_factory=dict, description="Выведенные типы переменных")
    notes: List[str] = Field(default_factory=list, description="Замечания (переименованные переменные и т. п.)")


def _language(lang_id: str):
    try:
        lang = get_language(lang_id)
    except KeyError:
        raise ModuleError(f"Язык «{lang_id}» не поддерживается. Доступны: {', '.join(LANGUAGES)}") from None
    return lang


def compile_check(lang_id: str, code: str):
    lang = _language(lang_id)
    ok, why = language_status(lang.id)
    if not ok:
        return False, f"{lang.title} недоступен на сервере: {why}", 0.0
    with Program(lang, code) as program:
        res = program.compile()
    return res.ok, res.output, res.elapsed_ms


def _hints(spec_text: Optional[str], ctx: RunContext) -> Dict[str, str]:
    if not spec_text:
        return {}
    try:
        return type_hints(parse_spec(spec_text))
    except SpecError as exc:
        ctx.log(f"Спецификация входных данных не разобрана, подсказки типов не используются: {exc}", "warning")
        return {}


class TranspilerEngine(Engine):
    info = EngineInfo(
        id="transpiler", kind=EngineKind.LIBRARY, title="AST-транслятор + компилятор",
        description=(
            "Псевдокод разбирается в синтаксическое дерево, выводятся типы переменных (int/real/str/bool), затем "
            "генераторы для каждого языка строят код по шаблонам. Результат проверяется настоящим компилятором "
            "(g++, javac, node --check, py_compile)."
        ),
        libraries=["собственный парсер псевдокода", "g++ / javac / node / python как инструменты проверки"],
        pros=["Точно сохраняет семантику (div/mod, ввод по токенам, границы цикла)", "Мгновенно и бесплатно",
              "Одинаковый результат при каждом запуске"],
        cons=["Код шаблонный, без «человеческих» оптимизаций", "Только конструкции языка псевдокода"],
    )

    def run(self, data: TranslatorInput, ctx: RunContext) -> TranslationResult:
        lang = _language(data.language)
        try:
            program = parse_program(data.pseudocode)
        except PseudocodeError as exc:
            raise ModuleError(f"Псевдокод не разобран: {exc}") from None
        types = infer(program, _hints(data.input_spec, ctx))
        code, notes = emit(program, lang.id, types)
        ok, output, ms = compile_check(lang.id, code)
        all_types = {**types.scalars, **{f"{k}[]": v for k, v in types.arrays.items()}}
        return TranslationResult(
            language=lang.id, engine=self.info.id, code=code, compiled=ok, compile_output=output,
            compile_ms=round(ms, 1), lines=code.count("\n") + 1, types=all_types, notes=notes,
        )


class LlmEngine(Engine):
    info = EngineInfo(
        id="llm", kind=EngineKind.AI, title="ИИ-переводчик",
        description=(
            "Модель ИИ получает псевдокод, правила его семантики и соглашения о вводе/выводе и пишет программу на "
            "выбранном языке. Результат проходит ту же проверку компилятором."
        ),
        libraries=["httpx", "внешний ИИ через API"],
        pros=["Идиоматичный, читаемый код", "Легко добавить новый язык"],
        cons=["Может исказить семантику (div/mod, границы цикла)", "Не детерминирован", "Расходует квоту"],
    )

    def availability(self, ctx: RunContext):
        from app.ai.llm import ai_availability

        return ai_availability(ctx)

    def run(self, data: TranslatorInput, ctx: RunContext) -> TranslationResult:
        from app.ai.llm import ask_text, extract_code, render

        lang = _language(data.language)
        system = render("translator", language=lang.title)
        user = render("translator_user", language=lang.title, pseudocode=data.pseudocode, spec=data.input_spec or "")
        text, _ = ask_text(ctx, system, user, max_tokens=8000, temperature=0.1)
        code = extract_code(text)
        ok, output, ms = compile_check(lang.id, code)
        return TranslationResult(
            language=lang.id, engine=self.info.id, code=code, compiled=ok, compile_output=output,
            compile_ms=round(ms, 1), lines=code.count("\n") + 1,
        )


class TranslatorModule(IntelligentModule):
    id = "code_translator"
    title = "Перевод псевдокода в код"
    description = (
        "Преобразует проверенный псевдокод в программу на выбранном языке (Python, C++, Java, JavaScript) и "
        "проверяет, что она компилируется. Сохраняет семантику псевдокода: целочисленные div/mod, вещественное "
        "деление, ввод по словам, включительные границы цикла «для»."
    )
    Input = TranslatorInput
    Output = TranslationResult
    depends_on = ["pseudocode_generator", "code_runner"]
    default_engine = "transpiler"

    def __init__(self) -> None:
        super().__init__()
        self.register(TranspilerEngine())
        self.register(LlmEngine())

    def metrics(self, data: TranslatorInput, output: TranslationResult) -> Dict[str, Any]:
        metrics: Dict[str, Any] = {"compiled": output.compiled, "lines": output.lines}
        if data.tests and output.compiled:
            from app.modules.runner.module import RunnerInput, run_locally

            tests = [{"idx": i + 1, "input": t["input"], "expected": t.get("expected")} for i, t in enumerate(data.tests[:50])]
            report = run_locally(RunnerInput(language=output.language, source=output.code, tests=tests, include_io=False),
                                 RunContext())
            metrics.update({"tests_passed_percent": report.percent, "tests_verdict": report.verdict,
                            "tests_max_time_ms": report.max_time_ms})
        return metrics

    def summarize(self, data, runs, outputs) -> Dict[str, Any]:
        return {"compiled": {r.engine: bool(r.output and r.output.get("compiled")) for r in runs}}
