"""Pseudocode AST → source code in Python / C++ / Java / JavaScript.

Semantics that every emitter must preserve (see docs/ru/label-language.md):
  * `/` is real division; `div`/`mod` are floor division / floor modulo (like Python, КуМир);
  * `**` on integers is an exact integer power;
  * input is token based (whitespace separated), output items are separated by one space,
    every `вывод` prints one line;
  * `для i от a до b шаг s` includes both bounds; bounds are evaluated once;
  * arrays are one-dimensional, grow on demand, missing elements read as 0 / "" / false;
  * `стоп` terminates the program (all code lives in main(), so it is a `return`).
"""
from __future__ import annotations

import json
from typing import Dict, List, Optional, Set, Tuple

from app.core.expr import Binary, Bool, Call, Expr, Index, Num, Str, Unary, Var, negate, vars_read
from app.core.labels import constant_value, is_constant
from app.core.pseudo import (
    PAssign, PFor, PHalt, PIf, PInput, POutput, Program, PRepeat, PStmt, PSwitch, PWhile, walk,
)

from app.core.typeinfer import BOOL, INT, REAL, STR, TypeInfo

OR, AND, NOT, CMP, ADD, MUL, UNARY, POW, ATOM = 1, 2, 3, 4, 5, 6, 7, 8, 10
BIN_PREC = {"or": OR, "and": AND, "==": CMP, "!=": CMP, "<": CMP, ">": CMP, "<=": CMP, ">=": CMP,
            "+": ADD, "-": ADD, "*": MUL, "/": MUL, "div": MUL, "mod": MUL, "pow": POW}
INT32 = 2 ** 31 - 1


class Emitter:
    lang = ""
    indent = "    "
    reserved: Set[str] = set()
    unary_operand_min = UNARY + 1  # minimal precedence of a unary operand without parentheses

    def __init__(self, program: Program, types: TypeInfo):
        self.program = program
        self.types = types
        self.helpers: Set[str] = set()
        self.notes: List[str] = []
        self._renamed: Dict[str, str] = {}
        self._tmp = 0
        self.lines: List[str] = []
        self.temp_types: Dict[str, str] = {}  # emitter-introduced temporaries (declared in place)

    # -- names ---------------------------------------------------------------------------
    def name(self, n: str) -> str:
        if n in self._renamed:
            return self._renamed[n]
        new = n + "_" if n in self.reserved else n
        if new != n:
            self.notes.append(f"Переменная «{n}» переименована в «{new}»: это зарезервированное слово {self.lang}")
        self._renamed[n] = new
        return new

    def tmp(self, base: str) -> str:
        self._tmp += 1
        return f"{base}{self._tmp}"

    def type_of(self, e: Expr) -> str:
        if isinstance(e, Var) and e.name in self.temp_types:
            return self.temp_types[e.name]
        return self.types.expr(e)

    # -- program -------------------------------------------------------------------------
    def emit(self) -> str:
        self.body(self.program.body, self.base_depth())
        return self.assemble()

    def base_depth(self) -> int:
        return 1

    def assemble(self) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def line(self, depth: int, text: str) -> None:
        self.lines.append(self.indent * depth + text)

    def body(self, stmts: List[PStmt], depth: int) -> None:
        if not stmts:
            self.empty_body(depth)
        for s in stmts:
            self.stmt(s, depth)

    def empty_body(self, depth: int) -> None:
        pass

    def stmt(self, s: PStmt, depth: int) -> None:
        if isinstance(s, PAssign):
            self.assign(s, depth)
        elif isinstance(s, PInput):
            self.input(s, depth)
        elif isinstance(s, POutput):
            self.output(s, depth)
        elif isinstance(s, PIf):
            self.if_(s, depth)
        elif isinstance(s, PWhile):
            self.while_(s, depth)
        elif isinstance(s, PRepeat):
            self.repeat(s, depth)
        elif isinstance(s, PFor):
            self.for_(s, depth)
        elif isinstance(s, PSwitch):
            self.switch(s, depth)
        elif isinstance(s, PHalt):
            self.halt(depth)
        else:  # pragma: no cover
            raise TypeError(s)

    # -- expressions ---------------------------------------------------------------------
    def wrap(self, pair: Tuple[str, int], min_prec: int) -> str:
        code, prec = pair
        return code if prec >= min_prec else f"({code})"

    def ex(self, e: Expr) -> str:
        return self.expr(e)[0]

    def expr(self, e: Expr) -> Tuple[str, int]:
        if isinstance(e, Num):
            return self.number(e), (UNARY if e.value < 0 else ATOM)
        if isinstance(e, Str):
            return self.string(e.value), ATOM
        if isinstance(e, Bool):
            return self.boolean(e.value), ATOM
        if isinstance(e, Var):
            return self.name(e.name), ATOM
        if isinstance(e, Index):
            return self.index_read(e), ATOM
        if isinstance(e, Unary):
            operand = self.wrap(self.expr(e.operand), self.unary_operand_min if e.op != "not" else self.not_operand_min())
            if e.op == "not":
                return self.not_op(operand), self.not_prec()
            return f"-{operand}", UNARY
        if isinstance(e, Call):
            return self.call(e), ATOM
        if isinstance(e, Binary):
            return self.binary(e)
        raise TypeError(e)  # pragma: no cover

    def binary_operands(self, e: Binary, prec: int) -> Tuple[str, str]:
        if e.op == "pow":
            return self.wrap(self.expr(e.left), prec + 1), self.wrap(self.expr(e.right), prec)
        right_min = prec + 1
        left_min = prec + 1 if prec == CMP else prec
        return self.wrap(self.expr(e.left), left_min), self.wrap(self.expr(e.right), right_min)

    def number(self, n: Num) -> str:
        if n.is_real:
            return repr(float(n.value))
        return str(n.value)

    def string(self, s: str) -> str:
        return json.dumps(s, ensure_ascii=False)

    def boolean(self, v: bool) -> str:
        return "true" if v else "false"

    def not_prec(self) -> int:
        return UNARY

    def not_operand_min(self) -> int:
        return self.unary_operand_min

    def not_op(self, operand: str) -> str:
        return f"!{operand}"

    def index_read(self, e: Index) -> str:
        return f"{self.name(e.name)}[{self.ex(e.index)}]"

    # -- shared helpers -------------------------------------------------------------------
    def first_appearance_order(self) -> List[str]:
        order: List[str] = []
        for s in walk(self.program.body):
            names: List[str] = []
            if isinstance(s, PAssign):
                names = [s.target.name] + vars_read(s)
            elif isinstance(s, PInput):
                names = [t.name for t in s.targets]
            elif isinstance(s, PFor):
                names = [s.var]
            for n in names:
                if n not in order:
                    order.append(n)
        for n in list(self.types.scalars) + list(self.types.arrays):
            if n not in order:
                order.append(n)
        return order

    def writes_in(self, stmts: List[PStmt]) -> Set[str]:
        out: Set[str] = set()
        for s in walk(stmts):
            if isinstance(s, PAssign):
                out.add(s.target.name)
            elif isinstance(s, PInput):
                out.update(t.name for t in s.targets)
            elif isinstance(s, PFor):
                out.add(s.var)
        return out

    def loop_bound(self, s: PFor, expr: Expr, depth: int, decl: str) -> str:
        """Bounds are evaluated once, before the counter is assigned: hoist into a temp if the counter or
        the body may change a variable the bound reads."""
        if is_constant(expr) or not (set(vars_read(expr)) & (self.writes_in(s.body) | {s.var})):
            return self.ex(expr)
        name = self.tmp("_end")
        self.line(depth, decl.format(name=name, value=self.ex(expr), type=self.decl_type(self.type_of(expr))))
        return name

    def decl_type(self, t: str) -> str:
        return ""

    def counter_used_outside(self, loop: PFor) -> bool:
        """Is the loop counter read anywhere except inside this loop's body?"""
        inside = {id(x) for x in walk(loop.body)}
        for st in walk(self.program.body):
            if st is loop or id(st) in inside:
                continue
            if loop.var in _stmt_reads(st):
                return True
        return False

    def int_pow_needs_check(self, e: Binary) -> bool:
        """Integer power with an exponent that may be negative (anything but a non-negative literal)."""
        return not (isinstance(e.right, Num) and not e.right.is_real and e.right.value >= 0)

    def switch_conditions(self, s: PSwitch, selector: Expr) -> List[Expr]:
        conds = []
        for case in s.cases:
            parts = [Binary("==", selector, v) for v in case.values]
            cond = parts[0]
            for p in parts[1:]:
                cond = Binary("or", cond, p)
            conds.append(cond)
        return conds


