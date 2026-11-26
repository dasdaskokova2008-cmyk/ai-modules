"""Input generation from an InputSpec.

Two building blocks used by the engines:
  * `boundary_cases` — classic test design: boundary-value analysis, equivalence classes and special
    patterns for arrays/strings (min/max/zero, one-at-a-time extremes, pairwise extremes, sorted,
    reversed, all-equal, alternating, maximal size, …);
  * `hypothesis_cases` — property-based random generation with the Hypothesis library (it biases
    towards "interesting" values and is reproducible through a seed).
"""
from __future__ import annotations

import itertools
import random
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Set

from app.core.inputspec import InputSpec, VarSpec, render

RANDOM_ARRAY_CAP = 1000  # array length cap for ordinary tests
BIG_ARRAY_CAP = 100_000  # cap for the "maximal size" tests
MAX_INPUT_CHARS = 4_000_000


@dataclass
class Case:
    input: str
    category: str
    description: str
    source: str


class CaseSet:
    """Deduplicating, size-limited collection of generated inputs."""

    def __init__(self, limit: int, seen: Optional[Set[str]] = None):
        self.limit = limit
        self.cases: List[Case] = []
        self.seen: Set[str] = seen if seen is not None else set()
        self.duplicates = 0

    def full(self) -> bool:
        return len(self.cases) >= self.limit

    def add(self, text: str, category: str, description: str, source: str) -> bool:
        if self.full():
            return False
        if text in self.seen:
            self.duplicates += 1
            return False
        if len(text) > MAX_INPUT_CHARS:
            return False
        self.seen.add(text)
        self.cases.append(Case(text, category, description, source))
        return True


def length_vars(spec: InputSpec) -> Set[str]:
    return {v.length for v in spec.all_vars() if isinstance(v.length, str)}


# ------------------------------------------------------------------------------------- values


class ValueMaker:
    def __init__(self, spec: InputSpec, rng: random.Random):
        self.spec = spec
        self.rng = rng
        self.lengths = length_vars(spec)

    def _int(self, lo: int, hi: int, mode: str) -> Optional[int]:
        if mode == "min":
            return lo
        if mode == "max":
            return hi
        if mode == "zero":
            return 0 if lo <= 0 <= hi else None
        if mode == "one":
            return 1 if lo <= 1 <= hi else None
        if mode == "minus_one":
            return -1 if lo <= -1 <= hi else None
        if mode == "near_min":
            return min(hi, lo + 1)
        if mode == "near_max":
            return max(lo, hi - 1)
        if mode == "mid":
            return (lo + hi) // 2
        if mode == "small":
            a, b = max(lo, -10), min(hi, 10)
            return self.rng.randint(a, b) if a <= b else self.rng.randint(lo, min(hi, lo + 10))
        return self.rng.randint(lo, hi)

    def scalar(self, var: VarSpec, mode: str = "random"):
        if var.type == "int":
            return self._int(int(var.lo), int(var.hi), mode)
        if var.type == "float":
            if mode in ("min", "max", "mid", "zero"):
                v = {"min": var.lo, "max": var.hi, "mid": (var.lo + var.hi) / 2, "zero": 0.0}[mode]
                if mode == "zero" and not (var.lo <= 0 <= var.hi):
                    return None
            elif mode == "small":
                v = self.rng.uniform(max(var.lo, -10), min(var.hi, 10)) if var.lo <= 10 and var.hi >= -10 else self.rng.uniform(var.lo, var.hi)
            else:
                v = self.rng.uniform(var.lo, var.hi)
            return min(var.hi, max(var.lo, round(v, var.precision)))
        # strings: lo/hi are length bounds
        lo, hi = int(var.lo), int(var.hi)
        alphabet = var.alphabet or "abc"
        if mode == "min":
            return alphabet[0] * max(lo, 1) if lo > 0 else alphabet[0]
        if mode == "max":
            return "".join(self.rng.choice(alphabet) for _ in range(hi))
        if mode == "same":
            return self.rng.choice(alphabet) * self.rng.randint(max(lo, 1), max(hi, 1))
        n = self.rng.randint(max(lo, 1), max(min(hi, 20), max(lo, 1))) if mode == "small" else self.rng.randint(max(lo, 1), max(hi, 1))
        return "".join(self.rng.choice(alphabet) for _ in range(n))

    def length(self, var: VarSpec, values: Dict, size: str) -> int:
        if isinstance(var.length, int):
            return var.length
        if isinstance(var.length, str):
            return int(values[var.length])
        lo, hi = var.length  # random length range
        if size == "min":
            return lo
        if size == "one":
            return max(lo, min(1, hi))
        if size == "max":
            return min(hi, BIG_ARRAY_CAP)
        return self.rng.randint(lo, max(lo, min(hi, RANDOM_ARRAY_CAP)))

    def length_value(self, var: VarSpec, size: str) -> int:
        lo, hi = max(0, int(var.lo)), int(var.hi)
        if size == "min":
            return lo
        if size == "max":
            return min(hi, BIG_ARRAY_CAP)
        if size == "one":
            return 1 if lo <= 1 <= hi else lo
        return self.rng.randint(lo, max(lo, min(hi, RANDOM_ARRAY_CAP if size != "small" else 10)))

    def array(self, var: VarSpec, n: int, pattern: str) -> list:
        if var.type == "str":
            mode = {"min_all": "min", "max_all": "max", "equal": "same"}.get(pattern, "random")
            items = [self.scalar(var, mode) for _ in range(n)]
            if pattern == "equal" and items:
                items = [items[0]] * n
            if pattern == "sorted":
                items.sort()
            elif pattern == "reversed":
                items.sort(reverse=True)
            return items
        lo, hi = var.lo, var.hi
        if var.distinct and var.type == "int":
            span = int(hi) - int(lo) + 1
            if span < n:
                n = span
            items = self.rng.sample(range(int(lo), int(hi) + 1), n) if span <= 10 ** 7 else self._distinct_big(var, n)
        elif pattern == "zero":
            items = [0 if var.type == "int" else 0.0] * n if var.lo <= 0 <= var.hi else [self.scalar(var, "small") for _ in range(n)]
        elif pattern == "min_all":
            items = [self.scalar(var, "min")] * n
        elif pattern == "max_all":
            items = [self.scalar(var, "max")] * n
        elif pattern == "equal":
            items = [self.scalar(var, "random")] * n
        elif pattern == "alternating":
            a, b = self.scalar(var, "min"), self.scalar(var, "max")
            items = [a if i % 2 == 0 else b for i in range(n)]
        elif pattern == "small":
            items = [self.scalar(var, "small") for _ in range(n)]
        else:
            items = [self.scalar(var, "random") for _ in range(n)]
        if pattern == "sorted":
            items = sorted(items)
        elif pattern == "reversed":
            items = sorted(items, reverse=True)
        return items

    def _distinct_big(self, var: VarSpec, n: int) -> list:
        seen: Set[int] = set()
        while len(seen) < n:
            seen.add(self.rng.randint(int(var.lo), int(var.hi)))
        return list(seen)

    def build(self, modes: Optional[Dict[str, str]] = None, pattern: str = "random", size: str = "random") -> Optional[Dict]:
        """Values for every variable; returns None if a requested mode is impossible (e.g. zero not in range)."""
        modes = modes or {}
        values: Dict = {}
        for var in self.spec.all_vars():
            if var.is_array:
                n = self.length(var, values, size)
                values[var.name] = self.array(var, n, pattern)
            elif var.name in self.lengths:
                values[var.name] = self.length_value(var, modes.get(var.name, size))
            else:
                v = self.scalar(var, modes.get(var.name, "random"))
                if v is None:
                    return None
                values[var.name] = v
        return values


