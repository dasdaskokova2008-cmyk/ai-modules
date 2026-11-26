"""Flowchart → structured program (sequence / if / switch / while / repeat / for).

Algorithm (classic control-flow structuring, see docs/internal/structurer.md):
  1. CFG over blocks; every `end` block gets an edge to a virtual EXIT.
  2. Dominators from `start` → back edges (u→h where h dominates u) → loop headers.
     A retreating DFS edge that is not a back edge means the graph is irreducible → error.
  3. Post-dominators (dominators of the reversed graph from EXIT) → merge points of if/switch.
  4. Recursive walk `seq(node, stops)` emitting statements until a stop node is reached.
     Loops are classified as `for` (loop block), `while` (decision header with one exit) or
     `repeat … until` (decision latch with one exit).
  Jumps out of the middle of a loop (break) and jumps into a loop are rejected; jumps that can be
  expressed by duplicating blocks are accepted with a warning.

The dominator algorithm is injected (`idom_fn`) so the same structurer runs on top of either the
hand-written Cooper–Harvey–Kennedy implementation or networkx.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from .expr import Assign, Binary, LabelError, negate
from .fcj import FcjDocument, Flowchart
from .graph import IdomFn, dominates, immediate_dominators, natural_loop, reaching, reachable, retreating_edges
from .labels import (
    ConditionBlock, InputBlock, LoopBlock, OutputBlock, ProcessBlock, SwitchBlock, paired_loop_label,
    parse_block, parse_case_label,
)
from .pseudo import (
    PAssign, PCase, PFor, PHalt, PIf, PInput, POutput, Program, PRepeat, PStmt, PSwitch, PWhile,
)

EXIT = "__exit__"
MAX_STATEMENTS = 5000


class StructureError(Exception):
    def __init__(self, message: str, node_ids: Optional[List[str]] = None):
        super().__init__(message)
        self.message = message
        self.node_ids = node_ids or []


def connect_paired_loops(fc: Flowchart, adj: Dict[str, List[str]]) -> Dict[str, Tuple[str, str]]:
    groups: Dict[str, Dict[str, List[str]]] = {}
    has_condition = set()
    for node in fc.of_type("loop_start", "loop_end"):
        try:
            name, condition = paired_loop_label(node.type, node.label)
        except LabelError as exc:
            raise StructureError(str(exc), [node.id]) from None
        groups.setdefault(name, {"loop_start": [], "loop_end": []})[node.type].append(node.id)
        if condition:
            has_condition.add(node.id)

    pairs = {}
    for name, group in groups.items():
        starts, ends = group["loop_start"], group["loop_end"]
        if len(starts) != 1 or len(ends) != 1:
            raise StructureError(f"Для цикла «{name}» нужны ровно одно начало и один конец с одинаковым названием",
                                 starts + ends)
        start, end = starts[0], ends[0]
        if start not in has_condition and end not in has_condition:
            raise StructureError(f"У цикла «{name}» должно быть хотя бы одно условие выхода", [start, end])
        if len(fc.out[start]) != 1 or len(adj[start]) != 1 or len(fc.out[end]) != 1 or len(adj[end]) != 1:
            raise StructureError("Соедините начало цикла с его телом, а конец — со следующим блоком после цикла",
                                 [start, end])
        after = adj[end][0]
        if after in (start, end):
            raise StructureError("Стрелка от конца цикла должна вести к следующему блоку после цикла", [start, end])
        pairs[start] = (end, after)

    for start, (end, after) in pairs.items():
        adj[end] = [start, after] if end in has_condition else [start]
        if start in has_condition:
            adj[start].append(after)
    return pairs


@dataclass
class StructureResult:
    program: Program
    warnings: List[Tuple[str, List[str]]] = field(default_factory=list)  # (message, node_ids)
    duplicated: List[str] = field(default_factory=list)


class Structurer:
    def __init__(self, doc: FcjDocument, idom_fn: IdomFn = immediate_dominators):
        self.fc = Flowchart(doc)
        self.idom_fn = idom_fn
        self.blocks: Dict[str, object] = {}
        self.emitted: Dict[str, int] = {}
        self.statements = 0

    # ------------------------------------------------------------------------------------
    def run(self) -> StructureResult:
        fc = self.fc
        starts = fc.of_type("start")
        if len(starts) != 1:
            raise StructureError("Для построения псевдокода нужен ровно один блок «Начало»", [n.id for n in starts])
        start = starts[0].id
        if not fc.of_type("end"):
            raise StructureError("В схеме нет блока «Конец»")

        for node in fc.doc.nodes:
            try:
                self.blocks[node.id] = parse_block(node.type, node.label)
            except LabelError as exc:
                raise StructureError(f"Ошибка в подписи блока «{node.label}»: {exc}", [node.id]) from None

        adj: Dict[str, List[str]] = {n.id: [] for n in fc.doc.nodes}
        adj[EXIT] = []
        for node in fc.doc.nodes:
            adj[node.id] = list(dict.fromkeys(fc.successors(node.id)))
            if node.type == "end":
                adj[node.id] = [EXIT]
        self.paired_loops = connect_paired_loops(fc, adj)
        self.adj = adj

        live = reachable(adj, start)
        if EXIT not in live:
            raise StructureError("Из блока «Начало» нельзя дойти до блока «Конец»", [start])
        stuck = sorted(n for n in live - reaching(adj, [EXIT]) if n != EXIT)
        if stuck:
            raise StructureError("Из этих блоков нельзя дойти до «Конца» (бесконечный цикл или тупик)", stuck)
        self.live = live
        live_adj = {u: [v for v in vs if v in live] for u, vs in adj.items() if u in live}

        self.idom = self.idom_fn(live_adj, start)
        rev: Dict[str, List[str]] = {u: [] for u in live_adj}
        for u, vs in live_adj.items():
            for v in vs:
                rev[v].append(u)
        self.ipdom = self.idom_fn(rev, EXIT)

        # loops
        self.back_edges: Dict[str, List[str]] = {}
        for u, h in retreating_edges(live_adj, start):
            if not dominates(self.idom, h, u):
                raise StructureError(
                    "В цикл можно попасть, минуя его начало (переход внутрь цикла). "
                    "Вход в цикл должен быть только через его заголовок",
                    [u, h],
                )
            self.back_edges.setdefault(h, []).append(u)
        self.loops = {h: natural_loop(live_adj, h, latches) for h, latches in self.back_edges.items()}
        for header, (latch, _) in self.paired_loops.items():
            if header in live and self.back_edges.get(header) != [latch]:
                raise StructureError("Тело цикла должно вести к парному блоку «Конец цикла»", [header, latch])
        for node in fc.of_type("loop"):
            if node.id in live and node.id not in self.loops:
                raise StructureError(
                    "У блока цикла «для» нет возврата: последний блок тела должен вести обратно в заголовок цикла",
                    [node.id],
                )

        first = fc.successors(start)
        if len(first) != 1:
            raise StructureError("Из блока «Начало» должна выходить ровно одна связь", [start])
        body, reached = self.seq(first[0], frozenset())
        if reached != EXIT:  # pragma: no cover - every path ends in EXIT after checks above
            raise StructureError("Не удалось дойти до конца схемы")
        body = _strip_tail_halts(body)
        result = StructureResult(Program(body))
        dup = sorted(n for n, c in self.emitted.items() if c > 1)
        if dup:
            result.duplicated = dup
            result.warnings.append(
                (
                    "Схема не полностью структурная: чтобы записать её псевдокодом, некоторые блоки "
                    "пришлось повторить. Лучше свести ветви в одну точку",
                    dup,
                )
            )
        return result

    # ------------------------------------------------------------------------------------
    def _branch_target(self, node_id: str, branch: str) -> str:
        edge = self.fc.edge_by_branch(node_id, branch)
        if edge is None or edge.target not in self.fc.nodes:
            names = {"true": "«Да»", "false": "«Нет»", "body": "«тело»", "exit": "«выход»"}
            raise StructureError(f"У блока нет ветви {names.get(branch, branch)}", [node_id])
        return edge.target

    def _single_successor(self, node_id: str) -> str:
        succ = self.fc.successors(node_id)
        if len(succ) != 1:
            raise StructureError("У блока должен быть ровно один выход", [node_id])
        return succ[0]

    def _mark(self, node_id: str) -> None:
        self.emitted[node_id] = self.emitted.get(node_id, 0) + 1
        self.statements += 1
        if self.statements > MAX_STATEMENTS:
            raise StructureError("Схема слишком запутанная для построения псевдокода (слишком много повторов)")

    def seq(self, node: str, stops: frozenset, skip_loop: Optional[str] = None) -> Tuple[List[PStmt], str]:
        """Emit statements from `node` until a node from `stops` (returned) or EXIT.

        `skip_loop` — loop header whose body we are emitting right now (repeat…until bodies start at
        the header itself, so it must not be treated as a new loop entry).
        """
        out: List[PStmt] = []
        while True:
            if node == EXIT or node in stops:
                return out, node
            if node in self.loops and node != skip_loop:
                stmt, node = self.make_loop(node, stops)
                out.append(stmt)
                continue
            skip_loop = None
            n = self.fc.nodes[node]
            block = self.blocks[node]
            if n.type == "start":
                raise StructureError("В блок «Начало» не должны входить связи", [node])
            if n.type == "end":
                self._mark(node)
                out.append(PHalt(node))
                return out, EXIT
            if n.type in ("process", "input", "output"):
                self._mark(node)
                if isinstance(block, ProcessBlock):
                    for a in block.assigns:
                        out.append(PAssign(a.target, a.value, node))
                elif isinstance(block, InputBlock):
                    out.append(PInput(block.targets, node))
                elif isinstance(block, OutputBlock):
                    out.append(POutput(block.items, node))
                node = self._single_successor(node)
                continue
            if n.type == "decision":
                assert isinstance(block, ConditionBlock)
                self._mark(node)
                t = self._branch_target(node, "true")
                f = self._branch_target(node, "false")
                (then, else_), cont = self._branches(node, [t, f], stops)
                if not then and else_:
                    out.append(PIf(negate(block.expr), else_, [], node))
                elif then or else_:
                    out.append(PIf(block.expr, then, else_, node))
                if cont is None:
                    return out, EXIT
                node = cont
                continue
            if n.type == "switch":
                assert isinstance(block, SwitchBlock)
                self._mark(node)
                stmt, cont = self._switch(node, block, stops)
                out.append(stmt)
                if cont is None:
                    return out, EXIT
                node = cont
                continue
            if n.type == "loop":  # loop block without back edge is reported in run()
                raise StructureError("Неверно оформлен цикл «для»", [node])
            if n.type in ("loop_start", "loop_end"):
                raise StructureError("Начало и конец цикла должны ограничивать одно тело цикла", [node])
            raise StructureError(f"Неизвестный тип блока {n.type}", [node])  # pragma: no cover

    def _merge(self, node: str) -> str:
        return self.ipdom.get(node, EXIT)

    def _branches(self, node: str, targets: List[str], stops: frozenset):
        """Structure the branches of a decision/switch; returns (bodies, continuation or None)."""
        merge = self._merge(node)
        branch_stops = stops | {merge}
        bodies: List[List[PStmt]] = []
        ends: Set[str] = set()
        for target in targets:
            body, reached = self.seq(target, branch_stops)
            bodies.append(body)
            if reached != EXIT:
                ends.add(reached)
        if not ends:
            return bodies, None  # every branch halts
        if len(ends) > 1:
            raise StructureError(
                "Ветви расходятся в разные места схемы (например, одна выходит из цикла, а другая — нет). "
                "Ветви условия должны сходиться в одну точку",
                [node],
            )
        return bodies, ends.pop()

    def _switch(self, node: str, block: SwitchBlock, stops: frozenset):
        edges = [e for e in self.fc.out.get(node, []) if e.target in self.fc.nodes]
        case_edges, default_edge = [], None
        for e in edges:
            if e.branch == "default":
                default_edge = e
                continue
            try:
                label = parse_case_label(e.label)
            except LabelError as exc:
                raise StructureError(f"Ветвь выбора: {exc.message}", [node]) from None
            if label.is_default:
                default_edge = e
            else:
                case_edges.append((e, label.values))
        targets = [e.target for e, _ in case_edges] + ([default_edge.target] if default_edge else [])
        bodies, cont = self._branches(node, targets, stops)
        cases = [PCase(values, bodies[i], e.id) for i, (e, values) in enumerate(case_edges)]
        default = bodies[-1] if default_edge else None
        # merge cases that lead to the same block (fall-through style)
        merged: List[PCase] = []
        by_target: Dict[str, PCase] = {}
        for (e, _), case in zip(case_edges, cases):
            if e.target in by_target:
                by_target[e.target].values.extend(case.values)
                continue
            by_target[e.target] = case
            merged.append(case)
        return PSwitch(block.expr, merged, default, node), cont

    def make_loop(self, header: str, stops: frozenset) -> Tuple[PStmt, str]:
        body_set = self.loops[header]
        n = self.fc.nodes[header]
        block = self.blocks[header]
        latches = self.back_edges[header]
        exits = [(u, v) for u in body_set for v in self.adj.get(u, []) if v not in body_set and v != EXIT]

        def body_stops(*extra: str) -> frozenset:
            # `end` blocks are never stops: reaching one inside a loop body means «стоп»
            return stops | {x for x in extra if self.fc.nodes.get(x) is None or self.fc.nodes[x].type != "end"}

        if header in self.paired_loops:
            latch, exit_target = self.paired_loops[header]
            body_target = self._single_successor(header)
            if body_target not in body_set or exit_target in body_set:
                raise StructureError("Тело цикла должно находиться между его началом и концом", [header, latch])
            pre = block.expr if isinstance(block, ConditionBlock) else None
            end_block = self.blocks[latch]
            post = end_block.expr if isinstance(end_block, ConditionBlock) else None
            allowed = {source for source, condition in ((header, pre), (latch, post)) if condition is not None}
            self._check_single_exit(header, exits, allowed, exit_target)
            body, reached = self.seq(body_target, body_stops(latch, exit_target))
            self._check_body_end(header, reached, latch, exit_target)
            self._mark(header)
            self._mark(latch)
            if pre is None:
                return PRepeat(body, post, latch), exit_target
            if post is None:
                return PWhile(negate(pre), body, header), exit_target
            repeat = PRepeat(body, Binary("or", post, pre), latch)
            return PIf(negate(pre), [repeat], [], header), exit_target

        # --- for: loop block ------------------------------------------------------------
        if n.type == "loop":
            assert isinstance(block, LoopBlock)
            self._mark(header)
            body_target = self._branch_target(header, "body")
            exit_target = self._branch_target(header, "exit")
            if body_target not in body_set or exit_target in body_set:
                raise StructureError("Ветвь «тело» должна вести внутрь цикла, а «выход» — за его пределы", [header])
            self._check_single_exit(header, exits, {header}, exit_target)
            body, reached = self.seq(body_target, body_stops(header, exit_target))
            self._check_body_end(header, reached, header, exit_target)
            return PFor(block.var, block.start, block.end, block.step, body, header), exit_target

        # --- while: decision header with exactly one branch leaving the loop -------------
        if n.type == "decision":
            assert isinstance(block, ConditionBlock)
            t = self._branch_target(header, "true")
            f = self._branch_target(header, "false")
            t_in, f_in = t in body_set, f in body_set
            if t_in != f_in:
                self._mark(header)
                body_target, exit_target = (t, f) if t_in else (f, t)
                self._check_single_exit(header, exits, {header}, exit_target)
                body, reached = self.seq(body_target, body_stops(header, exit_target))
                self._check_body_end(header, reached, header, exit_target)
                cond = block.expr if t_in else negate(block.expr)
                return PWhile(cond, body, header), exit_target

        # --- repeat … until: decision latch with exactly one branch leaving the loop -----
        if len(latches) == 1:
            latch = latches[0]
            ln = self.fc.nodes[latch]
            lblock = self.blocks[latch]
            if ln.type == "decision" and isinstance(lblock, ConditionBlock):
                t = self._branch_target(latch, "true")
                f = self._branch_target(latch, "false")
                if header in (t, f) and (t not in body_set or f not in body_set):
                    exit_target = f if t == header else t
                    self._check_single_exit(header, exits, {latch}, exit_target)
                    body, reached = self.seq(header, body_stops(latch, exit_target), skip_loop=header)
                    if reached != latch:
                        self._check_body_end(header, reached, latch, exit_target)
                    self._mark(latch)
                    until = negate(lblock.expr) if t == header else lblock.expr
                    return PRepeat(body, until, latch), exit_target

        raise StructureError(
            "Неструктурный цикл: условие выхода должно быть либо в начале цикла (цикл «пока»), "
            "либо в конце (цикл «повторять … до»), либо используйте блок цикла «для»",
            [header] + latches,
        )

    def _reach_without_ends(self, node: str) -> Set[str]:
        adj = {
            u: ([] if self.fc.nodes.get(u) is not None and self.fc.nodes[u].type == "end" else vs)
            for u, vs in self.adj.items()
        }
        return reachable(adj, node)

    def _check_single_exit(
        self, header: str, exits: List[Tuple[str, str]], allowed_sources: Set[str], exit_target: str
    ) -> None:
        """Only the loop condition may leave the loop. Branches that end the program (lead to «Конец»
        without coming back to the loop or its continuation) are allowed: they become «стоп»."""
        exit_is_end = self.fc.nodes[exit_target].type == "end" if exit_target in self.fc.nodes else True
        bad = set()
        for u, v in exits:
            if u in allowed_sources and v == exit_target:
                continue
            reach = self._reach_without_ends(v)
            if header in reach or (exit_target in reach and not exit_is_end):
                bad.add(u)
        bad = sorted(bad)
        if bad:
            raise StructureError(
                "Выход из середины цикла (аналог break) не поддерживается — "
                "покидать цикл можно только через его условие",
                [header] + bad,
            )

    def _check_body_end(self, header: str, reached: str, expected: str, exit_target: str) -> None:
        if reached in (expected, EXIT):
            return
        if reached == exit_target:
            raise StructureError(
                "Из тела цикла есть переход сразу на выход из цикла (аналог break) — так делать нельзя",
                [header],
            )
        raise StructureError("Тело цикла должно возвращаться к заголовку цикла", [header])


def _strip_tail_halts(stmts: List[PStmt]) -> List[PStmt]:
    """`стоп` at the very end of the program is implicit — drop it (recursively in tail ifs)."""
    if not stmts:
        return stmts
    last = stmts[-1]
    if isinstance(last, PHalt):
        return _strip_tail_halts(stmts[:-1]) if len(stmts) > 1 else []
    if isinstance(last, PIf):
        last.then = _strip_tail_halts(last.then)
        last.else_ = _strip_tail_halts(last.else_)
        if not last.then and last.else_:
            stmts[-1] = PIf(negate(last.cond), last.else_, [], last.node_id)
    elif isinstance(last, PSwitch):
        for c in last.cases:
            c.body = _strip_tail_halts(c.body)
        if last.default is not None:
            last.default = _strip_tail_halts(last.default)
    return stmts


def structure(doc: FcjDocument, idom_fn: IdomFn = immediate_dominators) -> StructureResult:
    return Structurer(doc, idom_fn).run()
