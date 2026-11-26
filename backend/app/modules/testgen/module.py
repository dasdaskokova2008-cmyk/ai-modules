"""Module «Генерация тестов» (test_generator)."""
from __future__ import annotations

import random
import threading
import time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator

from app.config import settings
from app.core.inputspec import InputSpec, SpecError, parse_input, parse_spec, render
from app.core.languages import get_language, language_status
from app.modules.base import Engine, EngineInfo, EngineKind, IntelligentModule, ModuleError, RunContext
from app.modules.runner.executor import Program, run_many, verdict_for

from .generator import Case, CaseSet, boundary_cases, hypothesis_cases, iter_categories, random_cases

STAGES = [
    ("spec", "Анализ формата входных данных"),
    ("generate", "Генерация входных данных"),
    ("compile", "Компиляция эталонного решения"),
    ("expected", "Вычисление ожидаемых ответов"),
]


class TestGenInput(BaseModel):
    __test__ = False  # not a pytest test class

    statement: str = Field(description="Условие задачи")
    reference_code: str = Field(description="Эталонное решение")
    reference_language: str = Field("python", description="Язык эталонного решения")
    input_spec: Optional[str] = Field(None, description="Спецификация входных данных (если пусто — определяется автоматически)")
    spec_engine: str = Field("heuristic", description="Движок модуля spec_analyzer, если спецификация не задана")
    count: int = Field(100, ge=1, le=500, description="Сколько тестов сгенерировать")
    time_limit_ms: int = Field(2000, description="Ограничение времени эталона на тест, мс")
    memory_limit_mb: int = Field(256, description="Ограничение памяти, МБ")
    seed: int = Field(42, description="Зерно генератора случайных чисел (воспроизводимость)")
    mutation_analysis: bool = Field(False, description="Оценить силу набора мутационным анализом (только Python)")


class GeneratedTest(BaseModel):
    input: str = Field(description="Входные данные теста")
    expected: str = Field(description="Ожидаемый вывод (получен запуском эталона)")
    category: str = Field(description="Категория теста (граница, массив, случайные, ИИ: …)")
    description: str = Field("", description="Что проверяет тест")
    source: str = Field("", description="Кто создал вход: boundary | hypothesis | random | llm")


class TestSuite(BaseModel):
    __test__ = False  # not a pytest test class

    engine: str = Field(description="Движок генерации")
    spec: str = Field(description="Использованная спецификация входных данных")
    spec_source: str = Field(description="manual | heuristic | llm")
    tests: List[GeneratedTest] = Field(description="Сгенерированные тесты")
    stats: Dict[str, Any] = Field(default_factory=dict, description="Статистика: сгенерировано, исключено, по категориям, время")
    warnings: List[str] = Field(default_factory=list, description="Предупреждения (исключённые тесты, нехватка входов)")


# ------------------------------------------------------------------------------------- pipeline


def resolve_spec(data: TestGenInput, ctx: RunContext) -> (InputSpec, str, str):
    ctx.stage("spec", "running")
    if data.input_spec and data.input_spec.strip():
        try:
            spec = parse_spec(data.input_spec)
        except SpecError as exc:
            ctx.stage("spec", "failed", str(exc))
            raise ModuleError(f"Ошибка в спецификации входных данных: {exc}") from None
        ctx.stage("spec", "done", "задана вручную")
        return spec, data.input_spec.strip(), "manual"
    from app.modules.specs.module import SpecAnalyzerModule

    ctx.log(f"Спецификация не задана — определяю движком «{data.spec_engine}»")
    try:
        result = SpecAnalyzerModule().run(
            {"statement": data.statement, "reference_code": data.reference_code,
             "reference_language": data.reference_language}, data.spec_engine, ctx,
        )
    except ModuleError as exc:
        ctx.stage("spec", "failed", exc.message)
        raise
    for note in result.notes:
        ctx.log(note, "warning")
    ctx.log("Спецификация:\n" + result.spec)
    ctx.stage("spec", "done", f"{data.spec_engine}, уверенность {result.confidence:.0%}")
    return parse_spec(result.spec), result.spec, data.spec_engine


