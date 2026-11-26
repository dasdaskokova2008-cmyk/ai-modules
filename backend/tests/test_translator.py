import pytest

from app.core.languages import language_status
from app.core.pseudo import print_program
from app.core.structurer import structure
from app.modules.runner.module import RunnerModule
from app.modules.translator.module import TranslatorModule
from helpers import digits_repeat, max_of_two, search_with_halt, sum_for, sum_while, weekday_switch

TRANSLATOR = TranslatorModule()
RUNNER = RunnerModule()
LANGS = [l for l in ("python", "cpp", "java", "javascript") if language_status(l)[0]]

SEMANTICS = """начало
    ввод n, x
    вывод -7 div 2, -7 mod 2, 7 div -2, 7 mod -2, 7 / 2
    вывод 2 ** 10, 3 ** 0, -2 ** 2, (-2) ** 3
    вывод abs(-5), abs(-2.5), min(3, 1, 2), max(1, 4), floor(2.7), ceil(2.1), trunc(-2.7)
    вывод sqrt(16), pow(2, 0.5) > 1.41
    s := 0
    для i от n до 1 шаг -1 делать
        a[i] := i * i
        s := s + a[i]
    конец для
    вывод s, a[2], a[100]
    k := 0
    повторять
        k := k + 1
    до k ** 2 > 50
    вывод k
    flag := n > 3 и не (x < 0)
    вывод flag
    если flag то
        вывод "да"
    иначе если x = 0 то
        вывод "ноль"
    иначе
        вывод "нет"
    конец если
    выбор n mod 3
        при 0:
            вывод "делится на 3"
        при 1, 2:
            вывод "остаток", n mod 3
    конец выбора
    t := "ab" + "c"
    вывод t, t = "abc"
    для j от 1 до 3 делать
        если j = 2 то
            вывод "стоп на", j
            стоп
        конец если
    конец для
    вывод "не должно печататься"
конец"""

SEMANTICS_EXPECTED = {
    "5 7": [
        "-4 1 -4 -1 3.5", "1024 1 -4 -8", "5 2.5 1 4 2 3 -2", "4 true", "55 4 0", "8", "true", "да",
        "остаток 2", "abc true", "стоп на 2",
    ],
    "3 -1": [
        "-4 1 -4 -1 3.5", "1024 1 -4 -8", "5 2.5 1 4 2 3 -2", "4 true", "14 4 0", "8", "false", "нет",
        "делится на 3", "abc true", "стоп на 2",
    ],
}


def normalize(text: str):
    return [" ".join(_norm_tok(t) for t in line.split()) for line in text.strip().splitlines()]


def _norm_tok(tok: str) -> str:
    low = tok.lower()
    if low in ("true", "false"):
        return low
    try:
        value = float(tok)
        return repr(int(value)) if value == int(value) else repr(round(value, 9))
    except ValueError:
        return tok


@pytest.mark.parametrize("lang", LANGS)
def test_semantics_identical_in_every_language(lang):
    res = TRANSLATOR.run({"pseudocode": SEMANTICS, "language": lang})
    assert res.compiled, res.compile_output + "\n" + res.code
    tests = [{"idx": i, "input": inp} for i, inp in enumerate(SEMANTICS_EXPECTED, 1)]
    report = RUNNER.run({"language": lang, "source": res.code, "tests": tests})
    for outcome, (inp, expected) in zip(report.results, SEMANTICS_EXPECTED.items()):
        assert outcome.verdict == "OK", (outcome.message, res.code)
        assert normalize(outcome.actual_preview) == normalize("\n".join(expected)), (lang, inp, res.code)


