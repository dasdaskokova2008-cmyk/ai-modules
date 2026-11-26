"""Parsing of block labels per block type.

Each block type has its own mini-syntax built on top of the expression parser:
    process : one or more assignments separated by ';' or new lines     s := s + i; i := i + 1
    input   : [ввод] list of variables / array elements                  ввод a, b, x[i]
    output  : [вывод] list of expressions / strings                      вывод "Ответ:", s
    decision: boolean expression, optional '?' / 'если … то'            a > b?
    switch  : selector expression                                        выбор day
    loop    : для i от a до b [шаг s] | i = a, b[, s] | i := a .. b     для i от 1 до n
    case edge label: comma separated constants or «иначе»               1, 2
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Set, Union

from .expr import (
    Assign, Bool, Expr, Index, LabelError, LValue, Num, Parser, Str, Unary, Var, vars_read,
)


@dataclass
class ProcessBlock:
    assigns: List[Assign]


@dataclass
class InputBlock:
    targets: List[LValue]


@dataclass
class OutputBlock:
    items: List[Expr]


@dataclass
class ConditionBlock:
    expr: Expr


@dataclass
class SwitchBlock:
    expr: Expr


@dataclass
class LoopBlock:
    var: str
    start: Expr
    end: Expr
    step: Expr = field(default_factory=lambda: Num(1))


@dataclass
class CaseLabel:
    values: List[Expr]
    is_default: bool = False


ParsedBlock = Union[ProcessBlock, InputBlock, OutputBlock, ConditionBlock, SwitchBlock, LoopBlock, None]


def _strip_leading_word(p: Parser, *canonical: str) -> bool:
    if p.peek().is_word(*canonical):
        p.next()
        if p.peek().is_op(":"):
            p.next()
        return True
    return False


def _skip_separators(p: Parser) -> None:
    while p.peek().kind == "NL" or p.peek().is_op(";"):
        p.next()


def parse_process(label: str) -> ProcessBlock:
    p = Parser(label)
    assigns: List[Assign] = []
    _skip_separators(p)
    while not p.at_end():
        assigns.append(p.parse_assignment())
        tok = p.peek()
        if tok.kind == "EOF":
            break
        if tok.kind == "NL" or tok.is_op(";"):
            _skip_separators(p)
            continue
        if tok.is_op(","):
            raise LabelError("Разделяйте операции точкой с запятой «;» или переносом строки", tok.pos)
        raise LabelError(f"Ожидался конец операции, а встретилось «{tok.value or p.text[tok.pos:]}»", tok.pos)
    if not assigns:
        raise LabelError("Блок действия пуст — запишите операцию, например «s := 0»")
    return ProcessBlock(assigns)


def parse_input(label: str) -> InputBlock:
    p = Parser(label)
    p.skip_newlines()
    _strip_leading_word(p, "input")
    targets: List[LValue] = []
    while not p.at_end():
        p.skip_newlines()
        start_tok = p.peek()
        lv = p.try_parse_lvalue()
        if lv is None:
            if start_tok.kind == "CYR":
                raise LabelError(f"«{start_tok.value}» — имена переменных пишутся латиницей", start_tok.pos)
            raise LabelError("В блоке ввода перечисляются только переменные через запятую", start_tok.pos)
        targets.append(lv)
        tok = p.peek()
        if tok.is_op(",") or tok.is_op(";") or tok.kind == "NL":
            p.next()
            continue
        if tok.kind == "EOF":
            break
        raise LabelError("В блоке ввода перечисляются только переменные через запятую", tok.pos)
    if not targets:
        raise LabelError("Укажите, какие переменные вводятся, например «ввод a, b»")
    return InputBlock(targets)


def parse_output(label: str) -> OutputBlock:
    p = Parser(label)
    p.skip_newlines()
    _strip_leading_word(p, "output")
    items: List[Expr] = []
    while not p.at_end():
        p.skip_newlines()
        items.append(p.parse_expr())
        tok = p.peek()
        if tok.is_op(",") or tok.is_op(";") or tok.kind == "NL":
            p.next()
            continue
        if tok.kind == "EOF":
            break
        raise LabelError(f"Ожидалась запятая между выводимыми значениями", tok.pos)
    if not items:
        raise LabelError("Укажите, что выводится, например «вывод s»")
    return OutputBlock(items)


def parse_condition(label: str) -> ConditionBlock:
    p = Parser(label)
    p.skip_newlines()
    _strip_leading_word(p, "if")
    expr = p.parse_expr()
    if p.peek().is_op("?"):
        p.next()
    if p.peek().is_word("then"):
        p.next()
    p.expect_end()
    return ConditionBlock(expr)


def paired_loop_label(node_type: str, label: str) -> tuple[str, str]:
    lines = label.split("\n")
    if len(lines) > 2:
        raise LabelError("В блоке цикла должно быть две строки: название и условие выхода")
    first, second = (line.strip() for line in (lines + [""])[:2])
    name, condition = (first, second) if node_type == "loop_start" else (second, first)
    if not name:
        line_number = "первой" if node_type == "loop_start" else "второй"
        raise LabelError(f"Укажите название цикла в {line_number} строке")
    return name, condition


def parse_switch(label: str) -> SwitchBlock:
    p = Parser(label)
    p.skip_newlines()
    _strip_leading_word(p, "switch")
    expr = p.parse_expr()
    if p.peek().is_op("?"):
        p.next()
    p.expect_end()
    return SwitchBlock(expr)


def parse_loop(label: str) -> LoopBlock:
    p = Parser(label)
    p.skip_newlines()
    _strip_leading_word(p, "for")
    tok = p.next()
    if tok.kind != "IDENT":
        if tok.kind == "CYR":
            raise LabelError(f"«{tok.value}» — переменная цикла пишется латиницей", tok.pos)
        raise LabelError("Ожидалась переменная цикла: «для i от 1 до n»", tok.pos)
    var = tok.value
    sep = p.next()
    if not (sep.is_word("from") or sep.is_op(":=", "=")):
        raise LabelError("Ожидалось «от» (или «=»): «для i от 1 до n»", sep.pos)
    start = p.parse_expr()
    sep = p.next()
    if not (sep.is_word("to") or sep.is_op("..", ",")):
        raise LabelError("Ожидалось «до»: «для i от 1 до n»", sep.pos)
    end = p.parse_expr()
    step: Expr = Num(1)
    if p.peek().is_word("step") or p.peek().is_op(","):
        p.next()
        step = p.parse_expr()
    p.expect_end()
    return LoopBlock(var, start, end, step)


def parse_case_label(text: str) -> CaseLabel:
    raw = (text or "").strip()
    low = raw.lower().strip(":").strip()
    if low in {"иначе", "default", "else", "другое", "прочее", "по умолчанию"}:
        return CaseLabel([], True)
    for prefix in ("при ", "case ", "случай "):
        if low.startswith(prefix):
            raw = raw[len(prefix):]
            break
    raw = raw.strip().rstrip(":")
    if not raw:
        raise LabelError("Подпишите ветвь выбора значением (например «1» или «2, 3») или словом «иначе»")
    p = Parser(raw)
    values: List[Expr] = []
    while True:
        tok = p.peek()
        value = p.parse_expr()
        if not isinstance(value, (Num, Str, Bool)):
            raise LabelError("Значение ветви выбора должно быть константой (число или строка)", tok.pos)
        values.append(value)
        if p.peek().is_op(","):
            p.next()
            continue
        break
    p.expect_end()
    return CaseLabel(values)


def parse_block(node_type: str, label: str) -> ParsedBlock:
    if node_type == "process":
        return parse_process(label)
    if node_type == "input":
        return parse_input(label)
    if node_type == "output":
        return parse_output(label)
    if node_type == "decision":
        return parse_condition(label)
    if node_type == "switch":
        return parse_switch(label)
    if node_type == "loop":
        return parse_loop(label)
    if node_type in ("loop_start", "loop_end"):
        _, condition = paired_loop_label(node_type, label)
        return parse_condition(condition) if condition else None
    return None


# --------------------------------------------------------------------------------------------
# Data-flow facts per block
# --------------------------------------------------------------------------------------------


def block_writes(block: ParsedBlock) -> Set[str]:
    if isinstance(block, ProcessBlock):
        return {a.target.name for a in block.assigns}
    if isinstance(block, InputBlock):
        return {t.name for t in block.targets}
    if isinstance(block, LoopBlock):
        return {block.var}
    return set()


def block_reads(block: ParsedBlock) -> Set[str]:
    names: List[str] = []
    if isinstance(block, ProcessBlock):
        for a in block.assigns:
            names += vars_read(a)
    elif isinstance(block, InputBlock):
        for t in block.targets:
            if isinstance(t, Index):
                names += vars_read(t.index)
    elif isinstance(block, OutputBlock):
        for item in block.items:
            names += vars_read(item)
    elif isinstance(block, (ConditionBlock, SwitchBlock)):
        names += vars_read(block.expr)
    elif isinstance(block, LoopBlock):
        names += vars_read(block.start) + vars_read(block.end) + vars_read(block.step)
    return set(names)


def array_names(block: ParsedBlock) -> Set[str]:
    """Names used with an index anywhere in the block (they are arrays)."""
    found: Set[str] = set()

    def walk(e) -> None:
        if isinstance(e, Index):
            found.add(e.name)
            walk(e.index)
        elif hasattr(e, "__dataclass_fields__"):
            for f in e.__dataclass_fields__:
                v = getattr(e, f)
                if isinstance(v, list):
                    for x in v:
                        walk(x)
                else:
                    walk(v)

    walk(block)
    return found


def is_constant(expr: Expr) -> bool:
    if isinstance(expr, (Num, Str, Bool)):
        return True
    if isinstance(expr, Unary) and expr.op == "-":
        return is_constant(expr.operand)
    return False


def constant_value(expr: Expr) -> Optional[object]:
    if isinstance(expr, (Num, Str, Bool)):
        return expr.value
    if isinstance(expr, Unary) and expr.op == "-" and isinstance(expr.operand, Num):
        return -expr.operand.value
    return None


def is_plain_var(expr: Expr) -> bool:
    return isinstance(expr, Var)