def _stmt_reads(st: PStmt) -> Set[str]:
    """Variables read by the statement itself (not by nested statements)."""
    exprs: List[Expr] = []
    if isinstance(st, PAssign):
        return set(vars_read(st))
    if isinstance(st, PInput):
        exprs = [t.index for t in st.targets if isinstance(t, Index)]
    elif isinstance(st, POutput):
        exprs = list(st.items)
    elif isinstance(st, (PIf, PWhile)):
        exprs = [st.cond]
    elif isinstance(st, PRepeat):
        exprs = [st.until]
    elif isinstance(st, PFor):
        exprs = [st.start, st.end, st.step]
    elif isinstance(st, PSwitch):
        exprs = [st.expr]
    out: Set[str] = set()
    for e in exprs:
        out.update(vars_read(e))
    return out


# ============================================================================================ Python


class PythonEmitter(Emitter):
    lang = "Python"
    reserved = {
        "and", "as", "assert", "async", "await", "break", "class", "continue", "def", "del", "elif", "else", "except",
        "finally", "for", "from", "global", "if", "import", "in", "is", "lambda", "nonlocal", "not", "or", "pass",
        "raise", "return", "try", "while", "with", "yield", "None", "True", "False", "print", "int", "float", "str",
        "abs", "min", "max", "range", "math", "sys", "main", "defaultdict", "input", "len", "round", "pow", "sum",
        "list", "dict", "set", "map", "type", "id", "iter", "next",
    }
    unary_operand_min = UNARY

    def not_prec(self) -> int:
        return NOT

    def not_operand_min(self) -> int:
        return NOT

    def not_op(self, operand: str) -> str:
        return f"not {operand}"

    def boolean(self, v: bool) -> str:
        return "True" if v else "False"

    def binary(self, e: Binary) -> Tuple[str, int]:
        prec = BIN_PREC[e.op]
        left, right = self.binary_operands(e, prec)
        if e.op == "pow" and self.type_of(e.left) == INT and self.type_of(e.right) == INT and self.int_pow_needs_check(e):
            self.helpers.add("ipow")
            return f"_ipow({self.ex(e.left)}, {self.ex(e.right)})", ATOM
        op = {"and": "and", "or": "or", "div": "//", "mod": "%", "pow": "**"}.get(e.op, e.op)
        return f"{left} {op} {right}", prec

    def call(self, e: Call) -> str:
        args = [self.ex(a) for a in e.args]
        if e.func in {"sqrt", "floor", "ceil", "trunc"}:
            self.helpers.add("math")
            return f"math.{e.func}({args[0]})"
        if e.func == "pow":
            return f"float({args[0]}) ** {self.wrap(self.expr(e.args[1]), POW)}"
        return f"{e.func}({', '.join(args)})"

    def empty_body(self, depth: int) -> None:
        self.line(depth, "pass")

    def assign(self, s: PAssign, depth: int) -> None:
        self.line(depth, f"{self.ex(s.target)} = {self.ex(s.value)}")

    def read_call(self, target) -> str:
        t = self.types.of_name(target.name)
        return "_next()" if t == STR else "_read()"

    def input(self, s: PInput, depth: int) -> None:
        self.helpers.add("read")
        if all(isinstance(t, Var) for t in s.targets):
            lhs = ", ".join(self.ex(t) for t in s.targets)
            rhs = ", ".join(self.read_call(t) for t in s.targets)
            self.line(depth, f"{lhs} = {rhs}")
        else:
            for t in s.targets:
                self.line(depth, f"{self.ex(t)} = {self.read_call(t)}")

    def output(self, s: POutput, depth: int) -> None:
        self.line(depth, f"print({', '.join(self.ex(i) for i in s.items)})")

    def if_(self, s: PIf, depth: int, keyword: str = "if") -> None:
        self.line(depth, f"{keyword} {self.ex(s.cond)}:")
        self.body(s.then, depth + 1)
        if len(s.else_) == 1 and isinstance(s.else_[0], PIf):
            self.if_(s.else_[0], depth, "elif")
        elif s.else_:
            self.line(depth, "else:")
            self.body(s.else_, depth + 1)

    def while_(self, s: PWhile, depth: int) -> None:
        self.line(depth, f"while {self.ex(s.cond)}:")
        self.body(s.body, depth + 1)

    def repeat(self, s: PRepeat, depth: int) -> None:
        self.line(depth, "while True:")
        self.body(s.body, depth + 1)
        self.line(depth + 1, f"if {self.ex(s.until)}:")
        self.line(depth + 2, "break")

    def for_(self, s: PFor, depth: int) -> None:
        var = self.name(s.var)
        step = constant_value(s.step) if is_constant(s.step) else None
        int_bounds = all(self.type_of(x) == INT for x in (s.start, s.end, s.step))
        # range() ignores changes of the counter in the body and leaves a different value after the loop,
        # so it is used only when neither can be observed
        simple = s.var not in self.writes_in(s.body) and not self.counter_used_outside(s)
        if isinstance(step, int) and step != 0 and int_bounds and simple:
            end = s.end
            delta = 1 if step > 0 else -1
            if isinstance(end, Num) and not end.is_real:
                stop = str(end.value + delta)
            else:
                stop = f"{self.wrap(self.expr(end), ADD + 1)} {'+' if delta > 0 else '-'} 1"
            args = [self.ex(s.start), stop] + ([str(step)] if step != 1 else [])
            self.line(depth, f"for {var} in range({', '.join(args)}):")
            self.body(s.body, depth + 1)
            return
        # while form: same semantics as the C-like `for` (bound evaluated once before the counter is set,
        # counter changes in the body are honoured, after the loop the counter is the first value past the bound)
        if isinstance(step, (int, float)) and step != 0:
            end = self.loop_bound(s, s.end, depth, "{name} = {value}")
            self.line(depth, f"{var} = {self.ex(s.start)}")
            self.line(depth, f"while {var} {'<=' if step > 0 else '>='} {end}:")
            self.body(s.body, depth + 1)
            self.line(depth + 1, f"{var} {'+=' if step > 0 else '-='} {abs(step)}")
            return
        end_name, step_name = self.tmp("_end"), self.tmp("_step")
        self.line(depth, f"{end_name}, {step_name} = {self.ex(s.end)}, {self.ex(s.step)}")
        self.line(depth, f"{var} = {self.ex(s.start)}")
        self.line(depth, f"while ({var} <= {end_name}) if {step_name} > 0 else ({var} >= {end_name}):")
        self.body(s.body, depth + 1)
        self.line(depth + 1, f"{var} += {step_name}")

    def switch(self, s: PSwitch, depth: int) -> None:
        sel = s.expr
        if not isinstance(sel, Var):
            name = self.tmp("_sel")
            self.line(depth, f"{name} = {self.ex(sel)}")
            sel_code = name
        else:
            sel_code = self.ex(sel)
        keyword = "if"
        for case in s.cases:
            values = [self.ex(v) for v in case.values]
            cond = f"{sel_code} == {values[0]}" if len(values) == 1 else f"{sel_code} in ({', '.join(values)})"
            self.line(depth, f"{keyword} {cond}:")
            self.body(case.body, depth + 1)
            keyword = "elif"
        if s.default is not None:
            if s.cases:
                self.line(depth, "else:")
                self.body(s.default, depth + 1)
            else:
                self.body(s.default, depth)

    def halt(self, depth: int) -> None:
        self.line(depth, "return")

    def assemble(self) -> str:
        head = ["import sys"]
        if "math" in self.helpers:
            head.append("import math")
        if self.types.arrays:
            head.append("from collections import defaultdict")
        out = head + ["", ""]
        if "read" in self.helpers:
            out += [
                "_TOKENS = iter(sys.stdin.read().split())",
                "",
                "",
                "def _next():",
                "    return next(_TOKENS)",
                "",
                "",
                "def _read():",
                "    token = _next()",
                "    for convert in (int, float):",
                "        try:",
                "            return convert(token)",
                "        except ValueError:",
                "            pass",
                "    return token",
                "",
                "",
            ]
        if "ipow" in self.helpers:
            out += [
                "def _ipow(base, exp):",
                "    if exp < 0:",
                "        raise ValueError(\"negative exponent in integer power\")",
                "    return base ** exp",
                "",
                "",
            ]
        out.append("def main():")
        defaults = {INT: "int", REAL: "float", STR: "str", BOOL: "bool"}
        for arr, t in self.types.arrays.items():
            out.append(f"    {self.name(arr)} = defaultdict({defaults[t]})")
        body = self.lines or ["    pass"]
        out += body + ["", "", "main()", ""]
        return "\n".join(out)


