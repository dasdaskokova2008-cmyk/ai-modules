"""Rule implementations.

Each check receives a RuleContext and returns a list of Findings. Graph-dependent checks go through
`ctx.graph` (a GraphBackend), so the same rule set runs on the hand-written algorithms
(engine "algorithm") or on networkx (engine "networkx").
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple

from app.core.expr import (
    Assign, Index, LabelError, Var, contains_literal_zero_division, is_boolean_expr, tokenize, vars_read,
)
from app.core.fcj import DEFAULT_BLOCK_WIDTH, FcjDocument, Flowchart
from app.core.graph import Adj, IdomFn
from app.core.labels import (
    ConditionBlock, InputBlock, LoopBlock, OutputBlock, ParsedBlock, ProcessBlock, SwitchBlock,
    block_reads, block_writes, constant_value, is_constant, paired_loop_label, parse_block, parse_case_label,
)
from app.core.structurer import StructureError, connect_paired_loops, structure


@dataclass
class Finding:
    message: str
    node_ids: List[str] = field(default_factory=list)
    edge_ids: List[str] = field(default_factory=list)
    severity: Optional[str] = None  # override of the rule's default severity


class GraphBackend:
    name = "base"

    def reachable(self, adj: Adj, start: str) -> Set[str]:  # pragma: no cover - interface
        raise NotImplementedError

    def reaching(self, adj: Adj, targets: List[str]) -> Set[str]:  # pragma: no cover
        raise NotImplementedError

    idom: IdomFn

    def stats(self, adj: Adj, start: Optional[str]) -> dict:
        return {}


@dataclass
class RuleContext:
    raw: dict
    doc: FcjDocument
    fc: Flowchart
    graph: GraphBackend
    blocks: Dict[str, ParsedBlock] = field(default_factory=dict)
    label_errors: Dict[str, LabelError] = field(default_factory=dict)
    flagged_labels: Set[str] = field(default_factory=set)
    structural_errors: int = 0
    program: Optional[object] = None  # structured program (set by the S15 check when it succeeds)
    type_hints: Dict[str, str] = field(default_factory=dict)  # from the task input spec

    @classmethod
    def build(cls, raw: dict, doc: FcjDocument, graph: GraphBackend, input_spec: Optional[str] = None) -> "RuleContext":
        ctx = cls(raw=raw, doc=doc, fc=Flowchart(doc), graph=graph)
        if input_spec:
            from app.core.inputspec import SpecError, parse_spec, type_hints

            try:
                ctx.type_hints = type_hints(parse_spec(input_spec))
            except SpecError:
                pass
        for node in doc.nodes:
            if node.type in ("start", "end"):
                continue
            try:
                ctx.blocks[node.id] = parse_block(node.type, node.label)
            except LabelError as exc:
                ctx.label_errors[node.id] = exc
        return ctx

    @property
    def adj(self) -> Adj:
        adj: Adj = {n.id: [] for n in self.doc.nodes}
        for e in self.doc.edges:
            if e.source in adj and e.target in adj:
                adj[e.source].append(e.target)
        try:
            connect_paired_loops(self.fc, adj)
        except StructureError:
            pass  # The structure rule reports the error with the block IDs.
        return adj

    def start(self) -> Optional[str]:
        starts = self.fc.of_type("start")
        return starts[0].id if len(starts) == 1 else None


CheckFn = Callable[[RuleContext], List[Finding]]
CHECKS: Dict[str, CheckFn] = {}


def check(name: str):
    def deco(fn: CheckFn) -> CheckFn:
        CHECKS[name] = fn
        return fn

    return deco


def _names(ctx: RuleContext, ids) -> str:
    out = []
    for i in ids:
        node = ctx.fc.nodes.get(i)
        label = (node.label or node.type).strip().replace("\n", " ") if node else i
        out.append(f"«{label[:30]}»")
    return ", ".join(out)


# ------------------------------------------------------------------------------- structure


@check("same_width")
def same_width(ctx: RuleContext) -> List[Finding]:
    widths = {n.id: n.w if n.w is not None else DEFAULT_BLOCK_WIDTH for n in ctx.doc.nodes}
    counts = Counter(widths.values()).most_common()
    if len(counts) <= 1:
        return []
    reference, count = counts[0]
    if count == counts[1][1]:
        return [Finding("У блоков разная ширина. Выберите одну ширину и примените её ко всем блокам",
                        list(widths))]
    return [Finding(f"У этих блоков ширина отличается от ширины большинства ({reference:g} пикс.). "
                    "Сделайте все блоки одинаковыми по ширине",
                    [node_id for node_id, width in widths.items() if width != reference])]


@check("edges_valid")
def edges_valid(ctx: RuleContext) -> List[Finding]:
    bad = [e for e in ctx.doc.edges if e.source not in ctx.fc.nodes or e.target not in ctx.fc.nodes]
    return [Finding(f"Связь {e.id} ссылается на несуществующий блок", edge_ids=[e.id]) for e in bad]


@check("single_start")
def single_start(ctx: RuleContext) -> List[Finding]:
    starts = ctx.fc.of_type("start")
    if not starts:
        return [Finding("На схеме нет блока «Начало»")]
    if len(starts) > 1:
        return [Finding(f"Блоков «Начало»: {len(starts)}, должен быть один", [n.id for n in starts])]
    return []


@check("has_end")
def has_end(ctx: RuleContext) -> List[Finding]:
    return [] if ctx.fc.of_type("end") else [Finding("На схеме нет блока «Конец»")]


@check("single_end")
def single_end(ctx: RuleContext) -> List[Finding]:
    ends = ctx.fc.of_type("end")
    if len(ends) > 1:
        return [Finding(f"Блоков «Конец»: {len(ends)}. Можно свести ветви в один «Конец»", [n.id for n in ends])]
    return []


@check("start_edges")
def start_edges(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.fc.of_type("start"):
        inc = ctx.fc.inc.get(n.id, [])
        if inc:
            out.append(Finding("В блок «Начало» не должны входить связи", [n.id], [e.id for e in inc]))
        outs = ctx.fc.out.get(n.id, [])
        if len(outs) != 1:
            out.append(Finding(f"Из «Начала» должна выходить одна связь (сейчас {len(outs)})", [n.id], [e.id for e in outs]))
    return out


@check("end_edges")
def end_edges(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.fc.of_type("end"):
        outs = ctx.fc.out.get(n.id, [])
        if outs:
            out.append(Finding("Из блока «Конец» не должны выходить связи", [n.id], [e.id for e in outs]))
        if not ctx.fc.inc.get(n.id):
            out.append(Finding("В блок «Конец» не входит ни одна связь", [n.id]))
    return out


@check("single_exit")
def single_exit(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.fc.of_type("process", "input", "output"):
        outs = ctx.fc.out.get(n.id, [])
        if not outs:
            out.append(Finding(f"У блока {_names(ctx, [n.id])} нет выхода — соедините его со следующим шагом", [n.id]))
        elif len(outs) > 1:
            out.append(Finding(
                f"У блока {_names(ctx, [n.id])} {len(outs)} выхода — для ветвления нужен ромб «Условие»",
                [n.id], [e.id for e in outs],
            ))
    return out


@check("has_entry")
def has_entry(ctx: RuleContext) -> List[Finding]:
    bad = [n.id for n in ctx.doc.nodes if n.type != "start" and not ctx.fc.inc.get(n.id)]
    return [Finding(f"В блок {_names(ctx, [i])} не входит ни одна связь", [i]) for i in bad]


@check("top_entry")
def top_entry(ctx: RuleContext) -> List[Finding]:
    out = []
    for e in ctx.raw.get("edges") or []:
        handle = (e.get("targetHandle") or "").lower()
        if handle and handle not in {"top", "in", "target", "t"}:
            out.append(Finding("Связь должна входить в блок сверху", [e.get("target", "")], [e.get("id", "")]))
    return out


@check("decision_branches")
def decision_branches(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.fc.of_type("decision"):
        outs = ctx.fc.out.get(n.id, [])
        if len(outs) != 2:
            out.append(Finding(
                f"У условия {_names(ctx, [n.id])} {len(outs)} выход(а), нужно ровно два: «Да» и «Нет»",
                [n.id], [e.id for e in outs],
            ))
            continue
        branches = sorted(e.branch or "?" for e in outs)
        if branches != ["false", "true"]:
            out.append(Finding(
                f"Ветви условия {_names(ctx, [n.id])} должны быть подписаны «Да» и «Нет»",
                [n.id], [e.id for e in outs if e.branch not in ("true", "false")] or [e.id for e in outs],
            ))
    return out


@check("decision_distinct")
def decision_distinct(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.fc.of_type("decision"):
        targets = [e.target for e in ctx.fc.out.get(n.id, [])]
        if len(targets) == 2 and targets[0] == targets[1]:
            out.append(Finding(f"Обе ветви условия {_names(ctx, [n.id])} ведут в один блок", [n.id]))
    return out


@check("switch_branches")
def switch_branches(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.fc.of_type("switch"):
        outs = ctx.fc.out.get(n.id, [])
        if len(outs) < 2:
            out.append(Finding("У блока выбора должно быть не менее двух ветвей", [n.id], [e.id for e in outs]))
            continue
        seen: Counter = Counter()
        defaults = []
        for e in outs:
            if e.branch == "default":
                defaults.append(e.id)
                continue
            try:
                label = parse_case_label(e.label)
            except LabelError as exc:
                out.append(Finding(f"Ветвь выбора: {exc.message}", [n.id], [e.id]))
                continue
            if label.is_default:
                defaults.append(e.id)
            for v in label.values:
                seen[repr(constant_value(v))] += 1
        dup = [k for k, c in seen.items() if c > 1]
        if dup:
            out.append(Finding(f"Значения ветвей выбора повторяются: {', '.join(dup)}", [n.id]))
        if len(defaults) > 1:
            out.append(Finding("Ветвь «иначе» может быть только одна", [n.id], defaults))
    return out


@check("loop_branches")
def loop_branches(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.fc.of_type("loop"):
        outs = ctx.fc.out.get(n.id, [])
        branches = sorted(e.branch or "?" for e in outs)
        if branches != ["body", "exit"]:
            out.append(Finding(
                f"У цикла {_names(ctx, [n.id])} должно быть два выхода: «тело» (снизу) и «выход» (справа)",
                [n.id], [e.id for e in outs],
            ))
    return out


@check("no_self_loop")
def no_self_loop(ctx: RuleContext) -> List[Finding]:
    return [Finding("Блок соединён сам с собой", [e.source], [e.id]) for e in ctx.doc.edges if e.source == e.target]


@check("no_duplicate_edges")
def no_duplicate_edges(ctx: RuleContext) -> List[Finding]:
    seen: Dict[Tuple[str, str, str], str] = {}
    out = []
    for e in ctx.doc.edges:
        key = (e.source, e.target, e.branch or "")
        if key in seen:
            out.append(Finding("Повторяющаяся связь между одними и теми же блоками", [e.source, e.target], [e.id]))
        seen[key] = e.id
    return out


@check("reachable")
def reachable_check(ctx: RuleContext) -> List[Finding]:
    start = ctx.start()
    if start is None:
        return []
    seen = ctx.graph.reachable(ctx.adj, start)
    bad = [n.id for n in ctx.doc.nodes if n.id not in seen]
    if bad:
        return [Finding(f"Недостижимые блоки (до них нельзя дойти от «Начала»): {_names(ctx, bad)}", bad)]
    return []


@check("terminates")
def terminates(ctx: RuleContext) -> List[Finding]:
    start = ctx.start()
    ends = [n.id for n in ctx.fc.of_type("end")]
    if start is None or not ends:
        return []
    live = ctx.graph.reachable(ctx.adj, start)
    ok = ctx.graph.reaching(ctx.adj, ends)
    bad = [n for n in ctx.fc.nodes if n in live and n not in ok]
    if bad:
        return [Finding(
            f"Из блоков {_names(ctx, bad)} нельзя дойти до «Конца» — бесконечный цикл или тупик", bad,
        )]
    return []


@check("structured")
def structured(ctx: RuleContext) -> List[Finding]:
    if ctx.structural_errors or ctx.label_errors:
        raise SkipCheck("пропущено: сначала исправьте ошибки структуры и подписей")
    try:
        result = structure(ctx.doc, ctx.graph.idom)
    except StructureError as exc:
        return [Finding(exc.message, exc.node_ids)]
    ctx.program = result.program
    return [Finding(msg, ids, severity="warning") for msg, ids in result.warnings]


class SkipCheck(Exception):
    pass


# ------------------------------------------------------------------------------- labels


@check("label_present")
def label_present(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.doc.nodes:
        if n.type in ("start", "end"):
            continue
        if not n.label.strip():
            ctx.flagged_labels.add(n.id)
            out.append(Finding("Блок не подписан", [n.id]))
    return out


@check("latin_names")
def latin_names(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.doc.nodes:
        if n.type in ("start", "end") or n.id in ctx.flagged_labels:
            continue
        try:
            label = paired_loop_label(n.type, n.label)[1] if n.type in ("loop_start", "loop_end") else n.label
            tokens = tokenize(label)
        except LabelError:
            continue
        cyr = [t.value for t in tokens if t.kind == "CYR"]
        if cyr:
            ctx.flagged_labels.add(n.id)
            out.append(Finding(
                f"В блоке {_names(ctx, [n.id])} имена не латиницей: {', '.join(dict.fromkeys(cyr))}", [n.id],
            ))
    return out


@check("io_in_process")
def io_in_process(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.fc.of_type("process"):
        if n.id in ctx.flagged_labels:
            continue
        try:
            tokens = [t for t in tokenize(n.label) if t.kind != "NL"]
        except LabelError:
            continue
        if tokens and tokens[0].is_word("input", "output"):
            ctx.flagged_labels.add(n.id)
            out.append(Finding(f"Ввод/вывод {_names(ctx, [n.id])} записан в прямоугольнике — нужен параллелограмм", [n.id]))
    return out


@check("label_syntax")
def label_syntax(ctx: RuleContext) -> List[Finding]:
    out = []
    for node_id, exc in ctx.label_errors.items():
        if node_id in ctx.flagged_labels:
            continue
        out.append(Finding(f"{_names(ctx, [node_id])}: {exc}", [node_id]))
    return out


@check("terminal_labels")
def terminal_labels(ctx: RuleContext) -> List[Finding]:
    out = []
    for n in ctx.fc.of_type("start"):
        if n.label.strip() and n.label.strip().lower() not in {"начало", "start", "старт"}:
            out.append(Finding(f"Блок начала подписан «{n.label}», принято «Начало»", [n.id]))
    for n in ctx.fc.of_type("end"):
        if n.label.strip() and n.label.strip().lower() not in {"конец", "end", "стоп", "финиш"}:
            out.append(Finding(f"Блок конца подписан «{n.label}», принято «Конец»", [n.id]))
    return out


@check("process_atomic")
def process_atomic(ctx: RuleContext) -> List[Finding]:
    out = []
    for node_id, block in ctx.blocks.items():
        if not isinstance(block, ProcessBlock) or len(block.assigns) < 2:
            continue
        written: List[str] = []
        for a in block.assigns:
            used = [v for v in vars_read(a) if v in written]
            if used:
                out.append(Finding(
                    f"В блоке {_names(ctx, [node_id])} переменная {', '.join(used)} изменена и тут же используется — "
                    "вынесите зависимую операцию в отдельный блок",
                    [node_id],
                ))
                break
            if a.target.name in written and isinstance(a.target, Var):
                out.append(Finding(
                    f"В блоке {_names(ctx, [node_id])} переменной {a.target.name} присваивается дважды", [node_id],
                ))
                break
            written.append(a.target.name)
    return out


@check("decision_condition")
def decision_condition(ctx: RuleContext) -> List[Finding]:
    out = []
    for node_id, block in ctx.blocks.items():
        if isinstance(block, ConditionBlock) and not is_boolean_expr(block.expr):
            if ctx.fc.nodes[node_id].type in ("loop_start", "loop_end"):
                out.append(Finding("Условие выхода должно содержать сравнение или логическую операцию", [node_id]))
                continue
            out.append(Finding(
                f"В ромбе {_names(ctx, [node_id])} нет сравнения или логической операции", [node_id],
            ))
    return out


@check("loop_header")
def loop_header(ctx: RuleContext) -> List[Finding]:
    out = []
    for node_id, block in ctx.blocks.items():
        if not isinstance(block, LoopBlock):
            continue
        if is_constant(block.step):
            if constant_value(block.step) == 0:
                out.append(Finding("Шаг цикла равен нулю — цикл не закончится", [node_id]))
        else:
            out.append(Finding("Шаг цикла лучше задавать числом (иначе неизвестно направление)", [node_id],
                               severity="warning"))
    return out


@check("loop_var_unchanged")
def loop_var_unchanged(ctx: RuleContext) -> List[Finding]:
    out = []
    adj = ctx.adj
    for node_id, block in ctx.blocks.items():
        if not isinstance(block, LoopBlock):
            continue
        body_edge = ctx.fc.edge_by_branch(node_id, "body")
        if body_edge is None or body_edge.target not in adj:
            continue
        cut = {u: [v for v in vs if v != node_id] for u, vs in adj.items() if u != node_id}
        body = ctx.graph.reachable(cut, body_edge.target) & ctx.graph.reaching(adj, [node_id])
        offenders = [n for n in body if block.var in _writes(ctx, n)]
        if offenders:
            out.append(Finding(
                f"Переменная цикла {block.var} изменяется в теле цикла: {_names(ctx, offenders)}",
                [node_id] + offenders,
            ))
    return out


@check("zero_division")
def zero_division(ctx: RuleContext) -> List[Finding]:
    out = []
    for node_id, block in ctx.blocks.items():
        exprs = []
        if isinstance(block, ProcessBlock):
            exprs = list(block.assigns)
        elif isinstance(block, OutputBlock):
            exprs = list(block.items)
        elif isinstance(block, (ConditionBlock, SwitchBlock)):
            exprs = [block.expr]
        elif isinstance(block, LoopBlock):
            exprs = [block.start, block.end, block.step]
        if any(contains_literal_zero_division(e) for e in exprs):
            out.append(Finding(f"В блоке {_names(ctx, [node_id])} деление на ноль", [node_id]))
    return out


@check("switch_selector")
def switch_selector(ctx: RuleContext) -> List[Finding]:
    out = []
    for node_id, block in ctx.blocks.items():
        if not isinstance(block, SwitchBlock):
            continue
        if is_boolean_expr(block.expr):
            out.append(Finding("В блоке выбора записано условие — для двух вариантов используйте ромб «Условие»", [node_id]))
        elif is_constant(block.expr):
            out.append(Finding("В блоке выбора записана константа — выбор всегда одинаков", [node_id]))
    return out


def _type_problem(expr, types) -> Optional[str]:
    from app.core.expr import Binary, Call, Unary
    from app.core.typeinfer import STR

    stack = [expr]
    while stack:
        e = stack.pop()
        if isinstance(e, Binary):
            lt, rt = types.expr(e.left), types.expr(e.right)
            if e.op == "+" and (lt == STR) != (rt == STR):
                return "строку нельзя складывать с числом — перечислите значения через запятую: вывод \"Ответ:\", s"
            if e.op in {"-", "*", "/", "div", "mod", "pow"} and STR in (lt, rt):
                return "со строками нельзя выполнять арифметические операции"
            if e.op in {"==", "!=", "<", ">", "<=", ">="} and (lt == STR) != (rt == STR):
                return "нельзя сравнивать строку с числом"
            stack += [e.left, e.right]
        elif isinstance(e, Unary):
            if e.op == "-" and types.expr(e.operand) == STR:
                return "к строке нельзя применить унарный минус"
            stack.append(e.operand)
        elif isinstance(e, Call):
            if any(types.expr(a) == STR for a in e.args):
                return f"функция {e.func} не применяется к строкам"
            stack += list(e.args)
    return None


@check("type_consistency")
def type_consistency(ctx: RuleContext) -> List[Finding]:
    if ctx.program is None:
        raise SkipCheck("пропущено: схема не прошла проверку структурности")
    from app.core.pseudo import PAssign, PFor, PIf, POutput, PRepeat, PSwitch, PWhile, walk
    from app.core.typeinfer import STR, infer

    types = infer(ctx.program, ctx.type_hints)
    out: List[Finding] = []
    seen: Set[Tuple[str, str]] = set()
    for st in walk(ctx.program.body):
        exprs = []
        if isinstance(st, PAssign):
            exprs = [st.value]
        elif isinstance(st, POutput):
            exprs = list(st.items)
        elif isinstance(st, (PIf, PWhile)):
            exprs = [st.cond]
        elif isinstance(st, PRepeat):
            exprs = [st.until]
        elif isinstance(st, PFor):
            exprs = [st.start, st.end, st.step]
        elif isinstance(st, PSwitch):
            exprs = [st.expr]
            sel_str = types.expr(st.expr) == STR
            if any((types.expr(v) == STR) != sel_str for c in st.cases for v in c.values):
                key = (st.node_id or "", "case")
                if key not in seen:
                    seen.add(key)
                    out.append(Finding(f"В блоке {_names(ctx, [st.node_id])} значения ветвей выбора другого типа, "
                                       "чем выражение выбора", [st.node_id] if st.node_id else []))
        for e in exprs:
            problem = _type_problem(e, types)
            if problem and (st.node_id or "", problem) not in seen:
                seen.add((st.node_id or "", problem))
                out.append(Finding(f"В блоке {_names(ctx, [st.node_id])}: {problem}", [st.node_id] if st.node_id else []))
    return out


# ------------------------------------------------------------------------------- data flow


def _writes(ctx: RuleContext, node_id: str) -> Set[str]:
    return block_writes(ctx.blocks.get(node_id))


@check("defined_before_use")
def defined_before_use(ctx: RuleContext) -> List[Finding]:
    start = ctx.start()
    if start is None:
        return []
    adj = ctx.adj
    live = ctx.graph.reachable(adj, start)
    preds: Dict[str, List[str]] = {n: [] for n in live}
    for u in live:
        for v in adj[u]:
            if v in live:
                preds[v].append(u)
    all_vars: Set[str] = set()
    for b in ctx.blocks.values():
        all_vars |= block_writes(b) | block_reads(b)
    must_out: Dict[str, Set[str]] = {n: set(all_vars) for n in live}
    may_out: Dict[str, Set[str]] = {n: set() for n in live}
    must_out[start] = set()
    order_ids = [start] + [n.id for n in ctx.doc.nodes if n.id in live and n.id != start]
    changed = True
    rounds = 0
    while changed and rounds < 100:
        changed = False
        rounds += 1
        for n in order_ids:
            if n == start:
                continue
            ps = preds[n]
            must_in = set.intersection(*(must_out[p] for p in ps)) if ps else set()
            may_in = set().union(*(may_out[p] for p in ps)) if ps else set()
            writes = _writes(ctx, n)
            new_must, new_may = must_in | writes, may_in | writes
            if new_must != must_out[n] or new_may != may_out[n]:
                must_out[n], may_out[n] = new_must, new_may
                changed = True

    out: List[Finding] = []
    for n in order_ids:
        block = ctx.blocks.get(n)
        if block is None or n == start:
            continue
        ps = preds[n]
        must_in = set.intersection(*(must_out[p] for p in ps)) if ps else set()
        may_in = set().union(*(may_out[p] for p in ps)) if ps else set()
        reads_seq: List[Tuple[str, Set[str]]] = []
        if isinstance(block, ProcessBlock):
            acc: Set[str] = set()
            for a in block.assigns:
                reads_seq.append((a.target.name, set(vars_read(a)) - acc))
                acc.add(a.target.name)
            reads = set().union(*(r for _, r in reads_seq)) if reads_seq else set()
        else:
            reads = block_reads(block)
        if isinstance(block, LoopBlock):
            reads.discard(block.var)
        never = sorted(v for v in reads if v not in may_in)
        maybe = sorted(v for v in reads if v in may_in and v not in must_in)
        if never:
            out.append(Finding(
                f"В блоке {_names(ctx, [n])} используется {', '.join(never)} — до этого места значение не вводится и не присваивается",
                [n],
            ))
        if maybe:
            out.append(Finding(
                f"В блоке {_names(ctx, [n])} переменная {', '.join(maybe)} может быть не определена (значение задаётся не на всех путях)",
                [n], severity="warning",
            ))
    return out


@check("has_output")
def has_output(ctx: RuleContext) -> List[Finding]:
    return [] if ctx.fc.of_type("output") else [Finding("В схеме нет блока вывода результата")]


@check("has_input")
def has_input(ctx: RuleContext) -> List[Finding]:
    return [] if ctx.fc.of_type("input") else [Finding("В схеме нет блока ввода исходных данных")]


@check("unused_variable")
def unused_variable(ctx: RuleContext) -> List[Finding]:
    reads: Set[str] = set()
    writers: Dict[str, List[str]] = {}
    for node_id, block in ctx.blocks.items():
        reads |= block_reads(block)
        if isinstance(block, LoopBlock):
            continue  # a counter that only counts iterations is fine
        if isinstance(block, ProcessBlock):
            for a in block.assigns:
                if isinstance(a.target, Index):
                    continue
                writers.setdefault(a.target.name, []).append(node_id)
        elif isinstance(block, InputBlock):
            for t in block.targets:
                if isinstance(t, Var):
                    writers.setdefault(t.name, []).append(node_id)
    out = []
    for var, nodes in sorted(writers.items()):
        if var not in reads:
            out.append(Finding(f"Значение переменной {var} вычисляется, но нигде не используется", nodes))
    return out


@check("ai_semantic")
def ai_semantic(ctx: RuleContext) -> List[Finding]:
    raise SkipCheck("проверяется только ИИ-движком")
