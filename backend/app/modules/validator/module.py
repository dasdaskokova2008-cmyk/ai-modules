"""Module «Проверка схемы алгоритма» (schema_validator)."""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, ValidationError

from app.core.fcj import FcjDocument, describe_for_prompt, normalize
from app.modules.base import Engine, EngineInfo, EngineKind, EngineRun, IntelligentModule, ModuleError, RunContext

from .backends import AlgorithmBackend, NetworkxBackend
from .checks import CHECKS, GraphBackend, RuleContext, SkipCheck
from .rules import CheckResult, Issue, Rule, ValidationReport, ValidatorInput, load_rules, rules_by_id


def _load_doc(data: ValidatorInput):
    try:
        return normalize(data.flowchart)
    except ValidationError as exc:
        first = exc.errors()[0]
        loc = ".".join(str(x) for x in first.get("loc", []))
        raise ModuleError(f"Схема не соответствует формату FCJ: {loc}: {first.get('msg')}") from None


def run_rules(data: ValidatorInput, backend: GraphBackend, engine_id: str, rules: Optional[List[Rule]] = None) -> ValidationReport:
    started = time.perf_counter()
    doc, notes = _load_doc(data)
    ctx = RuleContext.build(data.flowchart, doc, backend, data.input_spec)
    issues: List[Issue] = []
    checks: List[CheckResult] = []
    for rule in rules or load_rules():
        fn = CHECKS.get(rule.check)
        t0 = time.perf_counter()
        note = None
        findings = []
        status = "passed"
        try:
            if fn is None:
                raise SkipCheck("нет реализации")
            findings = fn(ctx)
        except SkipCheck as skip:
            status, note = "skipped", str(skip)
        elapsed = round((time.perf_counter() - t0) * 1000, 3)
        severities = []
        for f in findings:
            sev = f.severity or rule.severity
            severities.append(sev)
            issues.append(Issue(
                rule_id=rule.id, severity=sev, title=rule.title, message=f.message, hint=rule.hint,
                node_ids=[n for n in f.node_ids if n], edge_ids=[e for e in f.edge_ids if e],
            ))
        if status != "skipped":
            status = "failed" if "error" in severities else ("warning" if severities else "passed")
        if rule.category == "structure" and "error" in severities:
            ctx.structural_errors += 1
        checks.append(CheckResult(
            rule_id=rule.id, title=rule.title, category=rule.category, status=status,
            elapsed_ms=elapsed, issues=len(findings), note=note,
        ))
    start = ctx.start()
    stats: Dict[str, Any] = {"graph_backend": backend.name}
    try:
        stats.update(backend.stats(ctx.adj, start))
    except Exception as exc:  # stats are informative only
        stats["stats_error"] = str(exc)
    by_type: Dict[str, int] = {}
    for n in doc.nodes:
        by_type[n.type] = by_type.get(n.type, 0) + 1
    stats["by_type"] = by_type
    return _report(issues, checks, notes, stats, started, engine_id)


def _report(issues, checks, notes, stats, started, engine_id) -> ValidationReport:
    errors = sum(1 for i in issues if i.severity == "error")
    warnings = sum(1 for i in issues if i.severity == "warning")
    return ValidationReport(
        ok=errors == 0, errors=errors, warnings=warnings, issues=issues, checks=checks, notes=notes,
        stats=stats, elapsed_ms=round((time.perf_counter() - started) * 1000, 2), engine=engine_id,
    )


class RulesEngine(Engine):
    def __init__(self, info: EngineInfo, backend: GraphBackend):
        self.info = info
        self.backend = backend

    def run(self, data: ValidatorInput, ctx: RunContext) -> ValidationReport:
        return run_rules(data, self.backend, self.info.id)


# ------------------------------------------------------------------------------------------- AI


class _AiIssue(BaseModel):
    rule_id: str = "A01"
    severity: str = "warning"
    message: str
    node_ids: List[str] = Field(default_factory=list)


class _AiAnswer(BaseModel):
    issues: List[_AiIssue] = Field(default_factory=list)
    summary: str = ""


def _rules_for_prompt(rules: List[Rule]) -> str:
    lines = []
    for r in rules:
        ex = r.examples or {}
        lines.append(
            f"[{r.id}] ({r.severity}) {r.title}. {r.description} "
            f"Bad: {ex.get('bad', '-')} Good: {ex.get('good', '-')}"
        )
    return "\n".join(lines)


