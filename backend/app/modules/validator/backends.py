"""Graph backends for the rule engine: hand-written algorithms vs networkx."""
from __future__ import annotations

from typing import List, Optional, Set

from app.core import graph as g
from app.core.graph import Adj

from .checks import GraphBackend


def _base_stats(adj: Adj, start: Optional[str]) -> dict:
    n = len(adj)
    e = sum(len(v) for v in adj.values())
    stats = {"blocks": n, "edges": e, "cyclomatic_complexity": max(1, e - n + 2) if n else 0}
    if start is not None:
        stats["loops"] = len(g.retreating_edges(adj, start))
    return stats


class AlgorithmBackend(GraphBackend):
    """Zero-dependency implementations from app.core.graph (BFS, Cooper–Harvey–Kennedy dominators)."""

    name = "algorithm"

    def reachable(self, adj: Adj, start: str) -> Set[str]:
        return g.reachable(adj, start)

    def reaching(self, adj: Adj, targets: List[str]) -> Set[str]:
        return g.reaching(adj, targets)

    @staticmethod
    def idom(adj: Adj, start: str):
        return g.immediate_dominators(adj, start)

    def stats(self, adj: Adj, start: Optional[str]) -> dict:
        return _base_stats(adj, start)


class NetworkxBackend(GraphBackend):
    """networkx: descendants/ancestors, immediate_dominators, cycle and SCC analysis."""

    name = "networkx"

    @staticmethod
    def _graph(adj: Adj):
        import networkx as nx

        G = nx.DiGraph()
        G.add_nodes_from(adj.keys())
        G.add_edges_from((u, v) for u, vs in adj.items() for v in vs)
        return G

    def reachable(self, adj: Adj, start: str) -> Set[str]:
        import networkx as nx

        G = self._graph(adj)
        return set(nx.descendants(G, start)) | {start} if start in G else {start}

    def reaching(self, adj: Adj, targets: List[str]) -> Set[str]:
        import networkx as nx

        G = self._graph(adj)
        out: Set[str] = set()
        for t in targets:
            if t in G:
                out |= set(nx.ancestors(G, t)) | {t}
        return out

    @staticmethod
    def idom(adj: Adj, start: str):
        return g.networkx_idom(adj, start)

    def stats(self, adj: Adj, start: Optional[str]) -> dict:
        import itertools

        import networkx as nx

        stats = _base_stats(adj, start)
        G = self._graph(adj)
        cycles = list(itertools.islice(nx.simple_cycles(G), 101))
        stats["simple_cycles"] = len(cycles) if len(cycles) <= 100 else ">100"
        stats["strongly_connected_components"] = nx.number_strongly_connected_components(G)
        condensed = nx.condensation(G)
        stats["longest_path_blocks"] = nx.dag_longest_path_length(condensed) + 1 if len(condensed) else 0
        return stats