# ------------------------------------------------------------------------------------- boundary analysis


def boundary_cases(spec: InputSpec, rng: random.Random, out: CaseSet, source: str = "boundary") -> None:
    vm = ValueMaker(spec, rng)
    lens = length_vars(spec)
    scalars = [v for v in spec.all_vars() if not v.is_array and v.name not in lens]
    numeric = [v for v in scalars if v.type in ("int", "float")]
    arrays = [v for v in spec.all_vars() if v.is_array]
    strings = [v for v in scalars if v.type == "str"]

    def add(values: Optional[Dict], category: str, description: str) -> None:
        if values is not None:
            out.add(render(spec, values), category, description, source)

    all_modes = lambda m: {v.name: m for v in scalars}  # noqa: E731
    add(vm.build(all_modes("min"), "min_all", "min"), "Минимальные значения", "Все значения и размеры минимальны")
    add(vm.build(all_modes("max"), "max_all", "max"), "Максимальные значения", "Все значения и размеры максимальны")
    add(vm.build(all_modes("zero"), "zero", "small"), "Нули", "Все числа равны нулю")
    add(vm.build(all_modes("near_min"), "random", "min"), "Около минимума", "Значения на единицу больше минимума")
    add(vm.build(all_modes("near_max"), "random", "random"), "Около максимума", "Значения на единицу меньше максимума")

    # one-at-a-time extremes: one variable at a boundary, others typical
    for var in numeric[:6]:
        for mode, title in (("min", "минимум"), ("max", "максимум"), ("zero", "ноль"), ("minus_one", "−1"), ("one", "1")):
            add(vm.build({var.name: mode}, "small", "small"), f"Граница: {var.name}",
                f"{var.name} = {title}, остальные — обычные значения")

    # pairwise extremes for up to 3 numeric variables
    if 2 <= len(numeric) <= 3:
        levels = ["min", "max", "zero", "minus_one"]
        for combo in itertools.product(levels, repeat=len(numeric)):
            modes = {v.name: m for v, m in zip(numeric, combo)}
            add(vm.build(modes, "small", "small"), "Комбинации границ",
                ", ".join(f"{v.name}={m}" for v, m in zip(numeric, combo)))
            if out.full():
                return

    # equal values / ordering of numeric scalars
    if len(numeric) >= 2 and all(v.type == "int" for v in numeric):
        lo = max(int(v.lo) for v in numeric)
        hi = min(int(v.hi) for v in numeric)
        if lo <= hi:
            for _ in range(3):
                x = rng.randint(lo, hi)
                values = vm.build({}, "small", "small")
                if values is not None:
                    for v in numeric:
                        values[v.name] = x
                    add(values, "Равные значения", f"Все числа равны {x}")
            values = vm.build({}, "small", "small")
            if values is not None:
                pool = sorted(rng.randint(lo, hi) for _ in numeric)
                for v, x in zip(numeric, pool):
                    values[v.name] = x
                add(values, "Упорядоченные значения", "Значения по возрастанию")
                for v, x in zip(numeric, reversed(pool)):
                    values[v.name] = x
                add(values, "Упорядоченные значения", "Значения по убыванию")

    if arrays:
        add(vm.build({n: "one" for n in lens}, "random", "one"), "Массив: один элемент", "Массив из одного элемента")
        add(vm.build({n: "min" for n in lens}, "random", "min"), "Массив: минимальный размер", "Наименьший допустимый размер")
        for pattern, title in (("sorted", "отсортирован по возрастанию"), ("reversed", "отсортирован по убыванию"),
                               ("equal", "все элементы равны"), ("alternating", "чередование минимума и максимума"),
                               ("min_all", "все элементы минимальны"), ("max_all", "все элементы максимальны")):
            for size in ("small", "random"):
                add(vm.build({}, pattern, size), f"Массив: {title}", f"Массив, {title} (размер {size})")
        add(vm.build({n: "max" for n in lens}, "random", "max"), "Максимальный размер",
            "Наибольший размер массива — проверка эффективности")
        add(vm.build({n: "max" for n in lens}, "sorted", "max"), "Максимальный размер",
            "Наибольший размер, отсортированный массив")

    for var in strings:
        for mode, title in (("min", "минимальной длины"), ("max", "максимальной длины"), ("same", "из одинаковых символов")):
            values = vm.build({}, "small", "small")
            if values is not None:
                values[var.name] = vm.scalar(var, mode)
                add(values, f"Строка {var.name}", f"Строка {title}")

    for _ in range(6):  # small random values: easy to check by hand
        add(vm.build({v.name: "small" for v in scalars}, "small", "small"), "Малые случайные",
            "Небольшие случайные значения")