def ai_review(data: ValidatorInput, doc: FcjDocument, ctx: RunContext, *, rules: List[Rule], focus: str,
              extra: str = "") -> (List[Issue], str):
    from app.ai.llm import ask_json, render

    system = render("validator", rules=_rules_for_prompt(rules), focus=focus)
    user = render(
        "validator_user", statement=data.task_statement or "(не задано)", spec=data.input_spec or "",
        flowchart=describe_for_prompt(doc), extra=extra,
    )
    answer, _ = ask_json(ctx, system, user, _AiAnswer, max_tokens=8000)
    known = rules_by_id()
    node_ids = {n.id for n in doc.nodes}
    issues = []
    for it in answer.issues:
        rule = known.get(it.rule_id) or known["A01"]
        sev = it.severity if it.severity in ("error", "warning") else rule.severity
        issues.append(Issue(
            rule_id=rule.id, severity=sev, title=rule.title, message=it.message.strip()[:500], hint=rule.hint,
            node_ids=[n for n in it.node_ids if n in node_ids], source="ai",
        ))
    return issues, answer.summary


class LlmEngine(Engine):
    info = EngineInfo(
        id="llm", kind=EngineKind.AI, title="ИИ: проверка по обучающим правилам",
        description=(
            "Модель ИИ получает обучающие правила (rules.yaml) с примерами и описание схемы и сама ищет нарушения, "
            "в том числе смысловые (соответствие условию задачи)."
        ),
        libraries=["httpx", "внешний ИИ через API"],
        pros=["Понимает смысл задачи и подписи «как человек»", "Объясняет ошибки свободным языком"],
        cons=["Может пропустить или выдумать нарушение", "Зависит от квоты и сети", "Секунды вместо миллисекунд"],
    )

    def availability(self, ctx: RunContext):
        from app.ai.llm import ai_availability

        return ai_availability(ctx)

    def run(self, data: ValidatorInput, ctx: RunContext) -> ValidationReport:
        started = time.perf_counter()
        doc, notes = _load_doc(data)
        rules = load_rules()
        required_checks = {"same_width"}
        if any(n.type in ("loop_start", "loop_end") for n in doc.nodes):
            required_checks.update({"structured", "label_syntax", "decision_condition"})
        required = [r for r in rules if r.check in required_checks]
        report = run_rules(data, AlgorithmBackend(), self.info.id, required)
        if not report.ok:
            return report
        t0 = time.perf_counter()
        issues, summary = ai_review(
            data, doc, ctx, rules=[r for r in rules if r.check != "same_width"],
            focus="check the flowchart against ALL rules above and against the task statement (rule A01).",
        )
        check = CheckResult(
            rule_id="AI", title="Проверка моделью ИИ по всем правилам", category="semantics",
            status="failed" if any(i.severity == "error" for i in issues) else ("warning" if issues else "passed"),
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 1), issues=len(issues), note=summary or None,
        )
        return _report(report.issues + issues, report.checks + [check], notes,
                       {"ai_summary": summary}, started, self.info.id)


class HybridEngine(Engine):
    info = EngineInfo(
        id="hybrid", kind=EngineKind.AI, title="Правила + смысловая проверка ИИ",
        description=(
            "Сначала детерминированный движок правил (алгоритм), затем — если структурных ошибок нет — ИИ проверяет "
            "только соответствие схемы условию задачи (правило A01). Ошибки ИИ выводятся как предупреждения."
        ),
        libraries=["собственный движок правил", "внешний ИИ через API"],
        pros=["Надёжность правил + понимание смысла задачи", "ИИ вызывается только для корректных схем"],
        cons=["Медленнее чистого алгоритма", "Смысловая оценка ИИ носит рекомендательный характер"],
    )

    def availability(self, ctx: RunContext):
        from app.ai.llm import ai_availability

        return ai_availability(ctx)

    def run(self, data: ValidatorInput, ctx: RunContext) -> ValidationReport:
        started = time.perf_counter()
        report = run_rules(data, AlgorithmBackend(), self.info.id)
        if not report.ok:
            report.checks.append(CheckResult(
                rule_id="AI", title="Смысловая проверка ИИ", category="semantics", status="skipped",
                elapsed_ms=0, note="пропущено: сначала исправьте ошибки правил",
            ))
            return report
        doc, _ = _load_doc(data)
        t0 = time.perf_counter()
        status, note, issues = "passed", None, []
        try:
            issues, note = ai_review(
                data, doc, ctx, rules=[r for r in load_rules() if r.id == "A01"],
                focus=("the structure was already verified by a rule engine; check ONLY whether the algorithm solves "
                       "the task statement and handles its edge cases (rule A01)."),
            )
            for i in issues:
                i.severity = "warning"
            status = "warning" if issues else "passed"
        except ModuleError as exc:
            status, note = "skipped", f"ИИ недоступен: {exc.message}"
        report.checks.append(CheckResult(
            rule_id="AI", title="Смысловая проверка ИИ (A01)", category="semantics", status=status,
            elapsed_ms=round((time.perf_counter() - t0) * 1000, 1), issues=len(issues), note=note,
        ))
        merged = report.issues + issues
        return _report(merged, report.checks, report.notes, {**report.stats, "ai_summary": note}, started, self.info.id)