# ============================================================================================ C-like


class CLikeEmitter(Emitter):
    def if_(self, s: PIf, depth: int, prefix: str = "if") -> None:
        self.line(depth, f"{prefix} ({self.ex(s.cond)}) {{")
        self.body(s.then, depth + 1)
        if len(s.else_) == 1 and isinstance(s.else_[0], PIf):
            self._else_if(s.else_[0], depth)
            return
        if s.else_:
            self.line(depth, "} else {")
            self.body(s.else_, depth + 1)
        self.line(depth, "}")

    def _else_if(self, s: PIf, depth: int) -> None:
        self.line(depth, f"}} else if ({self.ex(s.cond)}) {{")
        self.body(s.then, depth + 1)
        if len(s.else_) == 1 and isinstance(s.else_[0], PIf):
            self._else_if(s.else_[0], depth)
            return
        if s.else_:
            self.line(depth, "} else {")
            self.body(s.else_, depth + 1)
        self.line(depth, "}")

    def while_(self, s: PWhile, depth: int) -> None:
        self.line(depth, f"while ({self.ex(s.cond)}) {{")
        self.body(s.body, depth + 1)
        self.line(depth, "}")

    def repeat(self, s: PRepeat, depth: int) -> None:
        self.line(depth, "do {")
        self.body(s.body, depth + 1)
        self.line(depth, f"}} while ({self.ex(negate(s.until))});")

    def for_header(self, s: PFor, depth: int, end_decl: str) -> str:
        var = self.name(s.var)
        start = self.ex(s.start)
        step = constant_value(s.step) if is_constant(s.step) else None
        if isinstance(step, (int, float)) and step != 0:
            end = self.loop_bound(s, s.end, depth, end_decl)
            if step > 0:
                cond = f"{var} <= {end}"
                inc = f"{var}++" if step == 1 else f"{var} += {self.ex(s.step)}"
            else:
                cond = f"{var} >= {end}"
                inc = f"{var}--" if step == -1 else f"{var} -= {self.ex(Num(-step, isinstance(step, float)))}"
            return f"for ({var} = {start}; {cond}; {inc}) {{"
        end_name, step_name = self.tmp("_end"), self.tmp("_step")
        self.line(depth, end_decl.format(name=end_name, value=self.ex(s.end), type=self.decl_type(self.type_of(s.end))))
        self.line(depth, end_decl.format(name=step_name, value=self.ex(s.step), type=self.decl_type(self.type_of(s.step))))
        cond = f"{step_name} > 0 ? {var} <= {end_name} : {var} >= {end_name}"
        return f"for ({var} = {start}; {cond}; {var} += {step_name}) {{"

    def switch_if_chain(self, s: PSwitch, depth: int, temp_decl: str) -> None:
        sel = s.expr
        if not isinstance(sel, Var):
            name = self.tmp("_sel")
            self.line(depth, temp_decl.format(type=self.decl_type(self.type_of(sel)), name=name, value=self.ex(sel)))
            self.temp_types[name] = self.type_of(sel)
            sel = Var(name)
            self._renamed[name] = name
        conds = self.switch_conditions(s, sel)
        for i, (case, cond) in enumerate(zip(s.cases, conds)):
            self.line(depth, f"{'if' if i == 0 else '} else if'} ({self.ex(cond)}) {{")
            self.body(case.body, depth + 1)
        if s.default is not None:
            if s.cases:
                self.line(depth, "} else {")
                self.body(s.default, depth + 1)
                self.line(depth, "}")
            else:
                self.body(s.default, depth)
        elif s.cases:
            self.line(depth, "}")

    def native_switch(self, s: PSwitch, depth: int, halt_breaks: bool = True) -> None:
        self.line(depth, f"switch ({self.ex(s.expr)}) {{")
        for case in s.cases:
            for v in case.values[:-1]:
                self.line(depth + 1, f"case {self.ex(v)}:")
            self.line(depth + 1, f"case {self.ex(case.values[-1])}: {{")
            self.body(case.body, depth + 2)
            self.line(depth + 2, "break;")
            self.line(depth + 1, "}")
        if s.default is not None:
            self.line(depth + 1, "default: {")
            self.body(s.default, depth + 2)
            self.line(depth + 2, "break;")
            self.line(depth + 1, "}")
        self.line(depth, "}")


