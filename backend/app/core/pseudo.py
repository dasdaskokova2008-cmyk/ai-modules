"""Structured pseudocode: AST, printer (with line→block mapping) and parser.

Canonical text (lowercase Russian, 4-space indentation):

    начало
        ввод n
        s := 0
        для i от 1 до n делать
            s := s + i
        конец для
        если s > 10 то
            вывод "много"
        иначе если s > 5 то
            вывод "средне"
        иначе
            вывод "мало"
        конец если
        пока n > 0 делать … конец пока
        повторять … до n = 0
        выбор d
            при 1, 2:
                …
            иначе:
                …
        конец выбора
        стоп
    конец
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple, Union

from .expr import (
    Assign, Expr, LabelError, LValue, Num, Parser, expr_to_text, lvalue_to_text,
)
from .labels import parse_case_label, parse_input, parse_output


@dataclass
class PAssign:
    target: LValue
    value: Expr
    node_id: Optional[str] = None


@dataclass
class PInput:
    targets: List[LValue]
    node_id: Optional[str] = None


@dataclass
class POutput:
    items: List[Expr]
    node_id: Optional[str] = None


@dataclass
class PIf:
    cond: Expr
    then: List["PStmt"]
    else_: List["PStmt"] = field(default_factory=list)
    node_id: Optional[str] = None


@dataclass
class PWhile:
    cond: Expr
    body: List["PStmt"]
    node_id: Optional[str] = None


@dataclass
class PRepeat:
    body: List["PStmt"]
    until: Expr
    node_id: Optional[str] = None


@dataclass
class PFor:
    var: str
    start: Expr
    end: Expr
    step: Expr
    body: List["PStmt"]
    node_id: Optional[str] = None


@dataclass
class PCase:
    values: List[Expr]
    body: List["PStmt"]
    edge_id: Optional[str] = None


@dataclass
class PSwitch:
    expr: Expr
    cases: List[PCase]
    default: Optional[List["PStmt"]] = None
    node_id: Optional[str] = None


@dataclass
class PHalt:
    node_id: Optional[str] = None


PStmt = Union[PAssign, PInput, POutput, PIf, PWhile, PRepeat, PFor, PSwitch, PHalt]


@dataclass
class Program:
    body: List[PStmt]


class PseudocodeError(Exception):
    def __init__(self, message: str, line: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.line = line

    def __str__(self) -> str:
        return f"Строка {self.line}: {self.message}" if self.line else self.message


# --------------------------------------------------------------------------------------------
# Printer
# --------------------------------------------------------------------------------------------

INDENT = "    "


@dataclass
class PrintedLine:
    text: str
    node_ids: List[str]


def print_program(program: Program) -> Tuple[str, List[PrintedLine]]:
    lines: List[PrintedLine] = [PrintedLine("начало", [])]

    def emit(text: str, depth: int, node_id: Optional[str]) -> None:
        lines.append(PrintedLine(INDENT * depth + text, [node_id] if node_id else []))

    def block(stmts: List[PStmt], depth: int) -> None:
        for s in stmts:
            stmt(s, depth)

    def stmt(s: PStmt, depth: int, else_if: bool = False) -> None:
        if isinstance(s, PAssign):
            emit(f"{lvalue_to_text(s.target)} := {expr_to_text(s.value)}", depth, s.node_id)
        elif isinstance(s, PInput):
            emit("ввод " + ", ".join(lvalue_to_text(t) for t in s.targets), depth, s.node_id)
        elif isinstance(s, POutput):
            emit("вывод " + ", ".join(expr_to_text(i) for i in s.items), depth, s.node_id)
        elif isinstance(s, PHalt):
            emit("стоп", depth, s.node_id)
        elif isinstance(s, PIf):
            prefix = "иначе если" if else_if else "если"
            emit(f"{prefix} {expr_to_text(s.cond)} то", depth, s.node_id)
            block(s.then, depth + 1)
            if len(s.else_) == 1 and isinstance(s.else_[0], PIf):
                stmt(s.else_[0], depth, else_if=True)
                return
            if s.else_:
                emit("иначе", depth, s.node_id)
                block(s.else_, depth + 1)
            emit("конец если", depth, s.node_id)
        elif isinstance(s, PWhile):
            emit(f"пока {expr_to_text(s.cond)} делать", depth, s.node_id)
            block(s.body, depth + 1)
            emit("конец пока", depth, s.node_id)
        elif isinstance(s, PRepeat):
            emit("повторять", depth, None)
            block(s.body, depth + 1)
            emit(f"до {expr_to_text(s.until)}", depth, s.node_id)
        elif isinstance(s, PFor):
            step = "" if isinstance(s.step, Num) and s.step.value == 1 else f" шаг {expr_to_text(s.step)}"
            emit(f"для {s.var} от {expr_to_text(s.start)} до {expr_to_text(s.end)}{step} делать", depth, s.node_id)
            block(s.body, depth + 1)
            emit("конец для", depth, s.node_id)
        elif isinstance(s, PSwitch):
            emit(f"выбор {expr_to_text(s.expr)}", depth, s.node_id)
            for case in s.cases:
                emit("при " + ", ".join(expr_to_text(v) for v in case.values) + ":", depth + 1, s.node_id)
                block(case.body, depth + 2)
            if s.default is not None:
                emit("иначе:", depth + 1, s.node_id)
                block(s.default, depth + 2)
            emit("конец выбора", depth, s.node_id)
        else:  # pragma: no cover
            raise TypeError(s)

    block(program.body, 1)
    lines.append(PrintedLine("конец", []))
    return "\n".join(l.text for l in lines), lines


# --------------------------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------------------------

_RE_IF = re.compile(r"^если\s+(.+?)\s+то$", re.I)
_RE_ELSE_IF = re.compile(r"^иначе\s+если\s+(.+?)\s+то$", re.I)
_RE_WHILE = re.compile(r"^пока\s+(.+?)(?:\s+делать)?$", re.I)
_RE_FOR = re.compile(r"^для\s+(.+?)(?:\s+делать)?$", re.I)
_RE_UNTIL = re.compile(r"^до\s+(.+)$", re.I)
_RE_SWITCH = re.compile(r"^выбор\s+(.+)$", re.I)
_RE_CASE = re.compile(r"^при\s+(.+?):?$", re.I)


@dataclass
class _Frame:
    kind: str  # program | if | while | for | repeat | switch | case
    node: object
    target: List[PStmt]
    line: int


def _expr(text: str, line: int) -> Expr:
    try:
        p = Parser(text)
        e = p.parse_expr()
        p.expect_end()
        return e
    except LabelError as exc:
        raise PseudocodeError(f"{exc.message} в «{text}»", line) from None


def parse_program(text: str) -> Program:
    from .labels import parse_loop  # local import to avoid cycles

    raw_lines = [l.rstrip() for l in (text or "").replace("\r", "").split("\n")]
    lines = [(i + 1, l.strip()) for i, l in enumerate(raw_lines) if l.strip() and not l.strip().startswith("//")]
    if not lines:
        raise PseudocodeError("Псевдокод пуст")
    first_no, first = lines[0]
    last_no, last = lines[-1]
    if first.lower() != "начало":
        raise PseudocodeError("Псевдокод должен начинаться со слова «начало»", first_no)
    if last.lower() != "конец":
        raise PseudocodeError("Псевдокод должен заканчиваться словом «конец»", last_no)

    program = Program([])
    stack: List[_Frame] = [_Frame("program", program, program.body, first_no)]

    def top() -> _Frame:
        return stack[-1]

    def close(kind: str, line_no: int, word: str) -> _Frame:
        # an open `case` frame is closed implicitly by the end of its switch
        if kind == "switch" and top().kind == "case":
            stack.pop()
        frame = top()
        if frame.kind != kind:
            raise PseudocodeError(f"«{word}» без соответствующего начала конструкции", line_no)
        stack.pop()
        return frame

    has_else: set = set()  # id() of PIf nodes whose «иначе» part has started

    for line_no, line in lines[1:-1]:
        low = line.lower()
        m_else_if = _RE_ELSE_IF.match(line)
        if m_else_if:
            frame = top()
            if frame.kind != "if":
                raise PseudocodeError("«иначе если» вне конструкции «если»", line_no)
            node: PIf = frame.node  # type: ignore[assignment]  # innermost PIf of the chain
            if id(node) in has_else:
                raise PseudocodeError("«иначе если» после «иначе»", line_no)
            inner = PIf(_expr(m_else_if.group(1), line_no), [])
            node.else_ = [inner]
            frame.node = inner
            frame.target = inner.then
            continue
        if low == "иначе":
            frame = top()
            if frame.kind != "if":
                raise PseudocodeError("«иначе» вне конструкции «если»", line_no)
            node = frame.node  # type: ignore[assignment]
            if id(node) in has_else:
                raise PseudocodeError("Повторное «иначе» в одной конструкции «если»", line_no)
            has_else.add(id(node))
            frame.target = node.else_
            continue
        if low in {"конец если", "все", "всё", "кесли"}:
            close("if", line_no, line)
            continue
        if low in {"конец пока", "кц"}:
            close("while", line_no, line)
            continue
        if low == "конец для":
            close("for", line_no, line)
            continue
        if low in {"конец выбора", "конец выбор"}:
            close("switch", line_no, line)
            continue
        if low == "повторять":
            node = PRepeat([], None)  # type: ignore[arg-type]
            top().target.append(node)
            stack.append(_Frame("repeat", node, node.body, line_no))
            continue
        m = _RE_UNTIL.match(line)
        if m and top().kind == "repeat":
            frame = stack.pop()
            frame.node.until = _expr(m.group(1), line_no)  # type: ignore[attr-defined]
            continue
        m = _RE_IF.match(line)
        if m:
            node = PIf(_expr(m.group(1), line_no), [])
            top().target.append(node)
            stack.append(_Frame("if", node, node.then, line_no))
            continue
        m = _RE_WHILE.match(line)
        if m:
            node = PWhile(_expr(m.group(1), line_no), [])
            top().target.append(node)
            stack.append(_Frame("while", node, node.body, line_no))
            continue
        m = _RE_FOR.match(line)
        if m:
            try:
                header = parse_loop(m.group(1))
            except LabelError as exc:
                raise PseudocodeError(exc.message, line_no) from None
            node = PFor(header.var, header.start, header.end, header.step, [])
            top().target.append(node)
            stack.append(_Frame("for", node, node.body, line_no))
            continue
        m = _RE_SWITCH.match(line)
        if m:
            node = PSwitch(_expr(m.group(1), line_no), [])
            top().target.append(node)
            stack.append(_Frame("switch", node, [], line_no))
            continue
        m = _RE_CASE.match(line)
        if m or low in {"иначе:"}:
            if top().kind == "case":
                stack.pop()
            frame = top()
            if frame.kind != "switch":
                raise PseudocodeError("Ветвь «при …:» вне конструкции «выбор»", line_no)
            sw: PSwitch = frame.node  # type: ignore[assignment]
            if low == "иначе:":
                if sw.default is not None:
                    raise PseudocodeError("Повторная ветвь «иначе:» в конструкции «выбор»", line_no)
                sw.default = []
                stack.append(_Frame("case", sw, sw.default, line_no))
            else:
                try:
                    values = parse_case_label(m.group(1)).values
                except LabelError as exc:
                    raise PseudocodeError(exc.message, line_no) from None
                case = PCase(values, [])
                sw.cases.append(case)
                stack.append(_Frame("case", case, case.body, line_no))
            continue
        if top().kind == "switch":
            raise PseudocodeError("Внутри «выбор» ожидалась ветвь «при …:» или «иначе:»", line_no)
        if low == "стоп":
            top().target.append(PHalt())
            continue
        if low.startswith("ввод"):
            try:
                top().target.append(PInput(parse_input(line).targets))
            except LabelError as exc:
                raise PseudocodeError(exc.message, line_no) from None
            continue
        if low.startswith("вывод"):
            try:
                top().target.append(POutput(parse_output(line).items))
            except LabelError as exc:
                raise PseudocodeError(exc.message, line_no) from None
            continue
        try:
            p = Parser(line)
            a: Assign = p.parse_assignment()
            p.expect_end()
        except LabelError as exc:
            raise PseudocodeError(f"{exc.message}: «{line}»", line_no) from None
        top().target.append(PAssign(a.target, a.value))

    if top().kind == "case":
        stack.pop()
    if len(stack) != 1:
        frame = stack[-1]
        names = {"if": "если", "while": "пока", "for": "для", "repeat": "повторять", "switch": "выбор"}
        raise PseudocodeError(f"Конструкция «{names.get(frame.kind, frame.kind)}» не закрыта", frame.line)
    return program


def walk(stmts: List[PStmt]):
    """Depth-first iteration over all statements."""
    for s in stmts:
        yield s
        if isinstance(s, PIf):
            yield from walk(s.then)
            yield from walk(s.else_)
        elif isinstance(s, (PWhile, PRepeat, PFor)):
            yield from walk(s.body)
        elif isinstance(s, PSwitch):
            for c in s.cases:
                yield from walk(c.body)
            if s.default:
                yield from walk(s.default)


def count_statements(program: Program) -> int:
    return sum(1 for _ in walk(program.body))