class ValidatorModule(IntelligentModule):
    id = "schema_validator"
    title = "Проверка схемы алгоритма"
    description = (
        "Проверяет блок-схему по набору обучающих правил: структура (начало/конец, ветви условий и циклов, "
        "достижимость, структурность), подписи блоков (синтаксис, атомарность операций, условия) и поток данных "
        "(переменная определена до использования, результат выводится). Возвращает список нарушений с привязкой к "
        "блокам для подсветки и время каждой проверки."
    )
    Input = ValidatorInput
    Output = ValidationReport
    depends_on: List[str] = []
    default_engine = "algorithm"

    def __init__(self) -> None:
        super().__init__()
        self.register(RulesEngine(EngineInfo(
            id="algorithm", kind=EngineKind.ALGORITHM, title="Алгоритм: движок правил",
            description=(
                "Собственная реализация без зависимостей: обход графа в ширину, доминаторы Купера–Харви–Кеннеди, "
                "анализ потока данных, разбор подписей рекурсивным спуском. Правила берутся из rules.yaml."
            ),
            libraries=["стандартная библиотека Python"],
            pros=["Миллисекунды, нет внешних зависимостей", "Детерминированный и объяснимый результат",
                  "Точная привязка ошибок к блокам"],
            cons=["Не оценивает смысл (решает ли схема задачу)", "Каждое правило нужно программировать"],
        ), AlgorithmBackend()))
        self.register(RulesEngine(EngineInfo(
            id="networkx", kind=EngineKind.LIBRARY, title="Библиотека networkx",
            description=(
                "Тот же набор правил, но графовые алгоритмы (достижимость, доминаторы, циклы, компоненты сильной "
                "связности) берутся из networkx. Дополнительно считает число простых циклов и длину пути."
            ),
            libraries=["networkx"],
            pros=["Проверенные реализации графовых алгоритмов", "Богатая статистика графа"],
            cons=["Зависимость ~2 МБ и время импорта", "Медленнее собственной реализации на малых схемах"],
        ), NetworkxBackend()))
        self.register(LlmEngine())
        self.register(HybridEngine())

    def metrics(self, data: ValidatorInput, output: ValidationReport) -> Dict[str, Any]:
        rules = sorted({i.rule_id for i in output.issues})
        return {"ok": output.ok, "errors": output.errors, "warnings": output.warnings, "rules": rules,
                "highlighted_blocks": len({n for i in output.issues for n in i.node_ids})}

    def summarize(self, data, runs: List[EngineRun], outputs) -> Dict[str, Any]:
        sets = {}
        for run, out in zip(runs, outputs):
            if out is not None:
                key = run.engine + (f" ({run.provider})" if run.provider else "")
                sets[key] = {(i.rule_id, tuple(sorted(i.node_ids))) for i in out.issues if i.severity == "error"}
        names = list(sets)
        agreement = {}
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                union = sets[a] | sets[b]
                agreement[f"{a} ↔ {b}"] = round(len(sets[a] & sets[b]) / len(union), 2) if union else 1.0
        verdicts = {name: not s for name, s in sets.items()}
        return {"error_agreement_jaccard": agreement, "verdicts_ok": verdicts,
                "verdicts_consistent": len(set(verdicts.values())) <= 1}