# ============================================================================================ C++


class CppEmitter(CLikeEmitter):
    lang = "C++"
    reserved = {
        "alignas", "alignof", "and", "and_eq", "asm", "auto", "bitand", "bitor", "bool", "break", "case", "catch",
        "char", "class", "compl", "const", "constexpr", "const_cast", "continue", "decltype", "default", "delete",
        "do", "double", "dynamic_cast", "else", "enum", "explicit", "export", "extern", "false", "float", "for",
        "friend", "goto", "if", "inline", "int", "long", "mutable", "namespace", "new", "noexcept", "not", "not_eq",
        "nullptr", "operator", "or", "or_eq", "private", "protected", "public", "register", "reinterpret_cast",
        "return", "short", "signed", "sizeof", "static", "static_assert", "static_cast", "struct", "switch",
        "template", "this", "throw", "true", "try", "typedef", "typeid", "typename", "union", "unsigned", "using",
        "virtual", "void", "volatile", "wchar_t", "while", "xor", "xor_eq", "main", "std", "NULL",
    }
    TYPES = {INT: "long long", REAL: "double", STR: "std::string", BOOL: "bool"}
    INIT = {INT: "0", REAL: "0", STR: '""', BOOL: "false"}

    def decl_type(self, t: str) -> str:
        return self.TYPES[t]

    def number(self, n: Num) -> str:
        if not n.is_real and abs(n.value) > INT32:
            return f"{n.value}LL"
        return super().number(n)

    def string(self, s: str) -> str:
        return f"std::string({json.dumps(s, ensure_ascii=False)})"

    def binary(self, e: Binary) -> Tuple[str, int]:
        prec = BIN_PREC[e.op]
        lt, rt = self.type_of(e.left), self.type_of(e.right)
        if e.op in {"div", "mod", "pow"}:
            a, b = self.ex(e.left), self.ex(e.right)
            if e.op == "pow":
                if lt == INT and rt == INT:
                    self.helpers.add("ipow")
                    return f"aimPow({a}, {b})", ATOM
                return f"std::pow((double)({a}), (double)({b}))", ATOM
            if lt == INT and rt == INT:
                self.helpers.add(e.op)
                return (f"aimFloorDiv({a}, {b})" if e.op == "div" else f"aimFloorMod({a}, {b})"), ATOM
            if e.op == "div":
                return f"(long long)std::floor((double)({a}) / ({b}))", ATOM
            return f"({a}) - ({b}) * std::floor((double)({a}) / ({b}))", ADD
        if e.op == "/":
            left = self.wrap(self.expr(e.left), UNARY)
            right = self.wrap(self.expr(e.right), ATOM)
            return f"(double){left} / {right}", MUL
        if e.op == "+" and STR in (lt, rt):
            left = self.as_string(e.left)
            right = self.as_string(e.right)
            return f"{left} + {right}", ADD
        left, right = self.binary_operands(e, prec)
        op = {"and": "&&", "or": "||"}.get(e.op, e.op)
        return f"{left} {op} {right}", prec

    def as_string(self, e: Expr) -> str:
        t = self.type_of(e)
        if t == STR:
            return self.wrap(self.expr(e), ADD)
        if t == BOOL:
            return f'std::string({self.ex(e)} ? "true" : "false")'
        return f"std::to_string({self.ex(e)})"

    def call(self, e: Call) -> str:
        args = [self.ex(a) for a in e.args]
        types = [self.type_of(a) for a in e.args]
        f = e.func
        if f == "abs":
            return f"std::llabs({args[0]})" if types[0] == INT else f"std::fabs({args[0]})"
        if f == "sqrt":
            return f"std::sqrt((double)({args[0]}))"
        if f in {"floor", "ceil", "trunc"}:
            return f"(long long)std::{f}((double)({args[0]}))"
        if f == "pow":
            return f"std::pow((double)({args[0]}), (double)({args[1]}))"
        if f in {"min", "max"}:
            t = REAL if REAL in types else (STR if STR in types else INT)
            code = args[0]
            for a in args[1:]:
                code = f"std::{f}<{self.TYPES[t]}>({code}, {a})"
            return code
        raise TypeError(f)  # pragma: no cover

    def assign(self, s: PAssign, depth: int) -> None:
        self.line(depth, f"{self.ex(s.target)} = {self.ex(s.value)};")

    def input(self, s: PInput, depth: int) -> None:
        self.line(depth, "std::cin >> " + " >> ".join(self.ex(t) for t in s.targets) + ";")

    def output(self, s: POutput, depth: int) -> None:
        parts = []
        for item in s.items:
            if self.type_of(item) == BOOL:
                parts.append(f'({self.ex(item)} ? "true" : "false")')
            elif isinstance(item, Str):
                parts.append(json.dumps(item.value, ensure_ascii=False))
            else:
                parts.append(self.wrap(self.expr(item), ATOM))
        self.line(depth, "std::cout << " + " << ' ' << ".join(parts) + " << '\\n';")

    def for_(self, s: PFor, depth: int) -> None:
        self.line(depth, self.for_header(s, depth, "const {type} {name} = {value};"))
        self.body(s.body, depth + 1)
        self.line(depth, "}")

    def switch(self, s: PSwitch, depth: int) -> None:
        all_int = self.type_of(s.expr) == INT and all(
            isinstance(constant_value(v), int) and not isinstance(constant_value(v), bool) for c in s.cases for v in c.values
        )
        if all_int and s.cases:
            self.native_switch(s, depth)
        else:
            self.switch_if_chain(s, depth, "const {type} {name} = {value};")

    def halt(self, depth: int) -> None:
        self.line(depth, "return 0;")

    def assemble(self) -> str:
        out = ["#include <cmath>", "#include <iomanip>", "#include <iostream>", "#include <stdexcept>",
               "#include <string>", "#include <vector>", ""]
        if "div" in self.helpers:
            out += ["static long long aimFloorDiv(long long a, long long b) {",
                    "    if (b == 0) throw std::runtime_error(\"division by zero\");",
                    "    long long q = a / b;",
                    "    if ((a % b != 0) && ((a < 0) != (b < 0))) q--;",
                    "    return q;", "}", ""]
        if "mod" in self.helpers:
            out += ["static long long aimFloorMod(long long a, long long b) {",
                    "    if (b == 0) throw std::runtime_error(\"division by zero\");",
                    "    long long r = a % b;",
                    "    if (r != 0 && ((r < 0) != (b < 0))) r += b;",
                    "    return r;", "}", ""]
        if "ipow" in self.helpers:
            out += ["static long long aimPow(long long base, long long exp) {",
                    "    if (exp < 0) throw std::domain_error(\"negative exponent in integer power\");",
                    "    long long result = 1;",
                    "    while (exp > 0) {",
                    "        if (exp & 1) result *= base;",
                    "        base *= base;",
                    "        exp >>= 1;",
                    "    }",
                    "    return result;", "}", ""]
        if self.types.arrays:
            out += ["template <class T>", "struct AimArr {", "    std::vector<T> v;",
                    "    T& operator[](long long i) {",
                    "        if (i < 0) throw std::out_of_range(\"negative array index\");",
                    "        if ((size_t)i >= v.size()) v.resize(i + 1);",
                    "        return v[i];", "    }", "};", ""]
        out += ["int main() {", "    std::ios::sync_with_stdio(false);", "    std::cin.tie(nullptr);",
                "    std::cout << std::setprecision(15);"]
        out += self.declarations()
        out += self.lines
        out += ["    return 0;", "}", ""]
        return "\n".join(out)

    def declarations(self) -> List[str]:
        groups: Dict[str, List[str]] = {}
        for n in self.first_appearance_order():
            if n in self.types.arrays:
                continue
            t = self.types.scalars.get(n, INT)
            groups.setdefault(t, []).append(f"{self.name(n)} = {self.INIT[t]}" if t != STR else self.name(n))
        lines = [f"    {self.TYPES[t]} {', '.join(names)};" for t, names in groups.items()]
        for n, t in self.types.arrays.items():
            lines.append(f"    AimArr<{self.TYPES[t]}> {self.name(n)};")
        return lines