def compute_expected(data: TestGenInput, cases: List[Case], ctx: RunContext, warnings: List[str]) -> List[GeneratedTest]:
    try:
        lang = get_language(data.reference_language)
    except KeyError:
        raise ModuleError(f"Язык эталона «{data.reference_language}» не поддерживается") from None
    ok, why = language_status(lang.id)
    if not ok:
        raise ModuleError(f"{lang.title} недоступен на сервере: {why}")
    ctx.stage("compile", "running")
    with Program(lang, data.reference_code) as program:
        comp = program.compile()
        if not comp.ok:
            ctx.stage("compile", "failed", "ошибка компиляции")
            raise ModuleError("Эталонное решение не компилируется:\n" + comp.output[-1500:])
        ctx.stage("compile", "done", f"{comp.elapsed_ms:.0f} мс")
        ctx.stage("expected", "running")
        done = [0]
        lock = threading.Lock()

        def on_done(i: int, _res) -> None:
            with lock:
                done[0] += 1
                ctx.progress(0.5 + 0.5 * done[0] / len(cases), f"Эталон: тест {done[0]}/{len(cases)}")

        results = run_many(program, [c.input for c in cases], data.time_limit_ms * 2, data.memory_limit_mb,
                           workers=settings.runner_workers, on_done=on_done)
    tests: List[GeneratedTest] = []
    failures = 0
    for case, res in zip(cases, results):
        verdict, message = verdict_for(res, None, data.time_limit_ms * 2, data.memory_limit_mb)
        if verdict != "OK":
            failures += 1
            if failures <= 5:
                warnings.append(f"Эталон не справился с тестом «{case.description}» ({verdict}: {message[:120]}) — тест исключён")
            continue
        tests.append(GeneratedTest(input=case.input, expected=res.stdout.strip() + "\n", category=case.category,
                                   description=case.description, source=case.source))
    if failures > 5:
        warnings.append(f"… всего исключено тестов из-за ошибок эталона: {failures}")
    if not tests:
        ctx.stage("expected", "failed", "эталон не прошёл ни одного теста")
        raise ModuleError("Эталонное решение завершилось с ошибкой на всех сгенерированных тестах — проверьте эталон и спецификацию")
    empty = sum(1 for t in tests if not t.expected.strip())
    if empty:
        warnings.append(f"На {empty} тестах эталон ничего не вывел")
    ctx.stage("expected", "done", f"{len(tests)} тестов, исключено {failures}")
    return tests


def finish(engine: str, data: TestGenInput, spec_text: str, spec_source: str, cases: CaseSet,
           tests: List[GeneratedTest], warnings: List[str], started: float, extra: Dict[str, Any]) -> TestSuite:
    stats = {
        "requested": data.count, "generated": len(cases.cases), "kept": len(tests),
        "discarded": len(cases.cases) - len(tests), "duplicates_skipped": cases.duplicates,
        "by_category": iter_categories(tests), "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
        **extra,
    }
    if len(tests) < data.count:
        warnings.append(f"Получено {len(tests)} тестов из {data.count}: различных допустимых входов меньше, "
                        "чем запрошено, или часть тестов исключена")
    return TestSuite(engine=engine, spec=spec_text, spec_source=spec_source, tests=tests, stats=stats, warnings=warnings)


