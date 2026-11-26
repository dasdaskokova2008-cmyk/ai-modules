"""Rule catalogue (rules.yaml) and validator data models."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import yaml
from pydantic import BaseModel, Field

RULES_PATH = Path(__file__).with_name("rules.yaml")

Severity = Literal["error", "warning", "info"]


class Rule(BaseModel):
    id: str
    check: str
    category: str
    severity: Severity
    title: str
    description: str
    hint: str = ""
    examples: Dict[str, str] = Field(default_factory=dict)


@lru_cache(maxsize=1)
def load_rules() -> List[Rule]:
    data = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
    return [Rule.model_validate(r) for r in data["rules"]]


def rules_by_id() -> Dict[str, Rule]:
    return {r.id: r for r in load_rules()}


CATEGORY_TITLES = {
    "structure": "Структура схемы",
    "labels": "Подписи блоков",
    "dataflow": "Данные и переменные",
    "semantics": "Смысл алгоритма",
}


class ValidatorInput(BaseModel):
    flowchart: Dict[str, Any] = Field(description="Схема алгоритма в формате FCJ v1 (или упрощённый {nodes, edges})")
    task_statement: Optional[str] = Field(None, description="Условие задачи (используется ИИ-движком)")
    input_spec: Optional[str] = Field(None, description="Спецификация входных данных задачи (необязательно)")


class Issue(BaseModel):
    rule_id: str = Field(description="Идентификатор нарушенного правила")
    severity: Severity = Field(description="error — блокирует переход дальше, warning — предупреждение")
    title: str = Field("", description="Название правила")
    message: str = Field(description="Описание проблемы для пользователя")
    hint: str = Field("", description="Как исправить")
    node_ids: List[str] = Field(default_factory=list, description="Блоки, которые нужно подсветить")
    edge_ids: List[str] = Field(default_factory=list, description="Связи, которые нужно подсветить")
    source: str = Field("rules", description="Кто нашёл проблему: rules (правила) или ai (модель ИИ)")


class CheckResult(BaseModel):
    rule_id: str
    title: str
    category: str
    status: Literal["passed", "failed", "warning", "skipped"]
    elapsed_ms: float = Field(description="Время выполнения проверки, мс")
    issues: int = 0
    note: Optional[str] = None


class ValidationReport(BaseModel):
    ok: bool = Field(description="True, если нет ошибок уровня error")
    errors: int = Field(description="Число ошибок")
    warnings: int = Field(description="Число предупреждений")
    issues: List[Issue] = Field(description="Найденные нарушения")
    checks: List[CheckResult] = Field(description="Результат и время каждой проверки")
    notes: List[str] = Field(default_factory=list, description="Что было уточнено при нормализации схемы")
    stats: Dict[str, Any] = Field(default_factory=dict, description="Статистика схемы")
    elapsed_ms: float = Field(0, description="Общее время проверки, мс")
    engine: str = Field("", description="Движок проверки")
