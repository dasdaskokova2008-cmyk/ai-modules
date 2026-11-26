import random

import pytest

from app.core.inputspec import SpecError, canonicalize, parse_spec, render, validate_input
from app.modules.base import ModuleError, RunContext
from app.modules.specs.module import SpecAnalyzerModule
from app.modules.testgen.generator import CaseSet, boundary_cases
from app.modules.testgen.module import TestGeneratorModule

SPECS = SpecAnalyzerModule()
TESTGEN = TestGeneratorModule()

MAX_TASK = {
    "statement": "Дано натуральное n (1 ≤ n ≤ 10^5) и n целых чисел a_i (|a_i| ≤ 10^9). Выведите максимум.",
    "reference_code": "n = int(input())\na = list(map(int, input().split()))\nprint(max(a))\n",
}


def test_spec_dsl_roundtrip_and_validation():
    spec = parse_spec("n: int [1..10]\na: int[n] [-5..5]\nx: float [0..1] precision=3; s: str [1..4] alphabet=ab")
    text = render(spec, {"n": 2, "a": [1, -5], "x": 0.5, "s": "ab"})
    assert text == "2\n1 -5\n0.500 ab\n"
    assert validate_input(spec, text) == (True, "")
    ok, msg = validate_input(spec, "2\n1 9\n0.5 ab\n")
    assert not ok and "вне диапазона" in msg
    assert canonicalize(spec, "2 1 -5 0.5 ab") == text  # loose AI layout is normalised


@pytest.mark.parametrize("bad", ["n: integer", "a: int[m] [1..2]", "a: int [5..1]", "a: int[1..3] [0..1]; b: int [0..1]"])
def test_spec_errors(bad):
    with pytest.raises(SpecError):
        parse_spec(bad)


@pytest.mark.parametrize("statement,code,lang,expected", [
    ("Даны a и b (−10⁹ ≤ a, b ≤ 10⁹).", "a, b = map(int, input().split())", "python",
     "a: int [-10^9..10^9]; b: int [-10^9..10^9]"),
    (MAX_TASK["statement"], MAX_TASK["reference_code"], "python", "n: int [1..10^5]\na: int[n] [-10^9..10^9]"),
    ("Дано N (1 ≤ N ≤ 1000) и N чисел (0 ≤ x_i ≤ 2·10^6).",
     "int main(){int n; long long x[1000]; std::cin >> n; for (int i = 0; i < n; i++) std::cin >> x[i];}", "cpp",
     "n: int [1..10^3]\nx: int[n] [0..2000000]"),
    ("Дано n, затем n чисел по одному в строке.", "n = int(input())\nxs = [int(input()) for _ in range(n)]", "python",
     "n: int [1..100]\nxs: int[n] [-10^3..10^3] lines"),
])
def test_heuristic_spec(statement, code, lang, expected):
    res = SPECS.run({"statement": statement, "reference_code": code, "reference_language": lang}, "heuristic")
    assert res.spec == expected


def test_heuristic_rejects_whole_stdin_reading():
    with pytest.raises(ModuleError):
        SPECS.run({"statement": "", "reference_code": "import sys\nd = sys.stdin.read().split()"}, "heuristic")


def test_boundary_cases_cover_extremes():
    spec = parse_spec("a, b: int [-100..100]")
    cases = CaseSet(200)
    boundary_cases(spec, random.Random(1), cases)
    inputs = {c.input for c in cases.cases}
    assert {"-100 -100\n", "100 100\n", "0 0\n", "-100 100\n"} <= inputs
    assert len(inputs) == len(cases.cases)


def test_generate_100_tests_with_stages():
    stages = []
    ctx = RunContext(on_stage=lambda s, st, d: stages.append((s, st)))
    suite = TESTGEN.run({**MAX_TASK, "count": 100}, "hypothesis", ctx)
    assert len(suite.tests) == 100
    assert suite.spec_source == "heuristic"
    assert {"Минимальные значения", "Максимальный размер", "Случайные (Hypothesis)"} <= set(suite.stats["by_category"])
    assert [s for s, st in stages if st == "done"] == ["spec", "generate", "compile", "expected"]
    first = suite.tests[0]
    assert first.input == "1\n-1000000000\n" and first.expected == "-1000000000\n"


def test_reference_failures_are_dropped():
    suite = TESTGEN.run({"statement": "", "reference_code": "n = int(input())\nprint(10 // (n - 3))",
                         "input_spec": "n: int [1..5]", "count": 10}, "hypothesis")
    assert len(suite.tests) == 4  # n = 3 crashes the reference
    assert any("исключён" in w for w in suite.warnings)


def test_broken_reference_is_reported():
    with pytest.raises(ModuleError) as exc:
        TESTGEN.run({"statement": "", "reference_code": "print(", "input_spec": "n: int [1..5]", "count": 5})
    assert "не компилируется" in exc.value.message


def test_mutation_analysis_metric():
    _, run = TESTGEN.run_timed({**MAX_TASK, "count": 30, "mutation_analysis": True,
                                "reference_code": "n = int(input())\na = list(map(int, input().split()))\n"
                                                  "best = a[0]\nfor x in a:\n    if x > best:\n        best = x\nprint(best)\n"},
                               __import__("app.modules.base", fromlist=["Variant"]).Variant(engine="hypothesis"))
    assert run.ok
    assert run.metrics["mutation_score"] >= 0.5


def test_negative_power_bounds():
    spec = parse_spec("a: int [-10^6..10^6]\nb: int [-10^5..-10]")
    a, b = spec.all_vars()
    assert (a.lo, a.hi) == (-10 ** 6, 10 ** 6)
    assert (b.lo, b.hi) == (-10 ** 5, -10)