class HypothesisEngine(Engine):
    info = EngineInfo(
        id="hypothesis", kind=EngineKind.LIBRARY, title="Граничные значения + Hypothesis",
        description=(
            "Классический тест-дизайн по спецификации: анализ граничных значений (min/max/0/±1 по каждой переменной "
            "и их комбинации), классы эквивалентности, особые массивы (один элемент, отсортированный, обратный, "
            "одинаковые элементы, чередование, максимальный размер) и строки. Остальное добирается случайными "
            "данными библиотеки property-based тестирования Hypothesis."
        ),
        libraries=["hypothesis", "random"],
        pros=["Гарантированно покрывает границы и крайние размеры", "Воспроизводимо (seed), бесплатно, секунды",
              "Все тесты валидны по спецификации"],
        cons=["Не знает смысла задачи (особые случаи из условия)", "Качество зависит от точности спецификации"],
    )

    def run(self, data: TestGenInput, ctx: RunContext) -> TestSuite:
        started = time.perf_counter()
        warnings: List[str] = []
        spec, spec_text, spec_source = resolve_spec(data, ctx)
        ctx.stage("generate", "running")
        rng = random.Random(data.seed)
        cases = CaseSet(data.count)
        boundary_cases(spec, rng, cases)
        n_boundary = len(cases.cases)
        ctx.log(f"Граничные и особые случаи: {n_boundary}")
        ctx.progress(0.2, f"Сгенерировано {n_boundary}/{data.count}")
        hypothesis_cases(spec, data.count, data.seed, cases,
                         on_progress=lambda n: ctx.progress(0.2 + 0.25 * n / data.count, f"Сгенерировано {n}/{data.count}"))
        random_cases(spec, rng, cases, attempts=data.count * 5)
        ctx.log(f"Случайные (Hypothesis): {len(cases.cases) - n_boundary}")
        ctx.stage("generate", "done", f"{len(cases.cases)} входов")
        tests = compute_expected(data, cases.cases, ctx, warnings)
        return finish(self.info.id, data, spec_text, spec_source, cases, tests, warnings, started,
                      {"boundary_cases": n_boundary})


class _AiCase(BaseModel):
    input: str
    category: str = "ИИ"
    description: str = ""


class _AiCases(BaseModel):
    tests: List[_AiCase]

    @model_validator(mode="before")
    @classmethod
    def _accept_variants(cls, data):
        """Models name the list differently ("tests", "test_cases", a bare list, …) — accept all of them."""
        if isinstance(data, list):
            data = {"tests": data}
        if isinstance(data, dict) and "tests" not in data:
            for value in data.values():
                if isinstance(value, list):
                    data = {"tests": value}
                    break
        if isinstance(data, dict) and isinstance(data.get("tests"), list):
            fixed = []
            for item in data["tests"]:
                if isinstance(item, str):
                    item = {"input": item}
                if isinstance(item, dict) and "input" not in item:
                    for key in ("stdin", "in", "data", "test"):
                        if key in item:
                            item = {**item, "input": item[key]}
                            break
                if isinstance(item, dict) and isinstance(item.get("input"), (list, dict)):
                    continue
                fixed.append(item)
            return {"tests": fixed}
        return data


def _parse_ai_cases(text: str, ctx: RunContext) -> _AiCases:
    from pydantic import ValidationError

    from app.ai.llm import extract_json, extract_json_objects

    try:
        answer = _AiCases.model_validate(extract_json(text))
        if len(answer.tests) > 1:
            return answer
    except (ValueError, ValidationError):
        pass
    salvaged = [o for o in extract_json_objects(text) if "input" in o and isinstance(o.get("input"), str)]
    if salvaged:
        ctx.log(f"Ответ ИИ — не вполне корректный JSON; извлечено тестов: {len(salvaged)}", "warning")
    return _AiCases.model_validate({"tests": salvaged})