CASES = [
    (max_of_two, [("3 5", "5"), ("-1 -9", "-1"), ("4 4", "4")]),
    (sum_for, [("5", "15"), ("1", "1"), ("0", "0")]),
    (sum_while, [("10", "55"), ("0", "0")]),
    (digits_repeat, [("12345", "5"), ("0", "1"), ("9", "1")]),
    (weekday_switch, [("3", "будни"), ("7", "выходной"), ("9", "ошибка")]),
    (search_with_halt, [("3 5 1 5 9", "2"), ("2 7 1 2", "-1")]),
]


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("factory,cases", CASES, ids=[c[0].__name__ for c in CASES])
def test_charts_end_to_end(lang, factory, cases):
    text, _ = print_program(structure(factory()).program)
    res = TRANSLATOR.run({"pseudocode": text, "language": lang})
    assert res.compiled, res.compile_output + "\n" + res.code
    tests = [{"idx": i, "input": inp, "expected": out} for i, (inp, out) in enumerate(cases, 1)]
    report = RUNNER.run({"language": lang, "source": res.code, "tests": tests})
    assert report.verdict == "OK", [(r.verdict, r.message, r.actual_preview) for r in report.results]


def test_type_hints_from_spec_make_reals_in_cpp():
    if "cpp" not in LANGS:
        pytest.skip("g++ missing")
    code = TRANSLATOR.run({"pseudocode": "начало\n    ввод x\n    вывод x * 2\nконец", "language": "cpp",
                           "input_spec": "x: float [0..10]"}).code
    assert "double x" in code


def test_reserved_names_are_renamed():
    res = TRANSLATOR.run({"pseudocode": "начало\n    ввод int, new\n    вывод int + new\nконец", "language": "java"})
    assert res.compiled, res.code
    assert any("int_" in n for n in res.notes)


def test_bad_pseudocode_is_reported():
    from app.modules.base import ModuleError

    with pytest.raises(ModuleError) as exc:
        TRANSLATOR.run({"pseudocode": "начало\n    если a > 1 то\n        вывод a\nконец", "language": "python"})
    assert "не закрыта" in exc.value.message


# ---------------------------------------------------------------- regressions found by the code review
REVIEW_CASES = [
    ("precedence", "начало\n    ввод a, b, c\n    вывод a + b * c, (a + b) * c, a - b - c, a < b + 1\nконец",
     None, "2 3 4", "14 20 -5 true"),
    ("counter after loop", "начало\n    ввод n\n    для i от 1 до n делать\n        вывод i\n    конец для\n    вывод i\nконец",
     None, "3", "1\n2\n3\n4"),
    ("empty loop", "начало\n    ввод n\n    для i от 1 до n делать\n        вывод i\n    конец для\n    вывод i\nконец",
     None, "0", "1"),
    ("counter changed in body", "начало\n    для j от 1 до 5 делать\n        вывод j\n        j := j + 1\n    конец для\nконец",
     None, "", "1\n3\n5"),
    ("bound evaluated once", "начало\n    i := 2\n    для i от 1 до i + 3 делать\n        вывод i\n    конец для\nконец",
     None, "", "1\n2\n3\n4\n5"),
    ("string input", "начало\n    ввод s\n    если s = \"007\" то\n        вывод \"yes\"\n    иначе\n        вывод \"no\"\n    конец если\nконец",
     "s: str [1..5]", "007", "yes"),
    ("integer power", "начало\n    ввод n\n    вывод 2 ** n, n ** 2\nконец", None, "3", "8 9"),
]


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("name,src,spec,inp,expected", REVIEW_CASES, ids=[c[0] for c in REVIEW_CASES])
def test_cross_language_regressions(lang, name, src, spec, inp, expected):
    res = TRANSLATOR.run({"pseudocode": src, "language": lang, "input_spec": spec})
    assert res.compiled, res.compile_output + "\n" + res.code
    report = RUNNER.run({"language": lang, "source": res.code, "tests": [{"idx": 1, "input": inp}]})
    outcome = report.results[0]
    assert outcome.verdict == "OK", (outcome.message, res.code)
    assert normalize(outcome.actual_preview) == normalize(expected), (lang, name, res.code)


@pytest.mark.parametrize("lang", LANGS)
def test_negative_integer_exponent_is_a_runtime_error_everywhere(lang):
    res = TRANSLATOR.run({"pseudocode": "начало\n    ввод n\n    вывод 2 ** n\nконец", "language": lang})
    report = RUNNER.run({"language": lang, "source": res.code, "tests": [{"idx": 1, "input": "-1", "expected": "0.5"}]})
    assert report.results[0].verdict == "RE", (lang, report.results[0].actual_preview, res.code)
