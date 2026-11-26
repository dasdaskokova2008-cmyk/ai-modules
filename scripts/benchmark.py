"""Benchmark of all engines of all modules on the example tasks.

Produces docs/ru/benchmark.md (tables in Russian) and docs/ru/benchmark.json.
AI engines use the first enabled provider of the given preset (default: OVHcloud, no key needed).

Run:  cd backend && .venv/bin/python ../scripts/benchmark.py [--preset ovh] [--tasks 1,2,3]
Note: free providers are rate limited (OVHcloud anonymous: 2 requests/min), a full run takes ~30 min.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="bench-"))
os.environ.setdefault("SEED_EXAMPLES", "0")

from app.ai.registry import list_providers, seed_providers  # noqa: E402
from app.db import init_db  # noqa: E402
from app.modules.base import RunContext, Variant  # noqa: E402
from app.modules.registry import get_module  # noqa: E402


# Equivalent "expanded" solutions with more mutation points (used only for mutation analysis of test suites)
MUTATION_REFERENCES = {
    1: "a, b = map(int, input().split())\nif a > b:\n    print(a)\nelse:\n    print(b)\n",
    2: "n = int(input())\ns = 0\nfor i in range(1, n + 1):\n    s += i\nprint(s)\n",
    3: "n = int(input())\nk = 0\nwhile True:\n    n //= 10\n    k += 1\n    if n == 0:\n        break\nprint(k)\n",
    4: ("d = int(input())\nif d >= 1 and d <= 5:\n    print('будни')\nelif d == 6 or d == 7:\n    print('выходной')\n"
        "else:\n    print('ошибка')\n"),
    5: ("n, x = map(int, input().split())\na = list(map(int, input().split()))\nans = -1\nfor i in range(n):\n"
        "    if a[i] == x:\n        ans = i + 1\n        break\nprint(ans)\n"),
    6: ("n = int(input())\na = list(map(int, input().split()))\nk = 0\nfor i in range(n):\n    if a[i] % 2 == 0:\n"
        "        k += 1\nprint(k)\n"),
}


def load(n: int):
    task = json.loads((ROOT / "examples" / "tasks" / f"{n:02d}.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "examples" / "schemas" / f"{n:02d}.json").read_text(encoding="utf-8"))
    return task, schema


def inject_bugs(schema: dict):
    """Two known defects: Cyrillic name in an output block (L07) and a missing edge into «Конец» (S04/S05/S12)."""
    a = copy.deepcopy(schema)
    out = next(n for n in a["nodes"] if n["type"] == "output")
    out["label"] = out["label"].replace("вывод ", "вывод сумма + ", 1)
    b = copy.deepcopy(schema)
    end_ids = {n["id"] for n in b["nodes"] if n["type"] == "end"}
    victim = next(e for e in b["edges"] if e["target"] in end_ids)
    b["edges"] = [e for e in b["edges"] if e is not victim]
    return [("L07", a), ("S05", b)]


def timed(module_id: str, data: dict, engine: str, provider_id=None):
    module = get_module(module_id)
    out, run = module.run_timed(data, Variant(engine=engine, provider_id=provider_id), RunContext())
    return out, run


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="ovh")
    ap.add_argument("--tasks", default="1,2,3,4,5,6")
    ap.add_argument("--no-ai", action="store_true")
    args = ap.parse_args()
    init_db()
    seed_providers()
    provider = next((p for p in list_providers() if p.preset == args.preset), None)
    pid = None if args.no_ai or provider is None else provider.id
    provider_label = f"{provider.name} / {provider.model}" if pid else "—"
    tasks = [int(x) for x in args.tasks.split(",")]
    results = {"date": dt.date.today().isoformat(), "provider": provider_label, "tasks": {}}

    for n in tasks:
        task, schema = load(n)
        print(f"== task {n}: {task['title']}", flush=True)
        r = results["tasks"][n] = {"title": task["title"]}
        base = {"statement": task["statement"], "reference_code": task["reference_code"], "reference_language": "python"}

        # spec analyzer
        r["spec"] = {}
        for engine in ["heuristic"] + (["llm"] if pid else []):
            out, run = timed("spec_analyzer", base, engine, pid)
            same = bool(out) and [(v.name, v.type, v.lo, v.hi) for v in out.variables] == _vars(task["input_spec"])
            r["spec"][engine] = {"ok": run.ok, "ms": run.elapsed_ms, "matches_manual": same, "error": run.error,
                                 "spec": out.spec if out else None}
            print("   spec", engine, run.ok, same, round(run.elapsed_ms), flush=True)

        # test generator (manual spec for a fair comparison of generators)
        r["testgen"] = {}
        for engine in ["hypothesis"] + (["llm"] if pid else []):
            data = {**base, "input_spec": task["input_spec"], "count": 100}
            out, run = timed("test_generator", data, engine, pid)
            r["testgen"][engine] = {"ok": run.ok, "ms": run.elapsed_ms, "error": run.error, **run.metrics,
                                    **({k: out.stats.get(k) for k in ("ai_cases", "ai_invalid", "boundary_cases")} if out else {})}
            if out is not None:
                from app.modules.testgen.mutation import mutation_score

                score = mutation_score(MUTATION_REFERENCES[n], "python", [t.model_dump() for t in out.tests], limit=20)
                r["testgen"][engine].update(mutation_score=score["score"], mutants_killed=f"{score['killed']}/{score['mutants']}",
                                            surviving=score["survivors"])
            print("   testgen", engine, run.ok, run.metrics.get("mutation_score"), round(run.elapsed_ms), flush=True)
        tests = get_module("test_generator").run({**base, "input_spec": task["input_spec"], "count": 100}, "hypothesis").tests
        test_dicts = [{"input": t.input, "expected": t.expected} for t in tests]

        # validator: correct schema + injected defects
        r["validator"] = {}
        engines = ["algorithm", "networkx"] + (["llm", "hybrid"] if pid else [])
        for engine in engines:
            rec = {}
            out, run = timed("schema_validator", {"flowchart": schema, "task_statement": task["statement"]}, engine, pid)
            rec["correct"] = {"ok": run.ok, "ms": run.elapsed_ms, "false_errors": out.errors if out else None,
                              "error": run.error, "rules": sorted({i.rule_id for i in out.issues}) if out else []}
            for rule, bad in inject_bugs(schema):
                if engine == "hybrid":
                    continue  # identical to "algorithm" when rules fail (AI is not called)
                out, run = timed("schema_validator", {"flowchart": bad, "task_statement": task["statement"]}, engine, pid)
                found = bool(out) and not out.ok
                rules = sorted({i.rule_id for i in out.issues if i.severity == "error"}) if out else []
                rec[rule] = {"ms": run.elapsed_ms, "detected": found, "rules": rules, "error": run.error}
            r["validator"][engine] = rec
            print("   validator", engine, rec["correct"].get("false_errors"), {k: v.get("detected") for k, v in rec.items() if k != "correct"}, flush=True)

        # pseudocode
        r["pseudocode"] = {}
        texts = {}
        for engine in ["structural"] + (["llm"] if pid else []):
            out, run = timed("pseudocode_generator", {"flowchart": schema, "task_statement": task["statement"]}, engine, pid)
            texts[engine] = out.text if out else None
            r["pseudocode"][engine] = {"ok": run.ok, "ms": run.elapsed_ms, "error": run.error, **run.metrics}
        if "llm" in texts:
            r["pseudocode"]["llm"]["identical_to_structural"] = texts["llm"] == texts["structural"]
        pseudo = texts["structural"]

        # translator (+ run on the generated tests)
        r["translator"] = {}
        for lang in ("python", "cpp"):
            for engine in ["transpiler"] + (["llm"] if pid else []):
                out, run = timed("code_translator", {"pseudocode": pseudo, "language": lang, "input_spec": task["input_spec"],
                                                      "tests": test_dicts}, engine, pid)
                r["translator"][f"{engine}:{lang}"] = {"ok": run.ok, "ms": run.elapsed_ms, "error": run.error, **run.metrics}
                print("   translator", engine, lang, run.metrics.get("compiled"), run.metrics.get("tests_passed_percent"), flush=True)

    out_json = ROOT / "docs" / "ru" / "benchmark.json"
    out_json.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "docs" / "ru" / "benchmark.md").write_text(render(results), encoding="utf-8")
    print("written", out_json)


def _vars(spec_text: str):
    from app.core.inputspec import parse_spec

    return [(v.name, v.type, v.lo, v.hi) for v in parse_spec(spec_text).all_vars()]


def _avg(values):
    values = [v for v in values if isinstance(v, (int, float))]
    return sum(values) / len(values) if values else None


def _fmt_ms(v):
    if v is None:
        return "—"
    return f"{v:.0f} мс" if v < 1000 else f"{v / 1000:.1f} с"


def render(res: dict) -> str:
    tasks = res["tasks"]
    lines = [
        "# Результаты сравнительного прогона движков",
        "",
        f"Файл сгенерирован скриптом `scripts/benchmark.py` {res['date']}. ИИ-провайдер: {res['provider']}.",
        "Задачи: " + ", ".join("№{} «{}»".format(k, v["title"]) for k, v in tasks.items()) + ".",
        "",
        "## Генерация тестов (100 тестов на задачу, спецификация задана вручную)",
        "",
        "| Задача | Движок | Тестов | Категорий | Мутационный счёт | Время | Особых тестов от ИИ (отброшено) |",
        "|---|---|---|---|---|---|---|",
    ]
    for n, t in tasks.items():
        for eng, m in t["testgen"].items():
            ai = f"{m.get('ai_cases')} ({m.get('ai_invalid')})" if eng == "llm" else "—"
            score = f"{m['mutation_score']:.2f} ({m.get('mutants_killed')})" if m.get("mutation_score") is not None else "—"
            lines.append(f"| №{n} | {eng} | {m.get('tests', '—')} | {m.get('categories', '—')} | {score} | {_fmt_ms(m['ms'])} | {ai} |"
                         if m["ok"] else f"| №{n} | {eng} | ошибка: {m['error']} | | | | |")
    lines += ["", "## Анализ формата входных данных", "", "| Задача | Движок | Совпала с ручной | Время |", "|---|---|---|---|"]
    for n, t in tasks.items():
        for eng, m in t["spec"].items():
            lines.append(f"| №{n} | {eng} | {'да' if m['matches_manual'] else 'нет'} | {_fmt_ms(m['ms'])} |" if m["ok"]
                         else f"| №{n} | {eng} | ошибка: {m['error']} | |")
    lines += ["", "## Проверка схем", "",
              "Для каждой задачи проверялась эталонная (верная) схема и две схемы с внедрёнными ошибками: "
              "кириллическое имя в блоке вывода (L07) и удалённая связь в «Конец» (S05/S12).", "",
              "| Задача | Движок | Ложные ошибки на верной схеме | Найдена L07 | Найдена S05 | Время (верная схема) |",
              "|---|---|---|---|---|---|"]
    for n, t in tasks.items():
        for eng, m in t["validator"].items():
            c = m["correct"]
            l07 = m.get("L07", {}).get("detected")
            s05 = m.get("S05", {}).get("detected")
            yn = lambda v: "—" if v is None else ("да" if v else "нет")  # noqa: E731
            lines.append(f"| №{n} | {eng} | {c.get('false_errors') if c['ok'] else 'ошибка'} | {yn(l07)} | {yn(s05)} | {_fmt_ms(c['ms'])} |")
    lines += ["", "## Псевдокод", "", "| Задача | Движок | Строк | Связано с блоками | Совпадает со структурным | Время |", "|---|---|---|---|---|---|"]
    for n, t in tasks.items():
        for eng, m in t["pseudocode"].items():
            same = "—" if eng == "structural" else ("да" if m.get("identical_to_structural") else "нет")
            lines.append(f"| №{n} | {eng} | {m.get('lines', '—')} | {m.get('lines_linked_to_blocks', '—')} | {same} | {_fmt_ms(m['ms'])} |"
                         if m["ok"] else f"| №{n} | {eng} | ошибка: {m['error']} | | | |")
    lines += ["", "## Перевод в код (код запускался на 50 тестах задачи)", "",
              "| Задача | Движок:язык | Компилируется | Пройдено тестов | Время |", "|---|---|---|---|---|"]
    for n, t in tasks.items():
        for key, m in t["translator"].items():
            lines.append(f"| №{n} | {key} | {'да' if m.get('compiled') else 'нет'} | {m.get('tests_passed_percent', '—')}% | {_fmt_ms(m['ms'])} |"
                         if m["ok"] else f"| №{n} | {key} | ошибка: {m['error']} | | |")
    # averages
    lines += ["", "## Средние значения", ""]
    for eng in ("hypothesis", "llm"):
        ms = [t["testgen"][eng]["ms"] for t in tasks.values() if eng in t["testgen"] and t["testgen"][eng]["ok"]]
        sc = [t["testgen"][eng].get("mutation_score") for t in tasks.values() if eng in t["testgen"]]
        if ms:
            lines.append(f"- Генерация тестов, {eng}: среднее время {_fmt_ms(_avg(ms))}, средний мутационный счёт "
                         f"{_avg(sc):.2f}" if _avg(sc) is not None else f"- Генерация тестов, {eng}: среднее время {_fmt_ms(_avg(ms))}")
    for eng in ("algorithm", "networkx", "llm", "hybrid"):
        ms = [t["validator"][eng]["correct"]["ms"] for t in tasks.values() if eng in t["validator"]]
        if ms:
            lines.append(f"- Проверка схемы, {eng}: среднее время {_fmt_ms(_avg(ms))}")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