class LlmEngine(Engine):
    info = EngineInfo(
        id="llm", kind=EngineKind.AI, title="ИИ: корнер-кейсы + Hypothesis",
        description=(
            "Модель ИИ читает условие и эталон и предлагает до 25 особых (корнер) случаев с объяснением. Каждый "
            "вход проверяется на соответствие спецификации и приводится к каноническому виду; недопустимые "
            "отбрасываются. Оставшиеся тесты добираются случайными данными Hypothesis."
        ),
        libraries=["внешний ИИ через API", "hypothesis"],
        pros=["Находит смысловые особые случаи из условия (например, «все числа отрицательные»)",
              "Даёт понятные описания тестов"],
        cons=["Часть предложенных входов бывает недопустимой", "Дольше и расходует квоту",
              "Не гарантирует перебор всех границ"],
    )

    def availability(self, ctx: RunContext):
        from app.ai.llm import ai_availability

        return ai_availability(ctx)

    def run(self, data: TestGenInput, ctx: RunContext) -> TestSuite:
        from app.ai.llm import ask_text, render as render_prompt

        started = time.perf_counter()
        warnings: List[str] = []
        spec, spec_text, spec_source = resolve_spec(data, ctx)
        ctx.stage("generate", "running")
        cases = CaseSet(data.count)
        wanted = min(25, max(5, data.count // 3))
        ctx.log(f"Запрашиваю у ИИ до {wanted} особых случаев")
        text, _ = ask_text(
            ctx, render_prompt("testgen", count=wanted),
            render_prompt("testgen_user", statement=data.statement, code=data.reference_code,
                          language=data.reference_language, spec=spec_text),
            max_tokens=12000, temperature=0.4, json_mode=True,
        )
        answer = _parse_ai_cases(text, ctx)
        if not answer.tests:
            warnings.append("ИИ не предложил ни одного теста — набор составлен из случайных данных")
        invalid = 0
        for item in answer.tests:
            try:
                text = render(spec, parse_input(spec, item.input))
            except ValueError as exc:
                invalid += 1
                if invalid <= 3:
                    warnings.append(f"ИИ предложил недопустимый вход ({exc}) — отброшен")
                continue
            cases.add(text, f"ИИ: {item.category}"[:60], item.description[:300], "llm")
        n_ai = len(cases.cases)
        ctx.log(f"Принято тестов от ИИ: {n_ai}, отброшено недопустимых: {invalid}")
        ctx.progress(0.3, f"Сгенерировано {n_ai}/{data.count}")
        hypothesis_cases(spec, data.count, data.seed, cases,
                         on_progress=lambda n: ctx.progress(0.3 + 0.2 * n / data.count, f"Сгенерировано {n}/{data.count}"))
        random_cases(spec, random.Random(data.seed), cases, attempts=data.count * 5)
        ctx.stage("generate", "done", f"{len(cases.cases)} входов, из них от ИИ — {n_ai}")
        tests = compute_expected(data, cases.cases, ctx, warnings)
        return finish(self.info.id, data, spec_text, spec_source, cases, tests, warnings, started,
                      {"ai_cases": n_ai, "ai_invalid": invalid})


class TestGeneratorModule(IntelligentModule):
    __test__ = False  # not a pytest test class

    id = "test_generator"
    title = "Генерация тестов"
    description = (
        "По условию, эталонному решению и спецификации входных данных генерирует набор тестов (по умолчанию 100), "
        "покрывающий граничные и особые случаи. Ожидаемые ответы всегда вычисляются запуском эталонного решения, "
        "тесты, на которых эталон падает или не укладывается во время, исключаются."
    )
    Input = TestGenInput
    Output = TestSuite
    depends_on = ["spec_analyzer", "code_runner"]
    default_engine = "hypothesis"

    def __init__(self) -> None:
        super().__init__()
        self.register(HypothesisEngine())
        self.register(LlmEngine())

    def metrics(self, data: TestGenInput, output: TestSuite) -> Dict[str, Any]:
        sizes = [len(t.input) for t in output.tests]
        metrics: Dict[str, Any] = {
            "tests": len(output.tests), "categories": len(output.stats.get("by_category", {})),
            "unique_outputs": len({t.expected for t in output.tests}),
            "max_input_chars": max(sizes) if sizes else 0, "discarded": output.stats.get("discarded", 0),
        }
        if data.mutation_analysis:
            from .mutation import mutation_score

            score = mutation_score(data.reference_code, data.reference_language,
                                   [t.model_dump() for t in output.tests], data.time_limit_ms, data.memory_limit_mb)
            if score:
                metrics["mutation_score"] = score["score"]
                metrics["mutants_killed"] = f"{score['killed']}/{score['mutants']}"
                metrics["surviving_mutants"] = score["survivors"]
        return metrics

    def summarize(self, data, runs, outputs) -> Dict[str, Any]:
        inputs = {r.engine: {t.input for t in o.tests} for r, o in zip(runs, outputs) if o is not None}
        names = list(inputs)
        overlap = {}
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                union = inputs[a] | inputs[b]
                overlap[f"{a} ↔ {b}"] = round(len(inputs[a] & inputs[b]) / len(union), 3) if union else 1.0
        return {"input_overlap_jaccard": overlap}
