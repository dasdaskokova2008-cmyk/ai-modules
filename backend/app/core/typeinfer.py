"""Static type inference over pseudocode (needed for C++/Java declarations).

Types: int (64-bit), real (double), str, bool. Fix-point over all assignments/inputs/loops; unknown
variables default to int; task input-spec hints (e.g. `x: float`) seed the inference.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Optional

from .expr import Binary, Bool, Call, Expr, Index, Num, Str, Unary, Var
from .pseudo import PAssign, PFor, PInput, Program, PSwitch, walk

INT, REAL, STR, BOOL = "int", "real", "str", "bool"


def join(a: Optional[str], b: Optional[str]) -> Optional[str]:
    if a is None:
        return b
    if b is None or a == b:
        return a
    if STR in (a, b):
        return STR
    if REAL in (a, b):
        return REAL
    return INT  # int + bool


@dataclass
class TypeInfo:
    scalars: Dict[str, str] = field(default_factory=dict)
    arrays: Dict[str, str] = field(default_factory=dict)

    def of_name(self, name: str) -> str:
        if name in self.arrays:
            return self.arrays[name]
        return self.scalars.get(name, INT)

    def expr(self, e: Expr) -> str:
        if isinstance(e, Num):
            return REAL if e.is_real else INT
        if isinstance(e, Str):
            return STR
        if isinstance(e, Bool):
            return BOOL
        if isinstance(e, Var):
            return self.scalars.get(e.name, INT)
        if isinstance(e, Index):
            return self.arrays.get(e.name, INT)
        if isinstance(e, Unary):
            return BOOL if e.op == "not" else self.expr(e.operand)
        if isinstance(e, Binary):
            if e.op in {"==", "!=", "<", ">", "<=", ">=", "and", "or"}:
                return BOOL
            lt, rt = self.expr(e.left), self.expr(e.right)
            if e.op == "/":
                return REAL
            if e.op == "+" and STR in (lt, rt):
                return STR
            if e.op in {"div", "mod", "pow", "+", "-", "*"}:
                return REAL if REAL in (lt, rt) else INT
            return INT
        if isinstance(e, Call):
            if e.func in {"sqrt", "pow"}:
                return REAL
            if e.func in {"floor", "ceil", "trunc"}:
                return INT
            t: Optional[str] = None
            for a in e.args:
                t = join(t, self.expr(a))
            return t or INT
        return INT


def infer(program: Program, hints: Optional[Dict[str, str]] = None) -> TypeInfo:
    hints = hints or {}
    info = TypeInfo()
    stmts = list(walk(program.body))
    array_names = set()
    for s in stmts:
        for node in _exprs(s):
            for sub in _subexprs(node):
                if isinstance(sub, Index):
                    array_names.add(sub.name)
        if isinstance(s, PAssign) and isinstance(s.target, Index):
            array_names.add(s.target.name)
        if isinstance(s, PInput):
            array_names.update(t.name for t in s.targets if isinstance(t, Index))
    for name, t in hints.items():
        (info.arrays if name in array_names else info.scalars)[name] = t

    for _ in range(30):
        before = (dict(info.scalars), dict(info.arrays))
        for s in stmts:
            if isinstance(s, PAssign):
                t = info.expr(s.value)
                _set(info, s.target, t, array_names)
            elif isinstance(s, PInput):
                for target in s.targets:
                    current = info.arrays.get(target.name) if target.name in array_names else info.scalars.get(target.name)
                    _set(info, target, current or INT, array_names)
            elif isinstance(s, PFor):
                t = INT
                for e in (s.start, s.end, s.step):
                    if info.expr(e) == REAL:
                        t = REAL
                info.scalars[s.var] = join(info.scalars.get(s.var), t) or INT
        if (info.scalars, info.arrays) == before:
            break
    # every referenced scalar gets a type
    for s in stmts:
        for node in _exprs(s):
            for sub in _subexprs(node):
                if isinstance(sub, Var) and sub.name not in array_names:
                    info.scalars.setdefault(sub.name, INT)
    return info


def _set(info: TypeInfo, target, t: str, array_names) -> None:
    if isinstance(target, Index) or target.name in array_names:
        info.arrays[target.name] = join(info.arrays.get(target.name), t) or INT
    else:
        info.scalars[target.name] = join(info.scalars.get(target.name), t) or INT


def _exprs(s):
    from .pseudo import PIf, PRepeat, PWhile

    if isinstance(s, PAssign):
        return [s.target, s.value]
    if isinstance(s, PInput):
        return list(s.targets)
    if hasattr(s, "items"):
        return list(s.items)
    if isinstance(s, (PIf, PWhile)):
        return [s.cond]
    if isinstance(s, PRepeat):
        return [s.until]
    if isinstance(s, PFor):
        return [Var(s.var), s.start, s.end, s.step]
    if isinstance(s, PSwitch):
        return [s.expr] + [v for c in s.cases for v in c.values]
    return []


def _subexprs(e):
    yield e
    if isinstance(e, Index):
        yield from _subexprs(e.index)
    elif isinstance(e, Unary):
        yield from _subexprs(e.operand)
    elif isinstance(e, Binary):
        yield from _subexprs(e.left)
        yield from _subexprs(e.right)
    elif isinstance(e, Call):
        for a in e.args:
            yield from _subexprs(a)