# ------------------------------------------------------------------------------------- hypothesis


def hypothesis_strategy(spec: InputSpec, array_cap: int = 100):
    from hypothesis import strategies as st

    lens = length_vars(spec)

    def scalar_strategy(var: VarSpec):
        if var.type == "int":
            return st.integers(int(var.lo), int(var.hi))
        if var.type == "float":
            return st.floats(var.lo, var.hi, allow_nan=False, allow_infinity=False).map(
                lambda x, v=var: min(v.hi, max(v.lo, round(x, v.precision))))
        return st.text(alphabet=var.alphabet or "abc", min_size=max(1, int(var.lo)), max_size=max(1, int(var.hi)))

    @st.composite
    def values(draw):
        out: Dict = {}
        for var in spec.all_vars():
            if var.is_array:
                if isinstance(var.length, tuple):
                    n = draw(st.integers(var.length[0], max(var.length[0], min(var.length[1], array_cap))))
                elif isinstance(var.length, int):
                    n = var.length
                else:
                    n = int(out[var.length])
                elem = scalar_strategy(var)
                out[var.name] = draw(st.lists(elem, min_size=n, max_size=n, unique=var.distinct))
            elif var.name in lens:
                lo = max(0, int(var.lo))
                out[var.name] = draw(st.integers(lo, max(lo, min(int(var.hi), array_cap))))
            else:
                out[var.name] = draw(scalar_strategy(var))
        return out

    return values()


def hypothesis_cases(spec: InputSpec, count: int, seed: int, out: CaseSet, source: str = "hypothesis",
                     on_progress: Optional[Callable[[int], None]] = None) -> None:
    from hypothesis import HealthCheck, Phase, given, settings
    from hypothesis import seed as hseed

    if out.full():
        return
    target = out.limit - len(out.cases)
    strategy = hypothesis_strategy(spec)
    collected: List[Dict] = []

    @hseed(seed)
    @settings(max_examples=max(target * 3, 30), database=None, deadline=None, phases=[Phase.generate],
              suppress_health_check=list(HealthCheck), derandomize=False)
    @given(strategy)
    def collect(values):
        collected.append(values)

    collect()
    for values in collected:
        text = render(spec, values)
        if out.add(text, "Случайные (Hypothesis)", "Случайные данные, сгенерированные Hypothesis", source):
            if on_progress:
                on_progress(len(out.cases))
        if out.full():
            break


def random_cases(spec: InputSpec, rng: random.Random, out: CaseSet, attempts: int, source: str = "random") -> None:
    """Plain random fallback (used when Hypothesis cannot produce enough unique inputs)."""
    vm = ValueMaker(spec, rng)
    for _ in range(attempts):
        if out.full():
            return
        values = vm.build({}, "random", "random")
        if values is not None:
            out.add(render(spec, values), "Случайные", "Случайные данные во всём диапазоне", source)


def iter_categories(cases: Iterable[Case]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for c in cases:
        counts[c.category] = counts.get(c.category, 0) + 1
    return counts
