import pytest

from app.core.graph import immediate_dominators, networkx_idom
from app.core.pseudo import parse_program, print_program
from app.core.structurer import StructureError, structure
from helpers import (
    chart, digits_repeat, max_of_two, search_with_halt, sum_for, sum_while, weekday_switch,
)

IDOMS = [immediate_dominators, networkx_idom]


def text_of(doc, idom=immediate_dominators):
    result = structure(doc, idom)
    text, _ = print_program(result.program)
    return text, result


@pytest.mark.parametrize("idom", IDOMS)
def test_if_else(idom):
    text, res = text_of(max_of_two(), idom)
    assert text == (
        "начало\n    ввод a, b\n    если a > b то\n        вывод a\n    иначе\n        вывод b\n"
        "    конец если\nконец"
    )
    assert not res.warnings


@pytest.mark.parametrize("idom", IDOMS)
def test_for_loop(idom):
    text, _ = text_of(sum_for(), idom)
    assert "для i от 1 до n делать\n        s := s + i\n    конец для\n    вывод s" in text


@pytest.mark.parametrize("idom", IDOMS)
def test_while_loop(idom):
    text, _ = text_of(sum_while(), idom)
    assert "пока i <= n делать\n        s := s + i\n        i := i + 1\n    конец пока" in text
    assert "s := 0\n    i := 1" in text


@pytest.mark.parametrize("idom", IDOMS)
def test_repeat_until(idom):
    text, _ = text_of(digits_repeat(), idom)
    assert "повторять\n        n := n div 10\n        k := k + 1\n    до n = 0\n    вывод k" in text


def paired_chart(pre, post, end_name="Цикл i"):
    return chart(
        [("s", "start", ""), ("init", "process", "i := 0"),
         ("head", "loop_start", f"Цикл i\n{pre}"), ("body", "process", "i := i + 1"),
         ("latch", "loop_end", f"{post}\n{end_name}"), ("e", "end", "")],
        [("s", "init"), ("init", "head"), ("head", "body"), ("body", "latch"), ("latch", "e")],
    )


@pytest.mark.parametrize("idom", IDOMS)
@pytest.mark.parametrize("pre,post,fragments", [
    ("i >= 4", "", ["пока i < 4 делать"]),
    ("", "i >= 3", ["повторять", "до i >= 3"]),
    ("i >= 4", "i >= 3", ["если i < 4 то", "до i >= 3 или i >= 4"]),
])
def test_named_loop_exit_conditions(idom, pre, post, fragments):
    text, result = text_of(paired_chart(pre, post), idom)
    assert all(fragment in text for fragment in fragments)
    assert "body" not in result.duplicated
    assert print_program(parse_program(text))[0] == text


@pytest.mark.parametrize("pre,post,end_name,message", [
    ("", "", "Цикл i", "хотя бы одно условие выхода"),
    ("i >= 4", "", "Другой цикл", "одинаковым названием"),
])
def test_named_loop_requires_a_matching_pair_and_exit(pre, post, end_name, message):
    with pytest.raises(StructureError, match=message):
        structure(paired_chart(pre, post, end_name))


@pytest.mark.parametrize("idom", IDOMS)
def test_switch(idom):
    text, _ = text_of(weekday_switch(), idom)
    assert "выбор d\n        при 1, 2, 3, 4, 5:\n            вывод \"будни\"" in text
    assert "        иначе:\n            вывод \"ошибка\"\n    конец выбора" in text


@pytest.mark.parametrize("idom", IDOMS)
def test_halt_inside_loop(idom):
    text, res = text_of(search_with_halt(), idom)
    assert "если a = x то\n            вывод i\n            стоп\n        конец если" in text
    assert text.rstrip().endswith("вывод -1\nконец")


def test_negated_while_condition():
    doc = chart(
        [("s", "start", ""), ("in", "input", "ввод n"), ("d", "decision", "n = 0"),
         ("p", "process", "n := n - 1"), ("o", "output", "вывод n"), ("e", "end", "")],
        [("s", "in"), ("in", "d"), ("d", "p", "Нет"), ("p", "d"), ("d", "o", "Да"), ("o", "e")],
    )
    text, _ = text_of(doc)
    assert "пока n <> 0 делать" in text


def test_jump_into_loop_is_rejected():
    doc = chart(
        [("s", "start", ""), ("in", "input", "ввод n"), ("d0", "decision", "n > 5"),
         ("d", "decision", "n > 0"), ("p", "process", "n := n - 1"), ("o", "output", "вывод n"), ("e", "end", "")],
        [("s", "in"), ("in", "d0"), ("d0", "p", "Да"), ("d0", "d", "Нет"), ("d", "p", "Да"), ("p", "d"),
         ("d", "o", "Нет"), ("o", "e")],
    )
    with pytest.raises(StructureError) as exc:
        structure(doc)
    assert "минуя" in exc.value.message


def test_break_is_rejected():
    doc = chart(
        [("s", "start", ""), ("in", "input", "ввод n"), ("d", "decision", "n > 0"),
         ("d2", "decision", "n = 7"), ("p", "process", "n := n - 1"), ("o", "output", "вывод n"), ("e", "end", "")],
        [("s", "in"), ("in", "d"), ("d", "d2", "Да"), ("d2", "o", "Да"), ("d2", "p", "Нет"), ("p", "d"),
         ("d", "o", "Нет"), ("o", "e")],
    )
    with pytest.raises(StructureError) as exc:
        structure(doc)
    assert "break" in exc.value.message


def test_infinite_loop_is_rejected():
    doc = chart(
        [("s", "start", ""), ("p", "process", "x := 1"), ("q", "process", "x := 2"), ("e", "end", "")],
        [("s", "p"), ("p", "q"), ("q", "p")],
    )
    with pytest.raises(StructureError):
        structure(doc)


@pytest.mark.parametrize("factory", [max_of_two, sum_for, sum_while, digits_repeat, weekday_switch, search_with_halt])
def test_printed_pseudocode_round_trips(factory):
    text, _ = text_of(factory())
    reparsed = parse_program(text)
    assert print_program(reparsed)[0] == text


def test_else_if_chain_round_trip():
    src = (
        "начало\n    ввод x\n    если x > 0 то\n        вывод 1\n    иначе если x < 0 то\n        вывод -1\n"
        "    иначе\n        вывод 0\n    конец если\nконец"
    )
    assert print_program(parse_program(src))[0] == src