# ============================================================================================ Java


class JavaEmitter(CLikeEmitter):
    lang = "Java"
    reserved = {
        "abstract", "assert", "boolean", "break", "byte", "case", "catch", "char", "class", "const", "continue",
        "default", "do", "double", "else", "enum", "extends", "final", "finally", "float", "for", "goto", "if",
        "implements", "import", "instanceof", "int", "interface", "long", "native", "new", "package", "private",
        "protected", "public", "return", "short", "static", "strictfp", "super", "switch", "synchronized", "this",
        "throw", "throws", "transient", "try", "void", "volatile", "while", "true", "false", "null", "var", "record",
        "yield", "Math", "String", "System", "Main", "out", "args", "in", "br", "st", "join", "next", "readLong",
        "readDouble", "readBool", "Long", "Double", "Boolean",
    }
    TYPES = {INT: "long", REAL: "double", STR: "String", BOOL: "boolean"}
    INIT = {INT: "0", REAL: "0", STR: '""', BOOL: "false"}
    ARR = {INT: "LongArr", REAL: "DoubleArr", STR: "StrArr", BOOL: "BoolArr"}

    def base_depth(self) -> int:
        return 3

    def decl_type(self, t: str) -> str:
        return self.TYPES[t]

    def number(self, n: Num) -> str:
        if not n.is_real and abs(n.value) > INT32:
            return f"{n.value}L"
        return super().number(n)

    def index_read(self, e: Index) -> str:
        idx = self.ex(e.index)
        if self.type_of(e.index) != INT:
            idx = f"(long) ({idx})"
        return f"{self.name(e.name)}.get({idx})"

    def binary(self, e: Binary) -> Tuple[str, int]:
        prec = BIN_PREC[e.op]
        lt, rt = self.type_of(e.left), self.type_of(e.right)
        if STR in (lt, rt) and e.op in {"==", "!=", "<", ">", "<=", ">="}:
            a = self.wrap(self.expr(e.left), ATOM)
            b = self.ex(e.right)
            if e.op == "==":
                return f"{a}.equals({b})", ATOM
            if e.op == "!=":
                return f"!{a}.equals({b})", UNARY
            return f"{a}.compareTo({b}) {e.op} 0", CMP
        if e.op in {"div", "mod", "pow"}:
            a, b = self.ex(e.left), self.ex(e.right)
            if e.op == "pow":
                if lt == INT and rt == INT:
                    self.helpers.add("ipow")
                    return f"aimPow({a}, {b})", ATOM
                return f"Math.pow({a}, {b})", ATOM
            if lt == INT and rt == INT:
                return (f"Math.floorDiv((long) ({a}), (long) ({b}))" if e.op == "div"
                        else f"Math.floorMod((long) ({a}), (long) ({b}))"), ATOM
            if e.op == "div":
                return f"(long) Math.floor((double) ({a}) / ({b}))", ATOM
            return f"({a}) - ({b}) * Math.floor((double) ({a}) / ({b}))", ADD
        if e.op == "/":
            left = self.wrap(self.expr(e.left), UNARY)
            right = self.wrap(self.expr(e.right), ATOM)
            return f"(double) {left} / {right}", MUL
        if e.op == "+" and STR in (lt, rt):
            left = self.ex(e.left) if lt == STR else f"String.valueOf({self.ex(e.left)})"
            return f"{self.wrap((left, ADD), ADD)} + {self.wrap(self.expr(e.right), ADD + 1)}", ADD
        left, right = self.binary_operands(e, prec)
        op = {"and": "&&", "or": "||"}.get(e.op, e.op)
        return f"{left} {op} {right}", prec

    def call(self, e: Call) -> str:
        args = [self.ex(a) for a in e.args]
        f = e.func
        if f == "abs":
            return f"Math.abs({args[0]})"
        if f == "sqrt":
            return f"Math.sqrt({args[0]})"
        if f in {"floor", "ceil"}:
            return f"(long) Math.{f}({args[0]})"
        if f == "trunc":
            return f"(long) ({args[0]})"
        if f == "pow":
            return f"Math.pow({args[0]}, {args[1]})"
        if f in {"min", "max"}:
            code = args[0]
            for a in args[1:]:
                code = f"Math.{f}({code}, {a})"
            return code
        raise TypeError(f)  # pragma: no cover

    def assign(self, s: PAssign, depth: int) -> None:
        if isinstance(s.target, Index):
            idx = self.ex(s.target.index)
            if self.type_of(s.target.index) != INT:
                idx = f"(long) ({idx})"
            self.line(depth, f"{self.name(s.target.name)}.set({idx}, {self.ex(s.value)});")
        else:
            self.line(depth, f"{self.ex(s.target)} = {self.ex(s.value)};")

    def reader(self, t: str) -> str:
        return {INT: "readLong()", REAL: "readDouble()", STR: "next()", BOOL: "readBool()"}[t]

    def input(self, s: PInput, depth: int) -> None:
        for target in s.targets:
            t = self.types.of_name(target.name)
            if isinstance(target, Index):
                self.line(depth, f"{self.name(target.name)}.set({self.ex(target.index)}, {self.reader(t)});")
            else:
                self.line(depth, f"{self.ex(target)} = {self.reader(t)};")

    def output(self, s: POutput, depth: int) -> None:
        self.line(depth, f"out.println(join({', '.join(self.ex(i) for i in s.items)}));")

    def for_(self, s: PFor, depth: int) -> None:
        self.line(depth, self.for_header(s, depth, "final {type} {name} = {value};"))
        self.body(s.body, depth + 1)
        self.line(depth, "}")

    def switch(self, s: PSwitch, depth: int) -> None:
        self.switch_if_chain(s, depth, "final {type} {name} = {value};")

    def halt(self, depth: int) -> None:
        self.line(depth, "return;")

    def assemble(self) -> str:
        out = ["import java.io.*;", "import java.util.*;", "", "public class Main {",
               "    static BufferedReader br = new BufferedReader(new InputStreamReader(System.in));",
               "    static StringTokenizer st;", "",
               "    static String next() throws IOException {",
               "        while (st == null || !st.hasMoreTokens()) {",
               "            String line = br.readLine();",
               "            if (line == null) throw new EOFException(\"not enough input\");",
               "            st = new StringTokenizer(line);", "        }",
               "        return st.nextToken();", "    }", "",
               "    static long readLong() throws IOException { return Long.parseLong(next()); }",
               "    static double readDouble() throws IOException { return Double.parseDouble(next()); }",
               "    static boolean readBool() throws IOException { return Boolean.parseBoolean(next()); }", "",
               "    static String join(Object... items) {",
               "        StringBuilder sb = new StringBuilder();",
               "        for (int i = 0; i < items.length; i++) {",
               "            if (i > 0) sb.append(' ');",
               "            sb.append(items[i]);", "        }",
               "        return sb.toString();", "    }", ""]
        if "ipow" in self.helpers:
            out += ["    static long aimPow(long base, long exp) {",
                    "        if (exp < 0) throw new ArithmeticException(\"negative exponent in integer power\");",
                    "        long result = 1;",
                    "        while (exp > 0) {", "            if ((exp & 1) == 1) result *= base;",
                    "            base *= base;", "            exp >>= 1;", "        }", "        return result;",
                    "    }", ""]
        for t in sorted(set(self.types.arrays.values())):
            cls, jt = self.ARR[t], self.TYPES[t]
            is_str = t == STR  # String[] must be pre-filled with "" (default would be null)
            out += [f"    static class {cls} {{",
                    f"        {jt}[] v = new {jt}[16];",
                    *(["        { Arrays.fill(v, \"\"); }"] if is_str else []),
                    "        void ensure(long i) {",
                    "            if (i < 0) throw new IndexOutOfBoundsException(\"negative array index\");",
                    "            if (i >= v.length) {",
                    "                int old = v.length;",
                    f"                v = Arrays.copyOf(v, (int) Math.max(i + 1, old * 2L));",
                    *(["                Arrays.fill(v, old, v.length, \"\");"] if is_str else []),
                    "            }",
                    "        }",
                    f"        {jt} get(long i) {{ ensure(i); return v[(int) i]; }}",
                    f"        void set(long i, {jt} x) {{ ensure(i); v[(int) i] = x; }}",
                    "    }", ""]
        out += ["    public static void main(String[] args) throws IOException {",
                "        PrintWriter out = new PrintWriter(new BufferedWriter(new OutputStreamWriter(System.out)));",
                "        try {"]
        out += self.declarations()
        out += self.lines
        out += ["        } finally {", "            out.flush();", "        }", "    }", "}", ""]
        return "\n".join(out)

    def declarations(self) -> List[str]:
        lines = []
        groups: Dict[str, List[str]] = {}
        for n in self.first_appearance_order():
            if n in self.types.arrays:
                continue
            t = self.types.scalars.get(n, INT)
            groups.setdefault(t, []).append(f"{self.name(n)} = {self.INIT[t]}")
        for t, names in groups.items():
            lines.append(f"            {self.TYPES[t]} {', '.join(names)};")
        for n, t in self.types.arrays.items():
            lines.append(f"            {self.ARR[t]} {self.name(n)} = new {self.ARR[t]}();")
        return lines


