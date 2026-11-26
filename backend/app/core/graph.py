"""Hand-written graph algorithms (no dependencies).

The `algorithm` engines use these; the `library` engines use networkx equivalents. Both expose the
same signatures so the structurer can be parametrised by either implementation.

Adjacency format: Dict[node, List[node]] (every node must be a key, possibly with []).
"""
from __future__ import annotations

from collections import deque
from typing import Callable, Dict, Hashable, Iterable, List, Set

Adj = Dict[Hashable, List[Hashable]]
IdomFn = Callable[[Adj, Hashable], Dict[Hashable, Hashable]]


def reachable(adj: Adj, start: Hashable) -> Set[Hashable]:
    seen = {start}
    queue = deque([start])
    while queue:
        u = queue.popleft()
        for v in adj.get(u, []):
            if v not in seen:
                seen.add(v)
                queue.append(v)
    return seen


def reverse(adj: Adj) -> Adj:
    rev: Adj = {u: [] for u in adj}
    for u, vs in adj.items():
        for v in vs:
            rev.setdefault(v, []).append(u)
    return rev


def reaching(adj: Adj, targets: Iterable[Hashable]) -> Set[Hashable]:
    """Nodes from which at least one target is reachable (targets included)."""
    rev = reverse(adj)
    seen: Set[Hashable] = set()
    queue = deque()
    for t in targets:
        if t not in seen:
            seen.add(t)
            queue.append(t)
    while queue:
        u = queue.popleft()
        for v in rev.get(u, []):
            if v not in seen:
                seen.add(v)
                queue.append(v)
    return seen


def postorder(adj: Adj, start: Hashable) -> List[Hashable]:
    """Iterative DFS postorder (deterministic: successors in adjacency order)."""
    order: List[Hashable] = []
    seen = {start}
    stack = [(start, iter(adj.get(start, [])))]
    while stack:
        node, it = stack[-1]
        for nxt in it:
            if nxt not in seen:
                seen.add(nxt)
                stack.append((nxt, iter(adj.get(nxt, []))))
                break
        else:
            stack.pop()
            order.append(node)
    return order


def immediate_dominators(adj: Adj, start: Hashable) -> Dict[Hashable, Hashable]:
    """Cooper–Harvey–Kennedy "A Simple, Fast Dominance Algorithm" (2001).

    Returns idom for every node reachable from `start`; idom[start] == start (networkx convention).
    """
    order = postorder(adj, start)
    index = {node: i for i, node in enumerate(order)}
    preds = reverse({n: [v for v in adj.get(n, []) if v in index] for n in order})
    idom: Dict[Hashable, Hashable] = {start: start}

    def intersect(a: Hashable, b: Hashable) -> Hashable:
        while a != b:
            while index[a] < index[b]:
                a = idom[a]
            while index[b] < index[a]:
                b = idom[b]
        return a

    changed = True
    rpo = list(reversed(order))
    while changed:
        changed = False
        for node in rpo:
            if node == start:
                continue
            candidates = [p for p in preds.get(node, []) if p in idom]
            if not candidates:
                continue
            new_idom = candidates[0]
            for p in candidates[1:]:
                new_idom = intersect(p, new_idom)
            if idom.get(node) != new_idom:
                idom[node] = new_idom
                changed = True
    return idom


def dominates(idom: Dict[Hashable, Hashable], a: Hashable, b: Hashable) -> bool:
    """True if `a` dominates `b` according to an idom map."""
    if b not in idom:
        return False
    node = b
    while True:
        if node == a:
            return True
        parent = idom.get(node)
        if parent is None or parent == node:
            return node == a
        node = parent


def retreating_edges(adj: Adj, start: Hashable) -> List[tuple]:
    """Edges (u, v) where v is on the DFS stack when u is explored (cycle-closing edges)."""
    result = []
    on_stack = {start}
    seen = {start}
    stack = [(start, iter(adj.get(start, [])))]
    while stack:
        node, it = stack[-1]
        advanced = False
        for nxt in it:
            if nxt in on_stack:
                result.append((node, nxt))
            elif nxt not in seen:
                seen.add(nxt)
                on_stack.add(nxt)
                stack.append((nxt, iter(adj.get(nxt, []))))
                advanced = True
                break
        if not advanced:
            stack.pop()
            on_stack.discard(node)
    return result


def natural_loop(adj: Adj, header: Hashable, latches: Iterable[Hashable]) -> Set[Hashable]:
    rev = reverse(adj)
    body = {header}
    stack = [l for l in latches if l != header]
    body.update(stack)
    while stack:
        u = stack.pop()
        for p in rev.get(u, []):
            if p not in body:
                body.add(p)
                stack.append(p)
    return body


def networkx_idom(adj: Adj, start: Hashable) -> Dict[Hashable, Hashable]:
    """Same contract as `immediate_dominators`, implemented with networkx (lazy import)."""
    import networkx as nx

    g = nx.DiGraph()
    g.add_nodes_from(adj.keys())
    for u, vs in adj.items():
        for v in vs:
            g.add_edge(u, v)
    idom = dict(nx.immediate_dominators(g, start))
    idom[start] = start
    return idom
