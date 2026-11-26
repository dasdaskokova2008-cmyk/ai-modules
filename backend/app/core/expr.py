"""Label language: tokenizer, expression AST and Pratt parser.

Shared by every module that needs to understand block labels (validator, structurer, pseudocode
parser, translators). Error messages are in Russian because they are shown to students.

Grammar (informal):
    stmt      := lvalue (':=' | '=' | '←' | '+=' | '-=' | '*=' | '/=') expr
    lvalue    := IDENT | IDENT '[' expr ']'
    expr      := Pratt expression with precedence (low → high):
                 или/or/||  <  и/and/&&  <  не/not/!  <  = == <> != < > <= >=
                 <  + -  <  * / div mod // %  <  unary -  <  ** ^ (right assoc)  <  call/index
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, List, Optional, Union


class LabelError(Exception):
    """Syntax/semantic error inside a block label (message is user-facing, Russian)."""

    def __init__(self, message: str, pos: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.pos = pos

    def __str__(self) -> str:  # pragma: no cover - trivial
        if self.pos is None:
            return self.message
        return f"{self.message} (позиция {self.pos + 1})"


# --------------------------------------------------------------------------------------------
# Tokens
# --------------------------------------------------------------------------------------------

_NORMALIZE = {
    "≤": "<=", "≥": ">=", "≠": "<>", "←": ":=", "×": "*", "÷": "/", "−": "-", "–": "-",
    "«": '"', "»": '"', "“": '"', "”": '"', "„": '"', " ": " ", " ": " ",
}

# Words that are always reserved (Russian ones and the classic pseudocode operators).
KEYWORDS = {
    "и": "and", "and": "and",
    "или": "or", "or": "or",
    "не": "not", "not": "not",
    "div": "div", "mod": "mod",
    "истина": "true", "true": "true",
    "ложь": "false", "false": "false",
    "ввод": "input", "ввести": "input", "считать": "input",
    "вывод": "output", "вывести": "output", "печать": "output",
    "для": "for", "от": "from", "до": "to", "шаг": "step",
    "если": "if", "то": "then", "выбор": "switch",
    "начало": "begin", "конец": "end", "стоп": "end",
}
# Latin words that act as keywords only in specific positions (so they stay usable as names).
SOFT_KEYWORDS = {
    "input": "input", "read": "input", "print": "output", "output": "output",
    "for": "for", "from": "from", "to": "to", "step": "step", "if": "if", "then": "then",
}

FUNCTIONS = {
    "abs": 1, "sqrt": 1, "floor": 1, "ceil": 1, "trunc": 1,
    "min": -2, "max": -2,  # negative = at least |n| args
    "pow": 2,
}

_OPS = [
    ":=", "+=", "-=", "*=", "/=", "**", "//", "<=", ">=", "<>", "!=", "==", "&&", "||", "..",
    "+", "-", "*", "/", "%", "^", "=", "<", ">", "!", "(", ")", "[", "]", ",", ";", ":", "?",
]

_NUM_RE = re.compile(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
_LATIN_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё_0-9]*")


@dataclass
class Token:
    kind: str  # NUM STR IDENT CYR KW OP NL EOF
    value: str
    pos: int

    def is_op(self, *values: str) -> bool:
        return self.kind == "OP" and self.value in values

    def is_kw(self, *values: str) -> bool:
        return self.kind == "KW" and self.value in values

    def is_word(self, *values: str) -> bool:
        """Keyword or soft keyword with one of the canonical values."""
        if self.kind == "KW":
            return self.value in values
        if self.kind == "IDENT":
            return SOFT_KEYWORDS.get(self.value.lower()) in values
        return False


def normalize_text(text: str) -> str:
    for src, dst in _NORMALIZE.items():
        text = text.replace(src, dst)
    return text


def tokenize(text: str) -> List[Token]:
    text = normalize_text(text)
    tokens: List[Token] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\n":
            tokens.append(Token("NL", "\n", i))
            i += 1
            continue
        if ch.isspace():
            i += 1
            continue
        if ch in "\"'":
            end = text.find(ch, i + 1)
            if end < 0:
                raise LabelError("Незакрытая строка: нет закрывающей кавычки", i)
            tokens.append(Token("STR", text[i + 1:end], i))
            i = end + 1
            continue
        m = _NUM_RE.match(text, i)
        if m and ch.isdigit():
            # "1..n" must stay NUM(1) OP(..) IDENT(n), not NUM(1.)
            num = m.group(0)
            if "." in num and text.startswith("..", i + num.index(".")):
                num = num[: num.index(".")]
            tokens.append(Token("NUM", num, i))
            i += len(num)
            continue
        m = _WORD_RE.match(text, i)
        if m:
            word = m.group(0)
            low = word.lower()
            if low in KEYWORDS and not _LATIN_IDENT_RE.fullmatch(word) or low in {
                "and", "or", "not", "div", "mod", "true", "false"
            }:
                tokens.append(Token("KW", KEYWORDS[low], i))
            elif _LATIN_IDENT_RE.fullmatch(word):
                tokens.append(Token("IDENT", word, i))
            else:
                tokens.append(Token("CYR", word, i))
            i += len(word)
            continue
        for op in _OPS:
            if text.startswith(op, i):
                tokens.append(Token("OP", op, i))
                i += len(op)
                break
        else:
            raise LabelError(f"Недопустимый символ «{ch}»", i)
    tokens.append(Token("EOF", "", n))
    return tokens


# --------------------------------------------------------------------------------------------
# AST
# --------------------------------------------------------------------------------------------


@dataclass
class Num:
    value: Union[int, float]
    is_real: bool = False


@dataclass
class Str:
    value: str


@dataclass
class Bool:
    value: bool


@dataclass
class Var:
    name: str


@dataclass
class Index:
    name: str
    index: "Expr"


@dataclass
class Unary:
    op: str  # '-', '+', 'not'
    operand: "Expr"


@dataclass
class Binary:
    op: str  # + - * / div mod pow == != < > <= >= and or
    left: "Expr"
    right: "Expr"


@dataclass
class Call:
    func: str
    args: List["Expr"] = field(default_factory=list)


Expr = Union[Num, Str, Bool, Var, Index, Unary, Binary, Call]
LValue = Union[Var, Index]


@dataclass
class Assign:
    target: LValue
    value: Expr


COMPARISONS = {"==", "!=", "<", ">", "<=", ">="}
LOGICAL = {"and", "or"}
ARITH = {"+", "-", "*", "/", "div", "mod", "pow"}

_BINARY_PREC = {
    "or": 1, "and": 2,
    "==": 4, "!=": 4, "<": 4, ">": 4, "<=": 4, ">=": 4,
    "+": 5, "-": 5,
    "*": 6, "/": 6, "div": 6, "mod": 6,
    "pow": 8,
}
_PREFIX_PREC = {"not": 3, "-": 7, "+": 7}

_OP_ALIASES = {
    "=": "==", "==": "==", "<>": "!=", "!=": "!=", "<": "<", ">": ">", "<=": "<=", ">=": ">=",
    "+": "+", "-": "-", "*": "*", "/": "/", "//": "div", "%": "mod", "^": "pow", "**": "pow",
    "&&": "and", "||": "or",
}


# --------------------------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------------------------


class Parser:
    def __init__(self, text: str):
        self.text = normalize_text(text)  # token positions refer to the normalized text
        self.tokens = tokenize(self.text)
        self.i = 0

    # -- cursor helpers --------------------------------------------------------------------
    def peek(self, k: int = 0) -> Token:
        idx = min(self.i + k, len(self.tokens) - 1)
        return self.tokens[idx]

    def next(self) -> Token:
        tok = self.peek()
        self.i = min(self.i + 1, len(self.tokens) - 1)
        return tok

    def skip_newlines(self) -> None:
        while self.peek().kind == "NL":
            self.next()

    def at_end(self) -> bool:
        return self.peek().kind == "EOF"

    def expect_op(self, value: str, message: str) -> Token:
        tok = self.peek()
        if not tok.is_op(value):
            raise LabelError(message, tok.pos)
        return self.next()

    def expect_end(self) -> None:
        self.skip_newlines()
        tok = self.peek()
        if tok.kind != "EOF":
            raise LabelError(f"Лишний текст после выражения: «{self.text[tok.pos:].strip()}»", tok.pos)

    # -- expressions ---------------------------------------------------------------------
    def parse_expr(self, min_prec: int = 0) -> Expr:
        left = self._parse_prefix()
        while True:
            tok = self.peek()
            op = self._binary_op(tok)
            if op is None:
                break
            prec = _BINARY_PREC[op]
            if prec < min_prec:  # associativity is handled by right_min below
                break
            self.next()
            right_min = prec if op == "pow" else prec + 1
            right = self.parse_expr(right_min)
            if op in COMPARISONS and isinstance(left, Binary) and left.op in COMPARISONS:
                raise LabelError(
                    "Цепочки сравнений (a < b < c) не поддерживаются — используйте «a < b и b < c»", tok.pos
                )
            left = Binary(op, left, right)
        return left

    def _binary_op(self, tok: Token) -> Optional[str]:
        if tok.kind == "KW" and tok.value in {"and", "or", "div", "mod"}:
            return tok.value
        if tok.kind == "OP" and tok.value in _OP_ALIASES:
            return _OP_ALIASES[tok.value]
        return None

    def _parse_prefix(self) -> Expr:
        tok = self.next()
        if tok.kind == "NUM":
            if re.fullmatch(r"\d+", tok.value):
                return Num(int(tok.value), False)
            return Num(float(tok.value), True)
        if tok.kind == "STR":
            return Str(tok.value)
        if tok.kind == "KW" and tok.value in {"true", "false"}:
            return Bool(tok.value == "true")
        if tok.kind == "KW" and tok.value == "not" or tok.is_op("!"):
            return Unary("not", self.parse_expr(_PREFIX_PREC["not"]))
        if tok.is_op("-", "+"):
            operand = self.parse_expr(_PREFIX_PREC["-"])
            if tok.value == "-" and isinstance(operand, Num):
                return Num(-operand.value, operand.is_real)
            return Unary(tok.value, operand) if tok.value == "-" else operand
        if tok.is_op("("):
            inner = self.parse_expr()
            self.expect_op(")", "Не хватает закрывающей скобки «)»")
            return inner
        if tok.kind == "IDENT":
            return self._parse_name(tok)
        if tok.kind == "CYR":
            raise LabelError(
                f"«{tok.value}» — имена переменных пишутся латиницей (например, s, sum, i)", tok.pos
            )
        if tok.kind == "EOF":
            raise LabelError("Выражение обрывается — ожидалось значение", tok.pos)
        if tok.kind == "KW":
            raise LabelError(f"Ключевое слово «{self.text[tok.pos:tok.pos + 12].split()[0]}» здесь не ожидается", tok.pos)
        raise LabelError(f"Неожиданный символ «{tok.value}»", tok.pos)

    def _parse_name(self, tok: Token) -> Expr:
        name = tok.value
        if self.peek().is_op("("):
            func = name.lower()
            if func not in FUNCTIONS:
                raise LabelError(
                    f"Неизвестная функция «{name}». Доступны: {', '.join(sorted(FUNCTIONS))}", tok.pos
                )
            self.next()
            args: List[Expr] = []
            if not self.peek().is_op(")"):
                while True:
                    args.append(self.parse_expr())
                    if self.peek().is_op(","):
                        self.next()
                        continue
                    break
            self.expect_op(")", f"Не хватает «)» после аргументов функции {name}")
            arity = FUNCTIONS[func]
            if (arity >= 0 and len(args) != arity) or (arity < 0 and len(args) < -arity):
                need = arity if arity >= 0 else f"не менее {-arity}"
                raise LabelError(f"Функция {func} принимает {need} аргумент(а), передано {len(args)}", tok.pos)
            return Call(func, args)
        if self.peek().is_op("["):
            self.next()
            index = self.parse_expr()
            self.expect_op("]", "Не хватает закрывающей скобки «]»")
            if self.peek().is_op("["):
                raise LabelError("Поддерживаются только одномерные массивы", self.peek().pos)
            return Index(name, index)
        return Var(name)

    # -- statements -------------------------------------------------------------------------
    def try_parse_lvalue(self) -> Optional[LValue]:
        tok = self.peek()
        if tok.kind != "IDENT" or tok.value.lower() in FUNCTIONS and self.peek(1).is_op("("):
            return None
        start = self.i
        self.next()
        if self.peek().is_op("["):
            self.next()
            try:
                index = self.parse_expr()
                self.expect_op("]", "Не хватает закрывающей скобки «]»")
            except LabelError:
                self.i = start
                return None
            return Index(tok.value, index)
        return Var(tok.value)

    def parse_assignment(self, allow_plain_eq: bool = True) -> Assign:
        start = self.i
        first = self.peek()
        target = self.try_parse_lvalue()
        op_tok = self.peek()
        assign_ops = {":=", "+=", "-=", "*=", "/="} | ({"="} if allow_plain_eq else set())
        if target is None or not (op_tok.kind == "OP" and op_tok.value in assign_ops):
            self.i = start
            if first.kind == "CYR":
                raise LabelError(
                    f"«{first.value}» — имена переменных пишутся латиницей", first.pos
                )
            if first.kind == "KW" and first.value in {"input", "output"}:
                raise LabelError(
                    "Ввод/вывод нельзя записывать в блоке действия — используйте блок-параллелограмм", first.pos
                )
            raise LabelError("Ожидалось присваивание вида «x := выражение»", first.pos)
        self.next()
        value = self.parse_expr()
        if op_tok.value in {"+=", "-=", "*=", "/="}:
            value = Binary(op_tok.value[0], _clone_lvalue(target), value)
        return Assign(target, value)


def _clone_lvalue(lv: LValue) -> LValue:
    if isinstance(lv, Var):
        return Var(lv.name)
    return Index(lv.name, lv.index)


# --------------------------------------------------------------------------------------------
# Public helpers
# --------------------------------------------------------------------------------------------


def parse_expression(text: str) -> Expr:
    p = Parser(text)
    p.skip_newlines()
    expr = p.parse_expr()
    p.expect_end()
    return expr


def is_boolean_expr(expr: Expr) -> bool:
    if isinstance(expr, Bool):
        return True
    if isinstance(expr, Binary):
        return expr.op in COMPARISONS or expr.op in LOGICAL
    if isinstance(expr, Unary):
        return expr.op == "not"
    return False


def vars_read(node: Any) -> List[str]:
    """Names read by an expression or statement (order preserved, no duplicates)."""
    out: List[str] = []

    def walk(e: Any) -> None:
        if isinstance(e, Var):
            out.append(e.name)
        elif isinstance(e, Index):
            out.append(e.name)
            walk(e.index)
        elif isinstance(e, Unary):
            walk(e.operand)
        elif isinstance(e, Binary):
            walk(e.left)
            walk(e.right)
        elif isinstance(e, Call):
            for a in e.args:
                walk(a)
        elif isinstance(e, Assign):
            if isinstance(e.target, Index):
                walk(e.target.index)
            walk(e.value)

    walk(node)
    seen = set()
    return [n for n in out if not (n in seen or seen.add(n))]


def lvalue_name(lv: LValue) -> str:
    return lv.name


def contains_literal_zero_division(expr: Any) -> bool:
    if isinstance(expr, Binary):
        if expr.op in {"/", "div", "mod"} and isinstance(expr.right, Num) and expr.right.value == 0:
            return True
        return contains_literal_zero_division(expr.left) or contains_literal_zero_division(expr.right)
    if isinstance(expr, Unary):
        return contains_literal_zero_division(expr.operand)
    if isinstance(expr, Call):
        return any(contains_literal_zero_division(a) for a in expr.args)
    if isinstance(expr, Index):
        return contains_literal_zero_division(expr.index)
    if isinstance(expr, Assign):
        return contains_literal_zero_division(expr.value)
    return False


# --------------------------------------------------------------------------------------------
# Printing (canonical pseudocode form) and simple transformations
# --------------------------------------------------------------------------------------------

_PRINT_OP = {
    "and": "и", "or": "или", "==": "=", "!=": "<>", "div": "div", "mod": "mod", "pow": "**",
    "+": "+", "-": "-", "*": "*", "/": "/", "<": "<", ">": ">", "<=": "<=", ">=": ">=",
}


def _fmt_number(n: Num) -> str:
    if n.is_real:
        text = repr(float(n.value))
        return text
    return str(n.value)


def expr_to_text(expr: Expr, parent_prec: int = 0, right_side: bool = False) -> str:
    if isinstance(expr, Num):
        text = _fmt_number(expr)
        return f"({text})" if expr.value < 0 and parent_prec >= 5 else text
    if isinstance(expr, Str):
        return '"' + expr.value + '"'
    if isinstance(expr, Bool):
        return "истина" if expr.value else "ложь"
    if isinstance(expr, Var):
        return expr.name
    if isinstance(expr, Index):
        return f"{expr.name}[{expr_to_text(expr.index)}]"
    if isinstance(expr, Call):
        return f"{expr.func}({', '.join(expr_to_text(a) for a in expr.args)})"
    if isinstance(expr, Unary):
        if expr.op == "not":
            inner = expr_to_text(expr.operand, _PREFIX_PREC["not"])
            if isinstance(expr.operand, Binary) and not inner.startswith("("):
                inner = f"({inner})"  # «не (a > b)» reads better than «не a > b»
            text = f"не {inner}"
            prec = _PREFIX_PREC["not"]
        else:
            text = f"-{expr_to_text(expr.operand, _PREFIX_PREC['-'])}"
            prec = _PREFIX_PREC["-"]
        return f"({text})" if prec < parent_prec else text
    if isinstance(expr, Binary):
        prec = _BINARY_PREC[expr.op]
        if expr.op == "pow":
            left = expr_to_text(expr.left, prec + 1)
            right = expr_to_text(expr.right, prec)
        else:
            left = expr_to_text(expr.left, prec)
            right = expr_to_text(expr.right, prec + 1)
        text = f"{left} {_PRINT_OP[expr.op]} {right}"
        return f"({text})" if prec < parent_prec else text
    raise TypeError(f"unknown expr {expr!r}")


def lvalue_to_text(lv: LValue) -> str:
    return expr_to_text(lv)


_NEGATED = {"==": "!=", "!=": "==", "<": ">=", ">=": "<", ">": "<=", "<=": ">"}


def negate(expr: Expr) -> Expr:
    """Logical negation with light simplification (used to print nicer pseudocode)."""
    if isinstance(expr, Unary) and expr.op == "not":
        return expr.operand
    if isinstance(expr, Binary) and expr.op in _NEGATED:
        return Binary(_NEGATED[expr.op], expr.left, expr.right)
    if isinstance(expr, Bool):
        return Bool(not expr.value)
    return Unary("not", expr)


def expr_to_dict(expr: Any) -> Any:
    """JSON-friendly representation (used in API responses and AI prompts)."""
    if isinstance(expr, list):
        return [expr_to_dict(e) for e in expr]
    if hasattr(expr, "__dataclass_fields__"):
        d = {"node": type(expr).__name__}
        for name in expr.__dataclass_fields__:
            d[name] = expr_to_dict(getattr(expr, name))
        return d
    return expr
