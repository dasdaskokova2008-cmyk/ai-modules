"""FCJ v1 — FlowChart JSON, the storage/exchange format of algorithm schemas.

A strict superset of the simple `{nodes, edges}` format from the requirements:
    * top-level `format`/`version`/`meta` for evolution and provenance;
    * node size (`w`, `h`) because blocks are resizable in the editor;
    * edge `branch` = machine-readable semantics of an outgoing edge (true/false/case/default/body/exit),
      `label` = what the user sees (for switch cases the label holds the case values);
    * `sourceHandle` = which side of the shape the edge leaves from (purely visual).
Edges always enter a block from the top, so there is no target handle.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

NodeType = Literal["start", "end", "process", "input", "output", "decision", "switch", "loop", "loop_start", "loop_end"]
Branch = Literal["true", "false", "case", "default", "body", "exit"]
DEFAULT_BLOCK_WIDTH = 180

NODE_TYPES: Dict[str, str] = {
    "start": "Начало",
    "end": "Конец",
    "process": "Действие (прямоугольник)",
    "input": "Ввод данных (параллелограмм)",
    "output": "Вывод данных (параллелограмм)",
    "decision": "Условие (ромб)",
    "switch": "Множественный выбор (ромб с несколькими выходами)",
    "loop": "Цикл «для» (шестиугольник)",
    "loop_start": "Начало цикла (название, затем условие выхода)",
    "loop_end": "Конец цикла (постусловие, затем название)",
}

BRANCH_LABELS = {"true": "Да", "false": "Нет", "body": "тело", "exit": "выход", "default": "иначе"}

_TRUE_WORDS = {"да", "yes", "true", "истина", "+", "1", "y", "д", "верно"}
_FALSE_WORDS = {"нет", "no", "false", "ложь", "-", "0", "n", "н", "неверно"}
_DEFAULT_WORDS = {"иначе", "default", "else", "другое", "прочее", "по умолчанию"}
_BODY_WORDS = {"тело", "body", "да", "повтор"}
_EXIT_WORDS = {"выход", "exit", "нет", "конец", "end", "после"}

_TYPE_ALIASES = {
    "terminal": "start", "begin": "start", "начало": "start",
    "stop": "end", "finish": "end", "конец": "end",
    "action": "process", "operation": "process", "rect": "process", "rectangle": "process", "command": "process",
    "condition": "decision", "if": "decision", "rhombus": "decision", "diamond": "decision",
    "case": "switch", "select": "switch", "multi": "switch",
    "for": "loop", "cycle": "loop", "hexagon": "loop", "preparation": "loop",
}


class FcjNode(BaseModel):
    id: str = Field(description="Уникальный идентификатор блока")
    type: NodeType = Field(description="Тип блока: " + ", ".join(f"{k} — {v}" for k, v in NODE_TYPES.items()))
    label: str = Field("", description="Текст внутри блока (язык подписей, см. документацию)")
    x: float = Field(0, description="Координата X левого верхнего угла на холсте")
    y: float = Field(0, description="Координата Y левого верхнего угла на холсте")
    w: Optional[float] = Field(None, description=f"Ширина блока (по умолчанию {DEFAULT_BLOCK_WIDTH})")
    h: Optional[float] = Field(None, description="Высота блока (необязательно)")


class FcjEdge(BaseModel):
    id: str = Field(description="Уникальный идентификатор связи")
    source: str = Field(description="id блока, из которого выходит связь")
    target: str = Field(description="id блока, в который входит связь (всегда сверху)")
    sourceHandle: Optional[str] = Field(None, description="Сторона выхода: out|left|right|bottom|body|exit")
    branch: Optional[Branch] = Field(
        None, description="Смысл ветви: true/false (условие), case/default (выбор), body/exit (цикл)"
    )
    label: str = Field("", description="Подпись на связи (для ветви case — значения через запятую)")


class FcjMeta(BaseModel):
    task_id: Optional[int] = None
    title: Optional[str] = None
    updated_at: Optional[str] = None
    editor: str = "ai-modules"


class FcjDocument(BaseModel):
    format: Literal["fcj"] = "fcj"
    version: Literal[1] = 1
    meta: FcjMeta = Field(default_factory=FcjMeta)
    nodes: List[FcjNode] = Field(default_factory=list)
    edges: List[FcjEdge] = Field(default_factory=list)


# --------------------------------------------------------------------------------------------
# Normalization of legacy / loosely written documents
# --------------------------------------------------------------------------------------------


def _norm_word(text: str) -> str:
    return (text or "").strip().strip(".!?:").lower()


def normalize(raw: dict) -> Tuple[FcjDocument, List[str]]:
    """Accept FCJ v1 or the plain `{nodes, edges}` format; infer missing types/branches.

    Returns the document and a list of human readable notes about what was inferred.
    """
    notes: List[str] = []
    raw = dict(raw or {})
    nodes_raw = []
    for n in raw.get("nodes") or []:
        n = dict(n)
        t = str(n.get("type", "process")).lower()
        if t == "io":
            t = "output" if _norm_word(n.get("label", "")).startswith(("вывод", "print", "output")) else "input"
            notes.append(f"Блок {n.get('id')}: тип io уточнён как {t}")
        t = _TYPE_ALIASES.get(t, t)
        n["type"] = t
        n.setdefault("label", "")
        nodes_raw.append(n)
    raw["nodes"] = nodes_raw
    raw.setdefault("format", "fcj")
    raw.setdefault("version", 1)
    doc = FcjDocument.model_validate({**raw, "edges": []})

    types = {n.id: n.type for n in doc.nodes}
    edges: List[FcjEdge] = []
    for i, e in enumerate(raw.get("edges") or []):
        e = dict(e)
        e.setdefault("id", f"e{i + 1}")
        e.setdefault("label", "")
        edge = FcjEdge.model_validate({k: v for k, v in e.items() if k in FcjEdge.model_fields})
        if edge.branch is None:
            edge.branch = _infer_branch(types.get(edge.source), edge)
            if edge.branch is not None:
                notes.append(f"Связь {edge.id}: ветвь «{edge.branch}» определена по подписи/стороне")
        edges.append(edge)
    doc.edges = edges
    return doc, notes


def _infer_branch(src_type: Optional[str], edge: FcjEdge) -> Optional[str]:
    word = _norm_word(edge.label)
    handle = (edge.sourceHandle or "").lower()
    if src_type == "decision":
        if word in _TRUE_WORDS:
            return "true"
        if word in _FALSE_WORDS:
            return "false"
        return None
    if src_type == "switch":
        if word in _DEFAULT_WORDS:
            return "default"
        return "case" if word else None
    if src_type == "loop":
        if handle in {"body", "exit"}:
            return handle
        if word in _BODY_WORDS:
            return "body"
        if word in _EXIT_WORDS:
            return "exit"
        return None
    return None


def branch_display(edge: FcjEdge) -> str:
    if edge.label:
        return edge.label
    return BRANCH_LABELS.get(edge.branch or "", "")


# --------------------------------------------------------------------------------------------
# Graph view
# --------------------------------------------------------------------------------------------


class Flowchart:
    """Read-only adjacency view over an FcjDocument."""

    def __init__(self, doc: FcjDocument):
        self.doc = doc
        self.nodes: Dict[str, FcjNode] = {n.id: n for n in doc.nodes}
        self.out: Dict[str, List[FcjEdge]] = defaultdict(list)
        self.inc: Dict[str, List[FcjEdge]] = defaultdict(list)
        for e in doc.edges:
            self.out[e.source].append(e)
            self.inc[e.target].append(e)

    def of_type(self, *types: str) -> List[FcjNode]:
        return [n for n in self.doc.nodes if n.type in types]

    def successors(self, node_id: str) -> List[str]:
        return [e.target for e in self.out.get(node_id, []) if e.target in self.nodes]

    def edge_by_branch(self, node_id: str, branch: str) -> Optional[FcjEdge]:
        for e in self.out.get(node_id, []):
            if e.branch == branch:
                return e
        return None

    def start_id(self) -> Optional[str]:
        starts = self.of_type("start")
        return starts[0].id if len(starts) == 1 else (starts[0].id if starts else None)


def json_schema() -> dict:
    return FcjDocument.model_json_schema()


def describe_for_prompt(doc: FcjDocument) -> str:
    """Compact, token-cheap textual form of a flowchart for LLM prompts."""
    lines = ["Blocks (id [type] label):"]
    if any(n.type in ("loop_start", "loop_end") for n in doc.nodes):
        lines.insert(0, "Paired loops: loop_start has name then optional pre-exit condition; loop_end has "
                     "optional post-exit condition then the same name. Label newlines are escaped. The end's "
                     "arrow goes after the loop. A true condition exits; otherwise the body repeats.")
    for n in doc.nodes:
        label = n.label if n.type in ("loop_start", "loop_end") else n.label.replace("\n", "; ").strip()
        lines.append(f"- {n.id} [{n.type}] {label!r}")
    lines.append("Edges (source -> target [branch/label]):")
    for e in doc.edges:
        tag = ""
        if e.branch or e.label:
            tag = f" [{e.branch or ''}{'/' if e.branch and e.label else ''}{e.label or ''}]"
        lines.append(f"- {e.id}: {e.source} -> {e.target}{tag}")
    return "\n".join(lines)
