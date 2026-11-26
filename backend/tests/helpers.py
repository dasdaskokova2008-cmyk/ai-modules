"""Compact builders for FCJ documents used across tests and examples."""
from __future__ import annotations

from typing import Iterable, Tuple

from app.core.fcj import FcjDocument, normalize

BRANCH_WORDS = {"да": "true", "нет": "false", "тело": "body", "выход": "exit", "иначе": "default"}


def chart(nodes: Iterable[Tuple[str, str, str]], edges: Iterable[tuple]) -> FcjDocument:
    """nodes: (id, type, label); edges: (source, target[, branch-or-case-label])."""
    raw_nodes = []
    for i, (nid, ntype, label) in enumerate(nodes):
        raw_nodes.append({"id": nid, "type": ntype, "label": label, "x": 100, "y": 50 + 100 * i})
    raw_edges = []
    for i, e in enumerate(edges):
        src, dst = e[0], e[1]
        edge = {"id": f"e{i + 1}", "source": src, "target": dst}
        if len(e) > 2:
            word = e[2]
            branch = BRANCH_WORDS.get(word.lower())
            edge["label"] = word
            if branch:
                edge["branch"] = branch
                if branch == "default":
                    edge["label"] = "иначе"
            else:
                edge["branch"] = "case"
        raw_edges.append(edge)
    doc, _ = normalize({"nodes": raw_nodes, "edges": raw_edges})
    return doc


def max_of_two() -> FcjDocument:
    return chart(
        [("s", "start", "Начало"), ("in", "input", "ввод a, b"), ("d", "decision", "a > b?"),
         ("o1", "output", "вывод a"), ("o2", "output", "вывод b"), ("e", "end", "Конец")],
        [("s", "in"), ("in", "d"), ("d", "o1", "Да"), ("d", "o2", "Нет"), ("o1", "e"), ("o2", "e")],
    )


def sum_for() -> FcjDocument:
    return chart(
        [("s", "start", "Начало"), ("in", "input", "ввод n"), ("p0", "process", "s := 0"),
         ("L", "loop", "для i от 1 до n"), ("p1", "process", "s := s + i"),
         ("o", "output", "вывод s"), ("e", "end", "Конец")],
        [("s", "in"), ("in", "p0"), ("p0", "L"), ("L", "p1", "тело"), ("p1", "L"), ("L", "o", "выход"), ("o", "e")],
    )


def sum_while() -> FcjDocument:
    return chart(
        [("s", "start", "Начало"), ("in", "input", "ввод n"), ("p0", "process", "s := 0; i := 1"),
         ("d", "decision", "i <= n"), ("p1", "process", "s := s + i"), ("p2", "process", "i := i + 1"),
         ("o", "output", "вывод s"), ("e", "end", "Конец")],
        [("s", "in"), ("in", "p0"), ("p0", "d"), ("d", "p1", "Да"), ("p1", "p2"), ("p2", "d"),
         ("d", "o", "Нет"), ("o", "e")],
    )


def digits_repeat() -> FcjDocument:
    return chart(
        [("s", "start", "Начало"), ("in", "input", "ввод n"), ("p0", "process", "k := 0"),
         ("p1", "process", "n := n div 10"), ("p2", "process", "k := k + 1"),
         ("d", "decision", "n = 0"), ("o", "output", "вывод k"), ("e", "end", "Конец")],
        [("s", "in"), ("in", "p0"), ("p0", "p1"), ("p1", "p2"), ("p2", "d"), ("d", "o", "Да"),
         ("d", "p1", "Нет"), ("o", "e")],
    )


def weekday_switch() -> FcjDocument:
    return chart(
        [("s", "start", "Начало"), ("in", "input", "ввод d"), ("sw", "switch", "d"),
         ("o1", "output", 'вывод "будни"'), ("o2", "output", 'вывод "выходной"'),
         ("o3", "output", 'вывод "ошибка"'), ("e", "end", "Конец")],
        [("s", "in"), ("in", "sw"), ("sw", "o1", "1, 2, 3, 4, 5"), ("sw", "o2", "6, 7"),
         ("sw", "o3", "иначе"), ("o1", "e"), ("o2", "e"), ("o3", "e")],
    )


def search_with_halt() -> FcjDocument:
    """Loop with an early «стоп» branch: found → output and finish."""
    return chart(
        [("s", "start", "Начало"), ("in", "input", "ввод n, x"), ("L", "loop", "для i от 1 до n"),
         ("ia", "input", "ввод a"), ("d", "decision", "a = x"), ("of", "output", "вывод i"),
         ("e1", "end", "Конец"), ("on", "output", "вывод -1"), ("e2", "end", "Конец")],
        [("s", "in"), ("in", "L"), ("L", "ia", "тело"), ("ia", "d"), ("d", "of", "Да"), ("of", "e1"),
         ("d", "L", "Нет"), ("L", "on", "выход"), ("on", "e2")],
    )
