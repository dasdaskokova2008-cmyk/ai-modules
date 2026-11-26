"""Generate example tasks (examples/tasks) and their reference flowcharts (examples/schemas).

Run: backend/.venv/bin/python scripts/build_examples.py
Flowcharts are laid out on a grid: (col, row) → x = 320 + 200*col, y = 40 + 110*row.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLOCK_WIDTH = 180  # Same default as the FCJ format and the editor.
HEIGHTS = {"start": 50, "end": 50, "process": 60, "input": 60, "output": 60,
           "decision": 90, "switch": 90, "loop": 70}

TASKS = [
    {
        "number": 1, "title": "Максимум из двух чисел",
        "statement": "Даны два целых числа a и b (−10⁹ ≤ a, b ≤ 10⁹). Выведите большее из них.",
        "reference_code": "a, b = map(int, input().split())\nprint(max(a, b))\n",
        "input_spec": "a, b: int [-10^9..10^9]",
        "nodes": [("s", "start", "Начало", 0, 0), ("in", "input", "ввод a, b", 0, 1), ("d", "decision", "a > b?", 0, 2),
                  ("o1", "output", "вывод a", -1, 3), ("o2", "output", "вывод b", 1, 3), ("end", "end", "Конец", 0, 4)],
        "edges": [("s", "in"), ("in", "d"), ("d", "o1", "true", "left"), ("d", "o2", "false", "right"), ("o1", "end"), ("o2", "end")],
    },
    {
        "number": 2, "title": "Сумма чисел от 1 до n",
        "statement": "Дано целое число n (0 ≤ n ≤ 10⁶). Выведите сумму 1 + 2 + … + n.",
        "reference_code": "n = int(input())\nprint(n * (n + 1) // 2)\n",
        "input_spec": "n: int [0..10^6]",
        "nodes": [("s", "start", "Начало", 0, 0), ("in", "input", "ввод n", 0, 1), ("p0", "process", "s := 0", 0, 2),
                  ("L", "loop", "для i от 1 до n", 0, 3), ("p1", "process", "s := s + i", 0, 4),
                  ("o", "output", "вывод s", 1.3, 4), ("end", "end", "Конец", 1.3, 5)],
        "edges": [("s", "in"), ("in", "p0"), ("p0", "L"), ("L", "p1", "body", "body"), ("p1", "L"),
                  ("L", "o", "exit", "exit"), ("o", "end")],
    },
    {
        "number": 3, "title": "Количество цифр числа",
        "statement": "Дано целое неотрицательное число n (0 ≤ n ≤ 10¹⁸). Выведите количество цифр в его десятичной записи.",
        "reference_code": "print(len(input().strip()))\n",
        "input_spec": "n: int [0..10^18]",
        "nodes": [("s", "start", "Начало", 0, 0), ("in", "input", "ввод n", 0, 1), ("p0", "process", "k := 0", 0, 2),
                  ("p1", "process", "n := n div 10", 0, 3), ("p2", "process", "k := k + 1", 0, 4),
                  ("d", "decision", "n = 0?", 0, 5), ("o", "output", "вывод k", 0, 6), ("end", "end", "Конец", 0, 7)],
        "edges": [("s", "in"), ("in", "p0"), ("p0", "p1"), ("p1", "p2"), ("p2", "d"), ("d", "o", "true", "bottom"),
                  ("d", "p1", "false", "right"), ("o", "end")],
    },
    {
        "number": 4, "title": "Будни или выходной",
        "statement": ("Дано целое число d (−100 ≤ d ≤ 100) — номер дня недели (1 — понедельник). Выведите «будни» "
                      "для дней 1–5, «выходной» для 6 и 7 и «ошибка» для остальных чисел."),
        "reference_code": ("d = int(input())\nif 1 <= d <= 5:\n    print(\"будни\")\nelif d in (6, 7):\n"
                           "    print(\"выходной\")\nelse:\n    print(\"ошибка\")\n"),
        "input_spec": "d: int [-100..100]",
        "nodes": [("s", "start", "Начало", 0, 0), ("in", "input", "ввод d", 0, 1), ("sw", "switch", "d", 0, 2),
                  ("o1", "output", "вывод \"будни\"", -1, 3), ("o2", "output", "вывод \"выходной\"", 0, 3),
                  ("o3", "output", "вывод \"ошибка\"", 1, 3), ("end", "end", "Конец", 0, 4)],
        "edges": [("s", "in"), ("in", "sw"), ("sw", "o1", "case", "left", "1, 2, 3, 4, 5"),
                  ("sw", "o2", "case", "bottom", "6, 7"), ("sw", "o3", "default", "right", "иначе"),
                  ("o1", "end"), ("o2", "end"), ("o3", "end")],
    },
    {
        "number": 5, "title": "Поиск числа",
        "statement": ("Даны n и x (1 ≤ n ≤ 1000, |x| ≤ 10), затем n целых чисел a_i (|a_i| ≤ 10). Выведите номер "
                      "(нумерация с 1) первого числа, равного x, или −1, если такого числа нет."),
        "reference_code": ("n, x = map(int, input().split())\na = list(map(int, input().split()))\n"
                           "print(a.index(x) + 1 if x in a else -1)\n"),
        "input_spec": "n: int [1..1000]; x: int [-10..10]\na: int[n] [-10..10]",
        "nodes": [("s", "start", "Начало", 0, 0), ("in", "input", "ввод n, x", 0, 1), ("L", "loop", "для i от 1 до n", 0, 2),
                  ("ia", "input", "ввод a", 0, 3), ("d", "decision", "a = x?", 0, 4), ("of", "output", "вывод i", -1.2, 5),
                  ("end1", "end", "Конец", -1.2, 6), ("on", "output", "вывод -1", 1.4, 3), ("end2", "end", "Конец", 1.4, 4)],
        "edges": [("s", "in"), ("in", "L"), ("L", "ia", "body", "body"), ("ia", "d"), ("d", "of", "true", "left"),
                  ("of", "end1"), ("d", "L", "false", "right"), ("L", "on", "exit", "exit"), ("on", "end2")],
    },
    {
        "number": 6, "title": "Количество чётных чисел",
        "statement": ("Дано натуральное n (1 ≤ n ≤ 10⁵), затем n целых чисел a_i (|a_i| ≤ 10⁹). "
                      "Выведите, сколько среди них чётных."),
        "reference_code": "n = int(input())\na = list(map(int, input().split()))\nprint(sum(1 for x in a if x % 2 == 0))\n",
        "input_spec": "n: int [1..10^5]\na: int[n] [-10^9..10^9]",
        "nodes": [("s", "start", "Начало", 0, 0), ("in", "input", "ввод n", 0, 1), ("p0", "process", "k := 0", 0, 2),
                  ("L", "loop", "для i от 1 до n", 0, 3), ("ia", "input", "ввод x", 0, 4),
                  ("d", "decision", "x mod 2 = 0?", 0, 5), ("p1", "process", "k := k + 1", -1, 6),
                  ("o", "output", "вывод k", 1.4, 4), ("end", "end", "Конец", 1.4, 5)],
        "edges": [("s", "in"), ("in", "p0"), ("p0", "L"), ("L", "ia", "body", "body"), ("ia", "d"),
                  ("d", "p1", "true", "left"), ("d", "L", "false", "right"), ("p1", "L"), ("L", "o", "exit", "exit"),
                  ("o", "end")],
    },
]

BRANCH_LABEL = {"true": "Да", "false": "Нет", "body": "", "exit": ""}


def flowchart(task: dict) -> dict:
    nodes = []
    for nid, ntype, label, col, row in task["nodes"]:
        w, h = BLOCK_WIDTH, HEIGHTS[ntype]
        nodes.append({"id": nid, "type": ntype, "label": label, "x": round(320 + 200 * col - w / 2),
                      "y": 40 + 110 * row, "w": w, "h": h})
    edges = []
    for i, e in enumerate(task["edges"], start=1):
        edge = {"id": f"e{i}", "source": e[0], "target": e[1]}
        if len(e) > 2:
            edge["branch"] = e[2]
            edge["sourceHandle"] = e[3]
            edge["label"] = e[4] if len(e) > 4 else BRANCH_LABEL.get(e[2], "")
        else:
            edge["sourceHandle"] = "out"
            edge["label"] = ""
        edges.append(edge)
    return {"format": "fcj", "version": 1, "meta": {"task_id": task["number"], "title": task["title"]},
            "nodes": nodes, "edges": edges}


def main() -> None:
    (ROOT / "examples" / "tasks").mkdir(parents=True, exist_ok=True)
    (ROOT / "examples" / "schemas").mkdir(parents=True, exist_ok=True)
    for task in TASKS:
        data = {k: task[k] for k in ("number", "title", "statement", "reference_code", "input_spec")}
        data["reference_language"] = "python"
        name = f"{task['number']:02d}"
        (ROOT / "examples" / "tasks" / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (ROOT / "examples" / "schemas" / f"{name}.json").write_text(json.dumps(flowchart(task), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"written {len(TASKS)} tasks and schemas")


if __name__ == "__main__":
    main()