# ============================================================================================ JavaScript


class JsEmitter(CLikeEmitter):
    lang = "JavaScript"
    reserved = {
        "break", "case", "catch", "class", "const", "continue", "debugger", "default", "delete", "do", "else",
        "export", "extends", "false", "finally", "for", "function", "if", "import", "in", "instanceof", "new",
        "null", "return", "super", "switch", "this", "throw", "true", "try", "typeof", "var", "void", "while",
        "with", "yield", "let", "static", "enum", "await", "implements", "package", "protected", "interface",
        "private", "public", "arguments", "eval", "undefined", "NaN", "Infinity", "Math", "Number", "String",
        "require", "process", "console", "main", "of",
    }
    unary_operand_min = ATOM  # `-x ** 2` is a SyntaxError in JS

    def index_read(self, e: Index) -> str:
        default = {INT: "0", REAL: "0", STR: '""', BOOL: "false"}[self.types.arrays.get(e.name, INT)]
        return f"({self.name(e.name)}[{self.ex(e.index)}] ?? {default})"

    def binary(self, e: Binary) -> Tuple[str, int]:
        prec = BIN_PREC[e.op]
        if e.op in {"div", "mod"}:
            self.helpers.add(e.op)
            fn = "_floorDiv" if e.op == "div" else "_floorMod"
            return f"{fn}({self.ex(e.left)}, {self.ex(e.right)})", ATOM
        if e.op == "pow" and self.type_of(e.left) == INT and self.type_of(e.right) == INT and self.int_pow_needs_check(e):
            self.helpers.add("ipow")
            return f"_ipow({self.ex(e.left)}, {self.ex(e.right)})", ATOM
        left, right = self.binary_operands(e, prec)
        op = {"and": "&&", "or": "||", "==": "===", "!=": "!==", "pow": "**"}.get(e.op, e.op)
        return f"{left} {op} {right}", prec

    def call(self, e: Call) -> str:
        args = ", ".join(self.ex(a) for a in e.args)
        return f"Math.{e.func}({args})"

    def assign(self, s: PAssign, depth: int) -> None:
        self.line(depth, f"{self.ex(s.target) if isinstance(s.target, Var) else self._lhs(s.target)} = {self.ex(s.value)};")

    def _lhs(self, target: Index) -> str:
        return f"{self.name(target.name)}[{self.ex(target.index)}]"

    def input(self, s: PInput, depth: int) -> None:
        self.helpers.add("read")
        for t in s.targets:
            lhs = self.ex(t) if isinstance(t, Var) else self._lhs(t)
            reader = "_next()" if self.types.of_name(t.name) == STR else "_read()"
            self.line(depth, f"{lhs} = {reader};")

    def output(self, s: POutput, depth: int) -> None:
        self.line(depth, f"_out.push([{', '.join(self.ex(i) for i in s.items)}].join(\" \"));")

    def for_(self, s: PFor, depth: int) -> None:
        self.line(depth, self.for_header(s, depth, "const {name} = {value};"))
        self.body(s.body, depth + 1)
        self.line(depth, "}")

    def switch(self, s: PSwitch, depth: int) -> None:
        if s.cases:
            self.native_switch(s, depth)
        elif s.default is not None:
            self.body(s.default, depth)

    def halt(self, depth: int) -> None:
        self.line(depth, "return;")

    def assemble(self) -> str:
        out = ['"use strict";', ""]
        if "read" in self.helpers:
            out += ['const _tokens = require("fs").readFileSync(0, "utf8").split(/\\s+/).filter((t) => t.length > 0);',
                    "let _pos = 0;", "",
                    "function _next() {",
                    '    if (_pos >= _tokens.length) throw new Error("not enough input");',
                    "    return _tokens[_pos++];", "}", "",
                    "function _read() {",
                    "    const token = _next();",
                    "    const value = Number(token);",
                    "    return Number.isNaN(value) ? token : value;", "}", ""]
        if "ipow" in self.helpers:
            out += ["function _ipow(base, exp) {", '    if (exp < 0) throw new Error("negative exponent in integer power");',
                    "    return base ** exp;", "}", ""]
        if "div" in self.helpers:
            out += ["function _floorDiv(a, b) {", '    if (b === 0) throw new Error("division by zero");',
                    "    return Math.floor(a / b);", "}", ""]
        if "mod" in self.helpers:
            out += ["function _floorMod(a, b) {", '    if (b === 0) throw new Error("division by zero");',
                    "    return ((a % b) + b) % b;", "}", ""]
        out += ["const _out = [];", "", "function main() {"]
        decls = []
        for n in self.first_appearance_order():
            if n in self.types.arrays:
                decls.append(f"{self.name(n)} = []")
            else:
                t = self.types.scalars.get(n, INT)
                decls.append(f"{self.name(n)} = {({INT: '0', REAL: '0', STR: chr(34) * 2, BOOL: 'false'})[t]}")
        if decls:
            out.append(f"    let {', '.join(decls)};")
        out += self.lines
        out += ["}", "", "main();", 'process.stdout.write(_out.length ? _out.join("\\n") + "\\n" : "");', ""]
        return "\n".join(out)


EMITTERS = {"python": PythonEmitter, "cpp": CppEmitter, "java": JavaEmitter, "javascript": JsEmitter}


def emit(program: Program, language: str, types: TypeInfo) -> Tuple[str, List[str]]:
    emitter = EMITTERS[language](program, types)
    code = emitter.emit()
    return code, emitter.notes
