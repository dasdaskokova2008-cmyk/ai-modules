import pytest

from app.modules.validator.module import ValidatorModule
from helpers import chart, digits_repeat, max_of_two, search_with_halt, sum_for, sum_while, weekday_switch

MODULE = ValidatorModule()
GOOD = [max_of_two, sum_for, sum_while, digits_repeat, weekday_switch, search_with_halt]


def check(doc, engine="algorithm"):
    return MODULE.run({"flowchart": doc.model_dump()}, engine)


def rule_ids(report, severity="error"):
    return {i.rule_id for i in report.issues if i.severity == severity}


@pytest.mark.parametrize("engine", ["algorithm", "networkx"])
@pytest.mark.parametrize("factory", GOOD)
def test_good_charts_pass(engine, factory):
    report = check(factory(), engine)
    assert report.ok, [i.message for i in report.issues]
    assert all(c.elapsed_ms >= 0 for c in report.checks)


def test_every_rule_has_a_timed_check():
    report = check(max_of_two())
    ids = [c.rule_id for c in report.checks]
    assert "S01" in ids and "L04" in ids and "D01" in ids
    assert {c.status for c in report.checks} <= {"passed", "failed", "warning", "skipped"}


@pytest.mark.parametrize("engine", ["algorithm", "networkx"])
def test_unequal_width_is_an_error_and_marks_the_outlier(engine):
    doc = max_of_two()
    doc.nodes[0].w = 140
    issue = next(i for i in check(doc, engine).issues if i.rule_id == "S18")
    assert issue.severity == "error"
    assert issue.node_ids == [doc.nodes[0].id]


def test_equal_custom_width_accepts_different_heights():
    doc = max_of_two()
    for index, node in enumerate(doc.nodes):
        node.w = 240
        node.h = 40 + index * 10
    assert check(doc).ok


def test_atomicity_violation():
    doc = chart(
        [("s", "start", "Начало"), ("in", "input", "ввод n"), ("p", "process", "i := n + 1; s := i * 2"),
         ("o", "output", "вывод s"), ("e", "end", "Конец")],
        [("s", "in"), ("in", "p"), ("p", "o"), ("o", "e")],
    )
    report = check(doc)
    assert "L04" in rule_ids(report)
    issue = next(i for i in report.issues if i.rule_id == "L04")
    assert issue.node_ids == ["p"]


def test_decision_needs_yes_and_no():
    doc = chart(
        [("s", "start", ""), ("in", "input", "ввод a"), ("d", "decision", "a > 0"),
         ("o", "output", "вывод a"), ("e", "end", "")],
        [("s", "in"), ("in", "d"), ("d", "o", "Да"), ("o", "e")],
    )
    report = check(doc)
    assert "S07" in rule_ids(report)
    assert next(c for c in report.checks if c.rule_id == "S15").status == "skipped"


def test_undefined_variable_and_missing_end():
    doc = chart(
        [("s", "start", ""), ("p", "process", "s := s + 1"), ("o", "output", "вывод s")],
        [("s", "p"), ("p", "o")],
    )
    errors = rule_ids(check(doc))
    assert {"S02", "D01", "S05"} <= errors


def test_maybe_undefined_is_warning():
    doc = chart(
        [("s", "start", ""), ("in", "input", "ввод a"), ("d", "decision", "a > 0"),
         ("p", "process", "b := 1"), ("o", "output", "вывод b"), ("e", "end", "")],
        [("s", "in"), ("in", "d"), ("d", "p", "Да"), ("d", "o", "Нет"), ("p", "o"), ("o", "e")],
    )
    report = check(doc)
    assert report.ok
    assert "D01" in rule_ids(report, "warning")


def test_cyrillic_names_and_io_in_rectangle():
    doc = chart(
        [("s", "start", ""), ("p1", "process", "сумма := 0"), ("p2", "process", "вывод x"), ("e", "end", "")],
        [("s", "p1"), ("p1", "p2"), ("p2", "e")],
    )
    errors = rule_ids(check(doc))
    assert {"L07", "L06"} <= errors
    assert "L02" not in errors  # not double-reported


def test_condition_must_be_boolean_and_infinite_loop():
    doc = chart(
        [("s", "start", ""), ("p", "process", "x := 1"), ("d", "decision", "x + 1"), ("e", "end", "")],
        [("s", "p"), ("p", "d"), ("d", "p", "Да"), ("d", "p", "Нет")],
    )
    errors = rule_ids(check(doc))
    assert {"L05", "S12", "S04"} <= errors


def test_top_entry_rule():
    raw = max_of_two().model_dump()
    raw["edges"][0]["targetHandle"] = "left"
    report = MODULE.run({"flowchart": raw}, "algorithm")
    assert "S16" in rule_ids(report)


def test_legacy_format_from_requirements():
    raw = {
        "nodes": [
            {"id": "n1", "type": "start", "label": "Начало", "x": 100, "y": 50},
            {"id": "n2", "type": "io", "label": "Ввод a, b", "x": 100, "y": 150},
            {"id": "n3", "type": "decision", "label": "a > b?", "x": 100, "y": 250},
            {"id": "n4", "type": "io", "label": "Вывод a", "x": 0, "y": 350},
            {"id": "n5", "type": "io", "label": "Вывод b", "x": 200, "y": 350},
            {"id": "n6", "type": "end", "label": "Конец", "x": 100, "y": 450},
        ],
        "edges": [
            {"id": "e1", "source": "n1", "target": "n2"},
            {"id": "e2", "source": "n2", "target": "n3"},
            {"id": "e3", "source": "n3", "target": "n4", "label": "Да"},
            {"id": "e4", "source": "n3", "target": "n5", "label": "Нет"},
            {"id": "e5", "source": "n4", "target": "n6"},
            {"id": "e6", "source": "n5", "target": "n6"},
        ],
    }
    report = MODULE.run({"flowchart": raw}, "algorithm")
    assert report.ok, [i.message for i in report.issues]
    assert report.notes  # inferred types/branches are reported


def test_compare_algorithm_vs_networkx():
    cmp = MODULE.compare({"flowchart": sum_while().model_dump()},
                         [{"engine": "algorithm"}, {"engine": "networkx"}])
    assert all(r.ok for r in cmp.runs)
    assert cmp.summary["verdicts_consistent"] is True
    nx_stats = cmp.runs[1].output["stats"]
    assert nx_stats["simple_cycles"] == 1


def test_string_and_number_mixing_is_rejected():
    doc = chart(
        [("s", "start", "Начало"), ("in", "input", "ввод n"), ("o", "output", 'вывод "n = " + n'), ("e", "end", "Конец")],
        [("s", "in"), ("in", "o"), ("o", "e")],
    )
    report = check(doc)
    assert "L12" in rule_ids(report)
    assert next(i for i in report.issues if i.rule_id == "L12").node_ids == ["o"]


def test_string_concatenation_with_string_input_is_fine():
    doc = chart(
        [("s", "start", "Начало"), ("in", "input", "ввод w"), ("o", "output", 'вывод w + "!"'), ("e", "end", "Конец")],
        [("s", "in"), ("in", "o"), ("o", "e")],
    )
    report = MODULE.run({"flowchart": doc.model_dump(), "input_spec": "w: str [1..10]"}, "algorithm")
    assert report.ok, [i.message for i in report.issues]
