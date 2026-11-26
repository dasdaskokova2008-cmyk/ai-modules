"""Heuristic input-format inference: reference code structure + constraints from the statement."""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

SUPERSCRIPTS = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")


@dataclass
class ReadVar:
    name: str
    type: str = "int"  # int | float | str
    array: bool = False
    length: Optional[str] = None  # variable name / digits, None → random length
    per_line: bool = False


@dataclass
class ReadLine:
    vars: List[ReadVar] = field(default_factory=list)


class HeuristicError(Exception):
    pass


# ============================================================================ code analysis


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Name):
            return f.id
        if isinstance(f, ast.Attribute):
            return f.attr
    return ""


def _contains_input(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            name = _call_name(sub)
            if name == "input" or (name in {"readline"} and "stdin" in ast.dump(sub)):
                return True
    return False


def _reads_whole_stdin(tree: ast.AST) -> bool:
    for sub in ast.walk(tree):
        if isinstance(sub, ast.Call) and _call_name(sub) in {"read", "readlines"} and "stdin" in ast.dump(sub):
            return True
    return False


def _conv_type(node: ast.AST) -> Optional[str]:
    """Type produced by a reading expression: int(input()), map(int, …), [float(x) for …]."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            name = _call_name(sub)
            if name == "map" and sub.args and isinstance(sub.args[0], ast.Name):
                return {"int": "int", "float": "float"}.get(sub.args[0].id, "str")
            if name in {"int", "float"}:
                return name
    return None


def _is_split(node: ast.AST) -> bool:
    return any(isinstance(s, ast.Call) and _call_name(s) == "split" for s in ast.walk(node))


def _range_arg(node: ast.AST) -> Optional[str]:
    if isinstance(node, ast.Call) and _call_name(node) == "range" and node.args:
        arg = node.args[-1] if len(node.args) == 1 else node.args[1]
        if isinstance(arg, ast.Name):
            return arg.id
        if isinstance(arg, ast.Constant) and isinstance(arg.value, int):
            return str(arg.value)
    return None


def analyze_python(code: str) -> List[ReadLine]:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise HeuristicError(f"эталонный код не разбирается: {exc}") from None
    if _reads_whole_stdin(tree):
        raise HeuristicError("код читает весь ввод сразу (sys.stdin.read) — структуру строк определить нельзя")
    lines: List[ReadLine] = []

    def visit(stmts: List[ast.stmt], loop_len: Optional[str] = None) -> None:
        for st in stmts:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                visit(st.body)
                continue
            if isinstance(st, (ast.For,)):
                length = _range_arg(st.iter)
                if length and any(_contains_input(s) for s in st.body):
                    handle_loop(st, length)
                    continue
                visit(st.body, loop_len)
                continue
            if isinstance(st, (ast.If, ast.While, ast.With, ast.Try)):
                for attr in ("body", "orelse", "finalbody"):
                    visit(getattr(st, attr, []) or [], loop_len)
                for h in getattr(st, "handlers", []) or []:
                    visit(h.body, loop_len)
                continue
            if isinstance(st, (ast.Assign, ast.AnnAssign)) and st.value is not None and _contains_input(st.value):
                targets = st.targets[0] if isinstance(st, ast.Assign) else st.target
                handle_assign(targets, st.value)

    def handle_assign(target: ast.AST, value: ast.AST) -> None:
        typ = _conv_type(value) or "str"
        # [int(input()) for _ in range(n)] → one element per line
        if isinstance(value, ast.ListComp) and value.generators:
            length = _range_arg(value.generators[0].iter)
            if length and not _is_split(value):
                name = target.id if isinstance(target, ast.Name) else "arr"
                lines.append(ReadLine([ReadVar(name, typ, True, length, per_line=True)]))
                return
        if isinstance(target, (ast.Tuple, ast.List)):
            names = [e.id for e in target.elts if isinstance(e, ast.Name)]
            lines.append(ReadLine([ReadVar(n, typ) for n in names]))
            return
        if not isinstance(target, ast.Name):
            return
        if _is_split(value):
            lines.append(ReadLine([ReadVar(target.id, typ, array=True)]))
        else:
            lines.append(ReadLine([ReadVar(target.id, typ)]))

    def handle_loop(loop: ast.For, length: str) -> None:
        for st in loop.body:
            # arr.append(int(input())) / arr[i] = int(input())
            call = st.value if isinstance(st, ast.Expr) else None
            if isinstance(call, ast.Call) and _call_name(call) == "append" and isinstance(call.func, ast.Attribute):
                owner = call.func.value
                name = owner.id if isinstance(owner, ast.Name) else "arr"
                typ = _conv_type(call) or "str"
                if _is_split(call):
                    lines.append(ReadLine([ReadVar(name, typ, True)]))  # rows of a matrix: approximate
                else:
                    lines.append(ReadLine([ReadVar(name, typ, True, length, per_line=True)]))
                return
            if isinstance(st, ast.Assign) and _contains_input(st.value):
                tgt = st.targets[0]
                typ = _conv_type(st.value) or "str"
                if isinstance(tgt, ast.Subscript) and isinstance(tgt.value, ast.Name):
                    lines.append(ReadLine([ReadVar(tgt.value.id, typ, True, length, per_line=True)]))
                    return
                if isinstance(tgt, ast.Name):
                    lines.append(ReadLine([ReadVar(tgt.id, typ, True, length, per_line=True)]))
                    return
        raise HeuristicError("ввод внутри цикла сложной структуры — используйте ИИ или задайте формат вручную")

    visit(tree.body)
    return lines


_C_TYPES = {"long long": "int", "long": "int", "int": "int", "short": "int", "unsigned": "int",
            "double": "float", "float": "float", "string": "str", "char": "str", "long double": "float"}


def _declared_types(code: str) -> Dict[str, str]:
    types: Dict[str, str] = {}
    for m in re.finditer(r"\b(long long|long double|long|int|short|unsigned|double|float|string|char|String|boolean)\s+([^;(){}]+);", code):
        t = _C_TYPES.get(m.group(1), "str" if m.group(1) == "String" else "int")
        for part in m.group(2).split(","):
            name = re.match(r"\s*\*?\s*([A-Za-z_]\w*)", part)
            if name:
                types[name.group(1)] = t
    for m in re.finditer(r"vector\s*<\s*(long long|long|int|double|float|string)\s*>\s*([A-Za-z_]\w*)", code):
        types[m.group(2)] = _C_TYPES[m.group(1)]
    for m in re.finditer(r"\b(long|int|double|String)\s*\[\]\s*([A-Za-z_]\w*)", code):
        types[m.group(2)] = {"long": "int", "int": "int", "double": "float", "String": "str"}[m.group(1)]
    return types


def _loop_bound_before(code: str, pos: int) -> Optional[str]:
    window = code[max(0, pos - 200):pos]
    loops = list(re.finditer(r"for\s*\([^;]*;\s*\w+\s*<=?\s*([A-Za-z_]\w*|\d+)\s*;", window))
    return loops[-1].group(1) if loops else None


def analyze_cpp(code: str) -> List[ReadLine]:
    types = _declared_types(code)
    lines: List[ReadLine] = []
    for m in re.finditer(r"\bcin\s*((?:>>\s*[A-Za-z_][\w\[\]\.]*\s*)+);", code):
        items = re.findall(r">>\s*([A-Za-z_][\w\[\]\.]*)", m.group(1))
        line = ReadLine()
        for item in items:
            base = re.match(r"[A-Za-z_]\w*", item).group(0)
            if "[" in item:
                length = _loop_bound_before(code, m.start())
                lines.append(ReadLine([ReadVar(base, types.get(base, "int"), True, length)]))
                line = ReadLine()
                continue
            line.vars.append(ReadVar(base, types.get(base, "int")))
        if line.vars:
            lines.append(line)
    for m in re.finditer(r"scanf\s*\(\s*\"([^\"]*)\"\s*,([^;]*)\);", code):
        fmts = re.findall(r"%(lld|ld|d|lf|f|s|c)", m.group(1))
        names = re.findall(r"&?\s*([A-Za-z_]\w*)", m.group(2))
        conv = {"lld": "int", "ld": "int", "d": "int", "lf": "float", "f": "float", "s": "str", "c": "str"}
        lines.append(ReadLine([ReadVar(n, conv.get(f, "int")) for f, n in zip(fmts, names)]))
    if not lines:
        raise HeuristicError("в коде C++ не найдено чтение через cin/scanf")
    return _merge_scalars(lines)


def analyze_java(code: str) -> List[ReadLine]:
    types = _declared_types(code)
    lines: List[ReadLine] = []
    pattern = re.compile(
        r"([A-Za-z_][\w\[\]]*)\s*=\s*(?:\w+\.next(Int|Long|Double|Line)?\(\)|(Integer|Long|Double)\.parse\w+\([^;]*\))"
    )
    for m in pattern.finditer(code):
        target = m.group(1)
        kind = m.group(2) or m.group(3) or ""
        typ = {"Int": "int", "Long": "int", "Integer": "int", "Double": "float", "Line": "str"}.get(kind, None)
        base = re.match(r"[A-Za-z_]\w*", target).group(0)
        typ = typ or types.get(base, "str")
        if "[" in target:
            lines.append(ReadLine([ReadVar(base, typ, True, _loop_bound_before(code, m.start()))]))
        else:
            lines.append(ReadLine([ReadVar(base, typ)]))
    if not lines:
        raise HeuristicError("в коде Java не найдено чтение через Scanner/parseInt")
    return _merge_scalars(lines)


def _merge_scalars(lines: List[ReadLine]) -> List[ReadLine]:
    """Token-based languages: consecutive scalar reads can share one input line."""
    merged: List[ReadLine] = []
    for line in lines:
        # de-duplicate arrays read in nested constructs
        if merged and line.vars and line.vars[0].array and merged[-1].vars and merged[-1].vars[0].name == line.vars[0].name:
            continue
        merged.append(line)
    return merged


def analyze_code(code: str, language: str) -> List[ReadLine]:
    if language == "python":
        lines = analyze_python(code)
    elif language == "cpp":
        lines = analyze_cpp(code)
    elif language == "java":
        lines = analyze_java(code)
    else:
        raise HeuristicError(f"эвристика не умеет анализировать код на {language}")
    if not lines:
        raise HeuristicError("в эталонном коде не найдено чтение входных данных")
    return lines


# ============================================================================ statement analysis

_NUM = r"-?\s*(?:10\s*\^\s*-?\d+|\d+(?:[.,]\d+)?(?:\s*[*·⋅]\s*10\s*\^\s*-?\d+)?)"
_VAR = r"[A-Za-z]\w*(?:_\{?i\}?|\[i\]|_\{?j\}?)?"
_VARLIST = _VAR + r"(?:\s*,\s*" + _VAR + r")*"


def _normalize_statement(text: str) -> str:
    # 10⁹ → 10^9 (superscript exponent right after a digit), then any leftover superscripts
    text = re.sub(r"(\d)([⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+)", lambda m: m.group(1) + "^" + m.group(2).translate(SUPERSCRIPTS), text)
    text = text.translate(SUPERSCRIPTS)
    for src, dst in (("≤", "<="), ("≥", ">="), ("−", "-"), ("–", "-"), ("⩽", "<="), ("⩾", ">="), ("**", "^"),
                     (" ", " "), ("$", ""), ("\\le", "<="), ("\\ge", ">="), ("\\cdot", "*"), ("\\leq", "<="),
                     ("\\geq", ">=")):
        text = text.replace(src, dst)
    return text


def _parse_num(text: str) -> float:
    t = text.replace(" ", "").replace(",", ".")
    m = re.fullmatch(r"(-?)(\d+(?:\.\d+)?)[*·⋅]10\^(-?\d+)", t)
    if m:
        return (-1 if m.group(1) else 1) * float(m.group(2)) * 10 ** int(m.group(3))
    m = re.fullmatch(r"(-?)10\^(-?\d+)", t)
    if m:
        return (-1 if m.group(1) else 1) * 10.0 ** int(m.group(2))
    return float(t)


def _base_name(v: str) -> str:
    v = re.sub(r"(_\{?[ij]\}?|\[[ij]\])$", "", v.strip())
    return v


@dataclass
class Bounds:
    lo: Optional[float] = None
    hi: Optional[float] = None


def extract_constraints(statement: str) -> Tuple[Dict[str, Bounds], Dict[str, str]]:
    """Returns ({lower-cased var name: bounds}, global hints)."""
    text = _normalize_statement(statement)
    bounds: Dict[str, Bounds] = {}
    hints: Dict[str, str] = {}

    def setb(name: str, lo: Optional[float] = None, hi: Optional[float] = None) -> None:
        b = bounds.setdefault(_base_name(name).lower(), Bounds())
        if lo is not None:
            b.lo = lo
        if hi is not None:
            b.hi = hi

    chain = re.compile(rf"({_NUM})\s*(<=|<)\s*({_VARLIST})\s*(<=|<)\s*({_NUM})")
    for m in chain.finditer(text):
        lo, hi = _parse_num(m.group(1)), _parse_num(m.group(5))
        if m.group(2) == "<":
            lo = lo + 1 if lo == int(lo) else lo
        if m.group(4) == "<":
            hi = hi - 1 if hi == int(hi) else hi
        for name in re.split(r"\s*,\s*", m.group(3)):
            setb(name, lo, hi)
    for m in re.finditer(rf"((?:\|\s*{_VAR}\s*\|\s*,?\s*)+)\s*(<=|<)\s*({_NUM})", text):
        hi = _parse_num(m.group(3))
        for name in re.findall(rf"\|\s*({_VAR})\s*\|", m.group(1)):
            setb(name, -hi, hi)
    low = text.lower()
    m = re.search(r"(?:по модулю|по абсолютной величине)\D{0,40}?(\d+(?:\s*\^\s*\d+)?)", low)
    if m:
        hints["abs_bound"] = m.group(1)
    if "натуральн" in low:
        hints["natural"] = "1"
    if "неотрицательн" in low:
        hints["nonnegative"] = "1"
    if re.search(r"вещественн|действительн|дробн", low):
        hints["real"] = "1"
    m = re.search(r"длин\w*\s+(?:строки|слова)?[^.\d]{0,30}?(\d+)", low)
    if m:
        hints["str_len"] = m.group(1)
    return bounds, hints


# ============================================================================ assembling the spec


def build_spec(lines: List[ReadLine], statement: str) -> Tuple[str, List[str], float]:
    bounds, hints = extract_constraints(statement)
    notes: List[str] = []
    out_lines: List[str] = []
    declared: List[ReadVar] = []
    explicit = 0
    total = 0
    abs_bound = _parse_num(hints["abs_bound"]) if "abs_bound" in hints else None

    # an array read on its own line right after a line with a single int scalar takes it as its length
    prev: Optional[ReadLine] = None
    for line in lines:
        for v in line.vars:
            if v.array and v.length is None and prev is not None and len(prev.vars) == 1:
                cand = prev.vars[0]
                if not cand.array and cand.type == "int":
                    v.length = cand.name
        prev = line
    length_vars = {v.length for line in lines for v in line.vars if v.array and v.length and not v.length.isdigit()}

    for line in lines:
        parts = []
        for v in line.vars:
            total += 1
            b = bounds.get(v.name.lower(), Bounds())
            typ = v.type
            if typ == "int" and hints.get("real") and v.name not in length_vars and not v.array and b.lo is None:
                pass  # statement says "вещественные", but code reads ints — trust the code
            if v.type == "str":
                lo, hi = 1, int(hints.get("str_len", 20))
                rng = f"[{lo}..{hi}]"
                if "str_len" in hints:
                    explicit += 1
            else:
                lo = b.lo
                hi = b.hi
                if lo is not None or hi is not None:
                    explicit += 1
                if v.name in length_vars:
                    lo = 1 if lo is None else max(lo, 0)
                    hi = 100 if hi is None else hi
                if abs_bound is not None:
                    lo = -abs_bound if lo is None else lo
                    hi = abs_bound if hi is None else hi
                if lo is None:
                    lo = 1 if hints.get("natural") else (0 if hints.get("nonnegative") else -1000)
                if hi is None:
                    hi = max(lo, 0) + 1000 if lo >= 0 else 1000
                rng = f"[{_fmt(lo)}..{_fmt(hi)}]"
            length = ""
            if v.array:
                if v.length and (v.length.isdigit() or any(d.name == v.length for d in declared)):
                    length = f"[{v.length}]"
                elif v.length:
                    notes.append(f"Длина массива {v.name} = {v.length}, но {v.length} не читается из ввода — длина взята 1..100")
                    length = "[1..100]"
                else:
                    length = "[1..100]"
                    notes.append(f"Длина массива {v.name} во входных данных не указана — сгенерируется от 1 до 100")
            opts = " lines" if v.per_line else ""
            parts.append(f"{v.name}: {typ}{length} {rng}{opts}")
            declared.append(v)
        if parts:
            out_lines.append("; ".join(parts))
    confidence = round(0.5 + 0.5 * (explicit / total if total else 0), 2)
    if explicit < total:
        notes.append("Для части переменных ограничения в условии не найдены — взяты значения по умолчанию")
    return "\n".join(out_lines), notes, confidence


def _fmt(v: float) -> str:
    if v == int(v):
        iv = int(v)
        for p in range(18, 2, -1):
            if abs(iv) == 10 ** p:
                return ("-" if iv < 0 else "") + f"10^{p}"
        return str(iv)
    return repr(v)
