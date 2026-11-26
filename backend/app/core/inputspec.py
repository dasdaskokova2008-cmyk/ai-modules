"""InputSpec DSL — compact description of a task's input format and constraints.

One spec line describes one line of input; several declarations on a line are separated by ';'.

    # комментарий
    n: int [1..100]                     одно целое число от 1 до 100
    a, b: int [-10^9..10^9]             два целых числа в одной строке
    arr: int[n] [-1000..1000]           массив из n чисел (длина — ранее объявленная переменная или число)
    arr: int[1..50] [0..9]              массив случайной длины 1..50 (длина во вводе не указывается)
    arr: int[n] [0..9] lines            элементы массива — каждый на отдельной строке
    x: float [0..1000] precision=2      вещественное число, 2 знака после точки
    s: str [1..20] alphabet=abc         строка длиной 1..20 из букв a, b, c
    m: int [1..5]; k: int [0..9]        два объявления в одной строке ввода
    vals: int[n] [1..100] distinct      массив без повторов

Supported types: int, float, str. Arrays are one-dimensional and printed on one line.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Union


class SpecError(Exception):
    def __init__(self, message: str, line: Optional[int] = None):
        super().__init__(message)
        self.message = message
        self.line = line

    def __str__(self) -> str:
        return f"Строка {self.line}: {self.message}" if self.line else self.message


@dataclass
class VarSpec:
    name: str
    type: str  # int | float | str
    lo: float
    hi: float
    length: Optional[Union[int, str, Tuple[int, int]]] = None  # arrays: fixed, variable name or (lo, hi)
    alphabet: str = "abcdefghijklmnopqrstuvwxyz"
    precision: int = 2
    distinct: bool = False
    per_line: bool = False  # array elements one per line

    @property
    def is_array(self) -> bool:
        return self.length is not None


@dataclass
class LineSpec:
    vars: List[VarSpec] = field(default_factory=list)


@dataclass
class InputSpec:
    lines: List[LineSpec] = field(default_factory=list)

    def all_vars(self) -> List[VarSpec]:
        return [v for line in self.lines for v in line.vars]

    def var(self, name: str) -> Optional[VarSpec]:
        return next((v for v in self.all_vars() if v.name == name), None)


_NUM = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?(?:\s*\^\s*\d+)?"
_DECL_RE = re.compile(
    r"^(?P<names>[A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s*:\s*(?P<type>int|float|real|str|string)"
    # array length is attached to the type without a space: int[n], int[5], int[1..50];
    # a value range is separated by whitespace: int [1..100]
    r"(?:\[\s*(?P<len>[A-Za-z_]\w*|\d+(?:\s*\.\.\s*\d+)?)\s*\])?"
    r"(?:\s*\[\s*(?P<lo>" + _NUM + r")\s*\.\.\s*(?P<hi>" + _NUM + r")\s*\])?"
    r"(?P<opts>(?:\s+[a-z_]+(?:=\S+)?)*)\s*$",
    re.I,
)

DEFAULT_RANGES = {"int": (-1000, 1000), "float": (-1000.0, 1000.0), "str": (1, 10)}


def _num(text: str) -> float:
    text = text.replace(" ", "")
    sign = -1.0 if text.startswith("-") else 1.0
    text = text.lstrip("+-")
    if "^" in text:  # "-10^6" means -(10^6), not (-10)^6
        base, exp = text.split("^", 1)
        return sign * float(base) ** int(exp)
    return sign * float(text)


def parse_spec(text: str) -> InputSpec:
    spec = InputSpec()
    declared: Dict[str, VarSpec] = {}
    for line_no, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        line_spec = LineSpec()
        for part in [p.strip() for p in line.split(";") if p.strip()]:
            m = _DECL_RE.match(part)
            if not m:
                raise SpecError(
                    f"не удалось разобрать «{part}». Формат: «имя: int [мин..макс]», «arr: int[n] [мин..макс]»", line_no
                )
            vtype = m.group("type").lower()
            vtype = {"real": "float", "string": "str"}.get(vtype, vtype)
            lo, hi = DEFAULT_RANGES[vtype]
            if m.group("lo") is not None:
                lo, hi = _num(m.group("lo")), _num(m.group("hi"))
            if lo > hi:
                raise SpecError(f"нижняя граница больше верхней в «{part}»", line_no)
            if vtype == "str" and lo < 0:
                raise SpecError("длина строки не может быть отрицательной", line_no)
            length: Optional[Union[int, str, Tuple[int, int]]] = None
            if m.group("len"):
                raw_len = m.group("len").replace(" ", "")
                if ".." in raw_len:
                    a, b = (int(x) for x in raw_len.split(".."))
                    if a > b:
                        raise SpecError(f"неверный диапазон длины массива «{raw_len}»", line_no)
                    length = (a, b)
                elif raw_len.isdigit():
                    length = int(raw_len)
                else:
                    ref = declared.get(raw_len)
                    if ref is None or ref.type != "int" or ref.is_array:
                        raise SpecError(f"длина массива «{raw_len}» должна быть ранее объявленной целой переменной", line_no)
                    if ref.lo < 0:
                        raise SpecError(f"переменная длины «{raw_len}» должна быть неотрицательной", line_no)
                    length = raw_len
            opts = {}
            for opt in (m.group("opts") or "").split():
                key, _, value = opt.partition("=")
                opts[key.lower()] = value
            names = [n.strip() for n in m.group("names").split(",")]
            for name in names:
                if name in declared:
                    raise SpecError(f"переменная «{name}» объявлена повторно", line_no)
                if vtype == "int":
                    lo_v, hi_v = float(int(lo)), float(int(hi))
                else:
                    lo_v, hi_v = lo, hi
                var = VarSpec(
                    name=name, type=vtype, lo=lo_v, hi=hi_v, length=length,
                    alphabet=opts.get("alphabet") or "abcdefghijklmnopqrstuvwxyz",
                    precision=int(opts.get("precision") or 2), distinct="distinct" in opts,
                    per_line="lines" in opts,
                )
                if var.per_line and not var.is_array:
                    raise SpecError(f"опция lines допустима только для массива («{name}»)", line_no)
                if var.per_line and isinstance(length, tuple):
                    raise SpecError("массив случайной длины нельзя выводить по одному элементу в строке", line_no)
                if var.distinct and var.type == "int" and length is not None and isinstance(length, int):
                    if hi_v - lo_v + 1 < length:
                        raise SpecError(f"в диапазоне нет {length} различных значений для «{name}»", line_no)
                declared[name] = var
                line_spec.vars.append(var)
        for i, v in enumerate(line_spec.vars):
            if v.per_line and len(line_spec.vars) > 1:
                raise SpecError("массив с опцией lines должен занимать строку спецификации один", line_no)
            if isinstance(v.length, tuple) and i != len(line_spec.vars) - 1:
                raise SpecError("массив случайной длины должен быть последним в строке", line_no)
        spec.lines.append(line_spec)
    if not spec.lines:
        raise SpecError("спецификация пуста")
    return spec


def _fmt_bound(v: float, vtype: str) -> str:
    if vtype in ("int", "str"):
        iv = int(v)
        for p in range(18, 2, -1):
            if abs(iv) == 10 ** p:
                return ("-" if iv < 0 else "") + f"10^{p}"
        return str(iv)
    return repr(v) if v != int(v) else str(int(v))


def format_spec(spec: InputSpec) -> str:
    lines = []
    for line in spec.lines:
        parts = []
        for v in line.vars:
            if isinstance(v.length, tuple):
                length = f"[{v.length[0]}..{v.length[1]}]"
            else:
                length = f"[{v.length}]" if v.is_array else ""
            opts = ""
            if v.type == "str" and v.alphabet != "abcdefghijklmnopqrstuvwxyz":
                opts += f" alphabet={v.alphabet}"
            if v.type == "float" and v.precision != 2:
                opts += f" precision={v.precision}"
            if v.distinct:
                opts += " distinct"
            if v.per_line:
                opts += " lines"
            parts.append(f"{v.name}: {v.type}{length} [{_fmt_bound(v.lo, v.type)}..{_fmt_bound(v.hi, v.type)}]{opts}")
        lines.append("; ".join(parts))
    return "\n".join(lines)


def type_hints(spec: InputSpec) -> Dict[str, str]:
    """Variable name → translator type (int | real | str)."""
    return {v.name: {"int": "int", "float": "real", "str": "str"}[v.type] for v in spec.all_vars()}


# --------------------------------------------------------------------------------------------
# Rendering and validation of concrete inputs
# --------------------------------------------------------------------------------------------

Value = Union[int, float, str, List[Union[int, float, str]]]


def format_value(var: VarSpec, value) -> str:
    if var.type == "float":
        return f"{float(value):.{var.precision}f}"
    return str(value)


def render(spec: InputSpec, values: Dict[str, Value]) -> str:
    out_lines = []
    for line in spec.lines:
        if len(line.vars) == 1 and line.vars[0].per_line:
            v = line.vars[0]
            out_lines.extend(format_value(v, x) for x in values[v.name])  # type: ignore[union-attr]
            continue
        tokens: List[str] = []
        for v in line.vars:
            val = values[v.name]
            if v.is_array:
                tokens.extend(format_value(v, x) for x in val)  # type: ignore[union-attr]
            else:
                tokens.append(format_value(v, val))
        out_lines.append(" ".join(tokens))
    return "\n".join(out_lines) + "\n"


def array_length(var: VarSpec, values: Dict[str, Value]) -> Optional[int]:
    """Known length of an array, or None for a random-length array."""
    if isinstance(var.length, tuple):
        return None
    if isinstance(var.length, int):
        return var.length
    return int(values[var.length])  # type: ignore[index]


def _convert(var: VarSpec, tok: str):
    if var.type == "int":
        if not re.fullmatch(r"[-+]?\d+", tok):
            raise ValueError(f"«{var.name}» должно быть целым, получено «{tok}»")
        val = int(tok)
        if not (var.lo <= val <= var.hi):
            raise ValueError(
                f"«{var.name}» = {val} вне диапазона [{_fmt_bound(var.lo, 'int')}..{_fmt_bound(var.hi, 'int')}]"
            )
        return val
    if var.type == "float":
        try:
            val = float(tok)
        except ValueError:
            raise ValueError(f"«{var.name}» должно быть числом, получено «{tok}»") from None
        if not (var.lo - 1e-9 <= val <= var.hi + 1e-9):
            raise ValueError(f"«{var.name}» = {val} вне диапазона")
        return val
    if not (var.lo <= len(tok) <= var.hi):
        raise ValueError(f"длина строки «{var.name}» вне диапазона [{int(var.lo)}..{int(var.hi)}]")
    if var.alphabet and any(ch not in var.alphabet for ch in tok):
        raise ValueError(f"строка «{var.name}» содержит символы вне алфавита")
    return tok


def _check_array(var: VarSpec, arr: list) -> list:
    if isinstance(var.length, tuple) and not (var.length[0] <= len(arr) <= var.length[1]):
        raise ValueError(f"длина массива «{var.name}» = {len(arr)} вне диапазона {var.length[0]}..{var.length[1]}")
    if var.distinct and len(set(arr)) != len(arr):
        raise ValueError(f"в «{var.name}» есть повторы")
    return arr


def parse_input(spec: InputSpec, text: str) -> Dict[str, Value]:
    """Parse a concrete input into variable values (raises ValueError with a Russian message).

    Line structure matters only for random-length arrays (they take the rest of their line);
    everything else is read token by token, so loosely formatted inputs (e.g. from an AI) are accepted
    and can be re-rendered canonically with `render`.
    """
    has_ranged = any(isinstance(v.length, tuple) for v in spec.all_vars())
    values: Dict[str, Value] = {}
    if not has_ranged:
        tokens = text.split()
        pos = 0

        def take(var: VarSpec):
            nonlocal pos
            if pos >= len(tokens):
                raise ValueError(f"не хватает значений для «{var.name}»")
            pos += 1
            return _convert(var, tokens[pos - 1])

        for line in spec.lines:
            for var in line.vars:
                if var.is_array:
                    n = array_length(var, values) or 0
                    values[var.name] = _check_array(var, [take(var) for _ in range(n)])
                else:
                    values[var.name] = take(var)
        if pos != len(tokens):
            raise ValueError(f"лишние значения во входных данных ({len(tokens) - pos})")
        return values

    lines = [l for l in text.splitlines() if l.strip()]
    row = 0
    for line in spec.lines:
        if len(line.vars) == 1 and line.vars[0].per_line:
            var = line.vars[0]
            n = array_length(var, values) or 0
            if row + n > len(lines):
                raise ValueError(f"не хватает строк для «{var.name}»")
            values[var.name] = _check_array(var, [_convert(var, lines[row + i].strip()) for i in range(n)])
            row += n
            continue
        if row >= len(lines):
            raise ValueError(f"не хватает строк: ожидалась строка с {', '.join(v.name for v in line.vars)}")
        tokens = lines[row].split()
        row += 1
        pos = 0
        for var in line.vars:
            if isinstance(var.length, tuple):
                values[var.name] = _check_array(var, [_convert(var, t) for t in tokens[pos:]])
                pos = len(tokens)
            elif var.is_array:
                n = array_length(var, values) or 0
                if pos + n > len(tokens):
                    raise ValueError(f"не хватает значений для «{var.name}»")
                values[var.name] = _check_array(var, [_convert(var, t) for t in tokens[pos:pos + n]])
                pos += n
            else:
                if pos >= len(tokens):
                    raise ValueError(f"не хватает значений для «{var.name}»")
                values[var.name] = _convert(var, tokens[pos])
                pos += 1
        if pos != len(tokens):
            raise ValueError(f"лишние значения в строке {row}")
    if row != len(lines):
        raise ValueError(f"лишние строки во входных данных ({len(lines) - row})")
    return values


def validate_input(spec: InputSpec, text: str) -> Tuple[bool, str]:
    try:
        parse_input(spec, text)
    except ValueError as exc:
        return False, str(exc)
    return True, ""


def canonicalize(spec: InputSpec, text: str) -> str:
    """Re-render an input in the canonical line layout of the spec (raises ValueError)."""
    values = parse_input(spec, text)
    out = render(spec, values)
    # keep the original float formatting precision if it is finer than the spec default
    return out
