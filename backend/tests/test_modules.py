import pytest

from app.modules.base import ModuleError
from app.modules.registry import MODULES, used_by
from helpers import chart, sum_for


def test_every_module_has_two_or_more_engines_and_descriptions():
    for module in MODULES.values():
        info = module.describe()
        assert info["title"] and info["description"]
        assert len(info["engines"]) >= 2, module.id
        kinds = {e["kind"] for e in info["engines"]}
        assert "ai" in kinds or module.id == "code_runner", module.id
        for dep in module.depends_on:
            assert dep in MODULES
        assert info["input_schema"]["properties"]


def test_algorithm_engine_exists_for_validator():
    kinds = {e["kind"] for e in MODULES["schema_validator"].describe()["engines"]}
    assert {"algorithm", "library", "ai"} <= kinds


def test_dependencies_are_consistent():
    assert "code_translator" in used_by("code_runner")
    assert "pseudocode_generator" in used_by("schema_validator")


def test_pseudocode_module_lines_link_to_blocks():
    res = MODULES["pseudocode_generator"].run({"flowchart": sum_for().model_dump()})
    assert res.text.startswith("начало")
    linked = {n for line in res.lines for n in line.node_ids}
    assert {"in", "p0", "L", "p1", "o"} <= linked


def test_pseudocode_module_reports_structure_error_with_blocks():
    doc = chart(
        [("s", "start", ""), ("in", "input", "ввод n"), ("d", "decision", "n > 0"),
         ("d2", "decision", "n = 7"), ("p", "process", "n := n - 1"), ("o", "output", "вывод n"), ("e", "end", "")],
        [("s", "in"), ("in", "d"), ("d", "d2", "Да"), ("d2", "o", "Да"), ("d2", "p", "Нет"), ("p", "d"),
         ("d", "o", "Нет"), ("o", "e")],
    )
    with pytest.raises(ModuleError) as exc:
        MODULES["pseudocode_generator"].run({"flowchart": doc.model_dump()})
    assert exc.value.details["node_ids"]


def test_ai_engine_without_provider_is_reported_not_crashing():
    cmp = MODULES["schema_validator"].compare({"flowchart": sum_for().model_dump()},
                                               [{"engine": "algorithm"}, {"engine": "llm", "provider_id": 999}])
    assert cmp.runs[0].ok
    assert not cmp.runs[1].ok and cmp.runs[1].error
