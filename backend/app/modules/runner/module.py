"""Module «Тестирующая система» (code_runner): compile + run code on tests, contest-style report."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.config import settings
from app.core.languages import LANGUAGES, get_language, language_status
from app.modules.base import Engine, EngineInfo, EngineKind, IntelligentModule, ModuleError, RunContext

from .executor import VERDICT_TITLES, Program, run_many, verdict_for

PREVIEW = 400


class TestInput(BaseModel):
    __test__ = False  # not a pytest test class

    idx: int = Field(description="Номер теста")
    input: str = Field(description="Входные данные")
    expected: Optional[str] = Field(None, description="Ожидаемый вывод (если не задан — только запуск)")
    category: str = ""


class RunnerInput(BaseModel):
    language: str = Field(description="Язык: python | cpp | java | javascript")
    source: str = Field(description="Исходный код программы")
    tests: List[TestInput] = Field(description="Набор тестов")
    time_limit_ms: int = Field(2000, description="Ограничение времени на тест, мс")
    memory_limit_mb: int = Field(256, description="Ограничение памяти, МБ")
    include_io: bool = Field(True, description="Возвращать фрагменты ввода/вывода для каждого теста")


class TestOutcome(BaseModel):
    __test__ = False  # not a pytest test class

    idx: int = Field(description="Номер теста")
    verdict: str = Field(description="OK, WA, TLE, MLE, RE, CE, SE")
    verdict_title: str = Field(description="Вердикт по-русски")
    time_ms: float = Field(description="Процессорное время, мс")
    wall_ms: float = Field(description="Реальное время, мс")
    memory_kb: int = Field(description="Пиковая память (RSS), КБ")
    message: str = Field("", description="Пояснение (что не совпало, сообщение об ошибке)")
    category: str = Field("", description="Категория теста")
    input_preview: Optional[str] = None
    expected_preview: Optional[str] = None
    actual_preview: Optional[str] = None


class RunReport(BaseModel):
    language: str = Field(description="Язык программы")
    engine: str = Field(description="Движок тестирующей системы")
    compiled: bool = Field(description="Программа скомпилирована")
    compile_ms: float = Field(0, description="Время компиляции, мс")
    compile_output: str = Field("", description="Сообщения компилятора")
    verdict: str = Field(description="Итог: OK если все тесты пройдены, иначе вердикт первого непройденного")
    passed: int = Field(description="Пройдено тестов")
    total: int = Field(description="Всего тестов")
    percent: float = Field(description="Процент пройденных тестов")
    max_time_ms: float = Field(0, description="Максимальное CPU-время теста, мс")
    max_memory_kb: int = Field(0, description="Максимальная память, КБ")
    total_time_ms: float = Field(0, description="Суммарное время всех тестов, мс")
    elapsed_ms: float = Field(0, description="Время всего прогона, мс")
    results: List[TestOutcome] = Field(default_factory=list, description="Результат каждого теста")


def _preview(text: Optional[str]) -> Optional[str]:
    if text is None:
        return None
    return text if len(text) <= PREVIEW else text[:PREVIEW] + f"… (ещё {len(text) - PREVIEW} симв.)"


def summarize_outcomes(data: RunnerInput, engine: str, outcomes: List[TestOutcome], compile_ms: float,
                       compile_output: str, started: float) -> RunReport:
    outcomes.sort(key=lambda o: o.idx)
    passed = sum(1 for o in outcomes if o.verdict == "OK")
    total = len(outcomes)
    first_bad = next((o.verdict for o in outcomes if o.verdict != "OK"), "OK")
    return RunReport(
        language=data.language, engine=engine, compiled=True, compile_ms=round(compile_ms, 1),
        compile_output=compile_output, verdict=first_bad if total else "OK", passed=passed, total=total,
        percent=round(100.0 * passed / total, 1) if total else 0.0,
        max_time_ms=max((o.time_ms for o in outcomes), default=0),
        max_memory_kb=max((o.memory_kb for o in outcomes), default=0),
        total_time_ms=round(sum(o.wall_ms for o in outcomes), 1),
        elapsed_ms=round((time.perf_counter() - started) * 1000, 1), results=outcomes,
    )


def run_locally(data: RunnerInput, ctx: RunContext, engine_id: str = "local") -> RunReport:
    started = time.perf_counter()
    try:
        lang = get_language(data.language)
    except KeyError:
        raise ModuleError(f"Язык «{data.language}» не поддерживается") from None
    ok, why = language_status(lang.id)
    if not ok:
        raise ModuleError(f"{lang.title} недоступен на сервере: {why}")
    with Program(lang, data.source) as program:
        ctx.progress(0.02, "Компиляция")
        comp = program.compile()
        if not comp.ok:
            ctx.log("Ошибка компиляции", "error")
            return RunReport(
                language=data.language, engine=engine_id, compiled=False, compile_ms=round(comp.elapsed_ms, 1),
                compile_output=comp.output, verdict="CE", passed=0, total=len(data.tests), percent=0.0,
                elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
            )
        ctx.log(f"Компиляция: {comp.elapsed_ms:.0f} мс" if lang.compile else "Синтаксис проверен")
        total = len(data.tests)
        done = [0]
        lock = threading.Lock()
        outcomes: List[TestOutcome] = []

        def on_done(i: int, res) -> None:
            t = data.tests[i]
            verdict, message = verdict_for(res, t.expected, data.time_limit_ms, data.memory_limit_mb)
            outcome = TestOutcome(
                idx=t.idx, verdict=verdict, verdict_title=VERDICT_TITLES[verdict], time_ms=round(res.cpu_ms, 1),
                wall_ms=round(res.wall_ms, 1), memory_kb=res.max_rss_kb, message=message, category=t.category,
                input_preview=_preview(t.input) if data.include_io else None,
                expected_preview=_preview(t.expected) if data.include_io else None,
                actual_preview=_preview(res.stdout) if data.include_io else None,
            )
            with lock:
                outcomes.append(outcome)
                done[0] += 1
                ctx.progress(0.05 + 0.95 * done[0] / max(1, total), f"Тест {done[0]}/{total}")

        run_many(program, [t.input for t in data.tests], data.time_limit_ms, data.memory_limit_mb,
                 workers=settings.runner_workers, on_done=on_done)
    return summarize_outcomes(data, engine_id, outcomes, comp.elapsed_ms, comp.output, started)


class LocalEngine(Engine):
    info = EngineInfo(
        id="local", kind=EngineKind.TOOL, title="Локальная песочница (subprocess + rlimit)",
        description=(
            "Программа компилируется один раз и запускается на каждом тесте отдельным процессом с лимитами "
            "CPU-времени, памяти и размера вывода. Время и пиковая память берутся из rusage (wait4), как в "
            "системах олимпиадного программирования. Тесты выполняются параллельно."
        ),
        libraries=["subprocess", "resource", "компиляторы g++/javac, node, python"],
        pros=["Быстро: нет накладных расходов на контейнеры", "Точные замеры времени и памяти"],
        cons=["Слабая изоляция — на сервере использовать только для доверенного кода или внутри контейнера"],
    )

    def run(self, data: RunnerInput, ctx: RunContext) -> RunReport:
        return run_locally(data, ctx, "local")


_docker_cache: Dict[str, Any] = {"t": 0.0, "ok": False, "why": ""}


def docker_status() -> (bool, str):
    now = time.time()
    if now - _docker_cache["t"] < 60:
        return _docker_cache["ok"], _docker_cache["why"]
    ok, why = False, ""
    if not shutil.which("docker"):
        why = "не установлен Docker CLI"
    else:
        try:
            res = subprocess.run(["docker", "image", "inspect", settings.docker_sandbox_image],
                                 capture_output=True, text=True, timeout=10)
            ok = res.returncode == 0
            why = "" if ok else f"нет образа {settings.docker_sandbox_image} (соберите: docker compose build)"
        except Exception as exc:
            why = f"Docker недоступен: {exc}"
    _docker_cache.update(t=now, ok=ok, why=why)
    return ok, why


class DockerEngine(Engine):
    info = EngineInfo(
        id="docker", kind=EngineKind.TOOL, title="Изолированный контейнер Docker",
        description=(
            "Все тесты выполняются внутри одноразового контейнера без сети, с ограничением памяти, CPU и числа "
            "процессов. Внутри работает тот же судья, что и в локальной песочнице."
        ),
        libraries=["Docker", "образ ai-modules"],
        pros=["Надёжная изоляция недоверенного кода (сгенерированного ИИ)", "Одинаковое окружение везде"],
        cons=["+0,5–2 с на запуск контейнера", "Нужен Docker и собранный образ", "Нет прогресса по отдельным тестам"],
    )

    def availability(self, ctx: RunContext):
        return docker_status()

    def run(self, data: RunnerInput, ctx: RunContext) -> RunReport:
        started = time.perf_counter()
        payload = data.model_dump()
        cmd = [
            "docker", "run", "--rm", "-i", "--network", "none",
            "--memory", f"{data.memory_limit_mb + 256}m", "--cpus", "2", "--pids-limit", "256",
            "--tmpfs", "/tmp:exec,size=128m", "-e", "RUNNER_WORKERS=2",
            settings.docker_sandbox_image, "python", "-m", "app.modules.runner.harness",
        ]
        ctx.progress(0.05, "Запуск контейнера")
        timeout = 60 + len(data.tests) * (data.time_limit_ms / 1000 * 3 + 1)
        try:
            res = subprocess.run(cmd, input=json.dumps(payload), capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise ModuleError("Контейнер не уложился в общее время прогона") from None
        if res.returncode != 0:
            raise ModuleError(f"Ошибка контейнера: {(res.stderr or res.stdout)[-500:]}")
        report = RunReport.model_validate_json(res.stdout.strip().splitlines()[-1])
        report.engine = "docker"
        report.elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
        ctx.progress(1.0, "Готово")
        return report


class RunnerModule(IntelligentModule):
    id = "code_runner"
    title = "Тестирующая система"
    description = (
        "Компилирует и запускает программу на наборе тестов с ограничениями времени и памяти, сравнивает вывод "
        "с эталоном (числа — с допуском 1e-6) и формирует отчёт как в контестах: вердикт, время, память и процент "
        "пройденных тестов."
    )
    Input = RunnerInput
    Output = RunReport
    depends_on: List[str] = []
    default_engine = "local"

    def __init__(self) -> None:
        super().__init__()
        self.register(LocalEngine())
        self.register(DockerEngine())

    def metrics(self, data: RunnerInput, output: RunReport) -> Dict[str, Any]:
        return {"verdict": output.verdict, "passed_percent": output.percent, "max_time_ms": output.max_time_ms,
                "max_memory_kb": output.max_memory_kb, "elapsed_ms": output.elapsed_ms}

    def summarize(self, data, runs, outputs) -> Dict[str, Any]:
        verdicts = {}
        for run, out in zip(runs, outputs):
            if out is not None:
                verdicts[run.engine] = [r.verdict for r in out.results]
        same = len({tuple(v) for v in verdicts.values()}) <= 1
        return {"same_verdicts": same, "languages": list(LANGUAGES)}
