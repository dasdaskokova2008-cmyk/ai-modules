"""Generate reference documentation from code (single source of truth).

  docs/ru/modules-reference.md   — every module: purpose, input/output fields, bindings, engines
  docs/ru/validation-rules.md    — training rules of the schema validator (rules.yaml)
  docs/schema/fcj-v1.schema.json — JSON Schema of the flowchart format

Run: cd backend && .venv/bin/python ../scripts/gen_docs.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="docs-"))

from app.core.fcj import json_schema  # noqa: E402
from app.modules.base import KIND_TITLES  # noqa: E402
from app.modules.registry import MODULES, PIPELINES, used_by  # noqa: E402
from app.modules.validator.rules import CATEGORY_TITLES, load_rules  # noqa: E402

HEADER = "<!-- Файл сгенерирован scripts/gen_docs.py — не редактируйте вручную. -->\n\n"


def _type(prop: dict, defs: dict) -> str:
    if "$ref" in prop:
        return prop["$ref"].split("/")[-1]
    if "anyOf" in prop:
        return " | ".join(t for t in (_type(p, defs) for p in prop["anyOf"]) if t != "null")
    if prop.get("type") == "array":
        return f"{_type(prop.get('items', {}), defs)}[]"
    if "enum" in prop:
        return " | ".join(map(str, prop["enum"]))
    if "const" in prop:
        return repr(prop["const"])
    return prop.get("type", "object")


def _fields(schema: dict, title: str) -> list:
    defs = schema.get("$defs", {})
    required = set(schema.get("required", []))
    lines = [f"**{title}** (`{schema.get('title', '')}`)", "", "| Поле | Тип | Обяз. | Описание |", "|---|---|---|---|"]
    for name, prop in schema.get("properties", {}).items():
        desc = (prop.get("description") or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{name}` | `{_type(prop, defs)}` | {'да' if name in required else ''} | {desc} |")
    nested = [n for n in defs if n not in ("FcjNode", "FcjEdge", "FcjMeta")]
    for name in nested:
        sub = defs[name]
        props = sub.get("properties", {})
        if not props:
            continue
        lines += ["", f"<details><summary>Структура <code>{name}</code></summary>", "", "| Поле | Тип | Описание |", "|---|---|---|"]
        for pname, prop in props.items():
            desc = (prop.get("description") or "").replace("|", "\\|").replace("\n", " ")
            lines.append(f"| `{pname}` | `{_type(prop, defs)}` | {desc} |")
        lines += ["", "</details>"]
    return lines + [""]


def modules_reference() -> str:
    titles = {m.id: m.title for m in MODULES.values()}
    out = [HEADER + "# Справочник интеллектуальных модулей", "",
           "Описание каждого модуля: назначение, входные и выходные данные, привязанные модули и способы реализации "
           "(движки). Общие принципы — в [modules.md](modules.md), сравнение движков — в [comparison.md](comparison.md).", "",
           "## Цепочки модулей", ""]
    for name, ids in PIPELINES.items():
        label = {"task_bank": "Банк задач (добавление задачи)", "practice": "Практика (решение задачи)"}.get(name, name)
        out.append(f"- **{label}:** " + " → ".join(f"[{titles[i]}](#{i})" for i in ids))
    out += ["", "Стрелка A → B на диаграмме означает: модуль B использует модуль A.", "", "```mermaid", "flowchart LR"]
    for m in MODULES.values():
        out.append(f'  {m.id}["{m.title}"]')
    for m in MODULES.values():
        for dep in m.depends_on:
            out.append(f"  {dep} --> {m.id}")
    out += ["```", ""]
    for m in MODULES.values():
        out += [f'<a id="{m.id}"></a>', f"## {m.title}", "", f"Идентификатор: `{m.id}`. Движок по умолчанию: `{m.default_engine}`.", "",
                m.description, ""]
        deps = ", ".join(f"[{titles[d]}](#{d})" for d in m.depends_on) or "—"
        users = ", ".join(f"[{titles[d]}](#{d})" for d in used_by(m.id)) or "—"
        out += [f"- **Использует модули:** {deps}", f"- **Используется модулями:** {users}", ""]
        out += ["### Входные данные", ""] + _fields(m.Input.model_json_schema(), "Вход")
        out += ["### Выходные данные", ""] + _fields(m.Output.model_json_schema(), "Выход")
        out += ["### Способы реализации", "", "| Движок | Вид | Библиотеки и инструменты | Плюсы | Минусы |", "|---|---|---|---|---|"]
        for e in m.engines.values():
            i = e.info
            out.append(
                f"| **{i.title}** (`{i.id}`)<br>{i.description} | {KIND_TITLES[i.kind.value]} | {', '.join(i.libraries)} | "
                + "<br>".join(f"+ {p}" for p in i.pros) + " | " + "<br>".join(f"− {c}" for c in i.cons) + " |"
            )
        out += [""]
    return "\n".join(out)


def rules_reference() -> str:
    rules = load_rules()
    out = [HEADER + "# Обучающие правила проверки блок-схем", "",
           f"Всего правил: {len(rules)}. Источник — `backend/app/modules/validator/rules.yaml`. Одни и те же правила "
           "используются движком-алгоритмом и движком networkx (поле `check` — функция проверки), а движок ИИ получает "
           "их вместе с примерами в системном промпте как обучающую выборку (few-shot) и обязан ссылаться на id правила.", "",
           "Уровень **ошибка** блокирует переход к следующему шагу практики, **предупреждение** — только информирует.", ""]
    for cat, title in CATEGORY_TITLES.items():
        items = [r for r in rules if r.category == cat]
        if not items:
            continue
        out += [f"## {title}", "", "| ID | Правило | Уровень | Описание | Пример ошибки | Как правильно |", "|---|---|---|---|---|---|"]
        for r in items:
            sev = "ошибка" if r.severity == "error" else "предупреждение"
            out.append(f"| {r.id} | **{r.title}** | {sev} | {r.description} {('Совет: ' + r.hint) if r.hint else ''} | "
                       f"{r.examples.get('bad', '')} | {r.examples.get('good', '')} |")
        out.append("")
    return "\n".join(out)


def main() -> None:
    (ROOT / "docs" / "ru").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "schema").mkdir(parents=True, exist_ok=True)
    (ROOT / "docs" / "ru" / "modules-reference.md").write_text(modules_reference(), encoding="utf-8")
    (ROOT / "docs" / "ru" / "validation-rules.md").write_text(rules_reference(), encoding="utf-8")
    (ROOT / "docs" / "schema" / "fcj-v1.schema.json").write_text(
        json.dumps(json_schema(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("docs generated")


if __name__ == "__main__":
    main()
