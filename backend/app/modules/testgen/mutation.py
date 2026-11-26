"""Mutation analysis of a test suite (Python reference solutions only).

Small syntactic faults ("mutants") are injected into the reference solution; a good suite makes
every mutant fail at least one test ("killed"). Score = killed / total. Equivalent mutants cannot be
killed, so the score is a lower bound of the suite's real strength.
"""
from __future__ import annotations

import ast
import copy
from typing import Dict, List, Optional, Tuple

from app.core.languages import get_language
from app.modules.runner.executor import Program, run_many, verdict_for

_CMP_SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}
_BIN_SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Add, ast.FloorDiv: ast.Mult, ast.Mod: ast.FloorDiv}


_BUILTINS = {"print", "int", "float", "str", "input", "map", "list", "range", "len", "sum", "min", "max", "abs",
             "sorted", "reversed", "enumerate", "zip", "sys", "math", "set", "dict", "tuple", "any", "all", "round"}


def _variables(tree: ast.AST) -> List[str]:
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node.id not in names:
            names.append(node.id)
    return names


def _points(tree: ast.AST) -> List[Tuple[str, int]]:
    points = []
    variables = _variables(tree)
    for i, node in enumerate(ast.walk(tree)):
        if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in variables
                and node.id not in _BUILTINS and len(variables) > 1):
            points.append(("var", i))
            continue
        if isinstance(node, ast.Compare) and type(node.ops[0]) in _CMP_SWAP:
            points.append(("cmp", i))
        elif isinstance(node, ast.BinOp) and type(node.op) in _BIN_SWAP:
            points.append(("bin", i))
        elif isinstance(node, ast.BoolOp):
            points.append(("bool", i))
        elif isinstance(node, ast.Constant) and type(node.value) is int and abs(node.value) < 10 ** 6:
            points.append(("const", i))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"min", "max"}:
            points.append(("minmax", i))
    return points


def _apply(tree: ast.AST, kind: str, index: int) -> Tuple[ast.AST, str]:
    mutant = copy.deepcopy(tree)
    node = list(ast.walk(mutant))[index]
    if kind == "cmp":
        old = type(node.ops[0])
        node.ops[0] = _CMP_SWAP[old]()
        desc = f"сравнение {old.__name__} → {type(node.ops[0]).__name__}"
    elif kind == "bin":
        old = type(node.op)
        node.op = _BIN_SWAP[old]()
        desc = f"операция {old.__name__} → {type(node.op).__name__}"
    elif kind == "bool":
        node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        desc = "and ↔ or"
    elif kind == "var":
        names = [n for n in _variables(mutant) if n != node.id and n not in _BUILTINS]
        old_name = node.id
        node.id = names[index % len(names)] if names else node.id
        desc = f"переменная {old_name} → {node.id}"
    elif kind == "const":
        node.value = node.value + 1
        desc = f"константа {node.value - 1} → {node.value}"
    else:
        node.func.id = "max" if node.func.id == "min" else "min"
        desc = "min ↔ max"
    return mutant, desc


def make_mutants(code: str, limit: int = 15) -> List[Tuple[str, str]]:
    tree = ast.parse(code)
    points = _points(tree)
    if len(points) > limit:  # spread the sample over the whole program
        step = len(points) / limit
        points = [points[int(i * step)] for i in range(limit)]
    mutants = []
    for kind, index in points:
        try:
            mutant, desc = _apply(tree, kind, index)
            src = ast.unparse(ast.fix_missing_locations(mutant))
        except Exception:
            continue
        if src != ast.unparse(tree):
            mutants.append((src, desc))
    return mutants


def mutation_score(code: str, language: str, tests: List[Dict], time_limit_ms: int = 2000,
                   memory_limit_mb: int = 256, limit: int = 15, workers: int = 4) -> Optional[Dict]:
    if language != "python" or not tests:
        return None
    try:
        mutants = make_mutants(code, limit)
    except SyntaxError:
        return None
    lang = get_language("python")
    killed, survivors = 0, []
    for src, desc in mutants:
        is_killed = False
        with Program(lang, src) as program:
            for start in range(0, len(tests), 10):  # batches: stop early once killed
                batch = tests[start:start + 10]
                results = run_many(program, [t["input"] for t in batch], time_limit_ms, memory_limit_mb, workers)
                if any(verdict_for(r, t["expected"], time_limit_ms, memory_limit_mb)[0] != "OK"
                       for r, t in zip(results, batch)):
                    is_killed = True
                    break
        if is_killed:
            killed += 1
        else:
            survivors.append(desc)
    total = len(mutants)
    return {"mutants": total, "killed": killed, "score": round(killed / total, 3) if total else None,
            "survivors": survivors[:10]}
