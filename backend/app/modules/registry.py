"""Registry of all intelligent modules (single source for the API, UI and documentation)."""
from __future__ import annotations

from typing import Dict, List

from .base import IntelligentModule
from .pseudocode.module import PseudocodeModule
from .runner.module import RunnerModule
from .specs.module import SpecAnalyzerModule
from .testgen.module import TestGeneratorModule
from .translator.module import TranslatorModule
from .validator.module import ValidatorModule

# Order = order of the practice pipeline (used in docs and the UI)
MODULES: Dict[str, IntelligentModule] = {
    m.id: m
    for m in (
        SpecAnalyzerModule(),
        TestGeneratorModule(),
        ValidatorModule(),
        PseudocodeModule(),
        TranslatorModule(),
        RunnerModule(),
    )
}


def get_module(module_id: str) -> IntelligentModule:
    return MODULES[module_id]


def used_by(module_id: str) -> List[str]:
    return [m.id for m in MODULES.values() if module_id in m.depends_on]


PIPELINES = {
    "task_bank": ["spec_analyzer", "test_generator", "code_runner"],
    "practice": ["schema_validator", "pseudocode_generator", "code_translator", "code_runner"],
}
