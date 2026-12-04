"""Primary solver: networkx on the symbolic scene graph.

Every solver returns the canonical answer string, or None when the question is undefined
on this scene.  `matches` returns the full candidate set for "which" questions (G3).
"""
from __future__ import annotations

import networkx as nx

from ..schema import set_answer


def fc_graph(scene) -> nx.DiGraph:
    g = nx.DiGraph()
    for n in scene["nodes"]:
        g.add_node(n["id"], label=n["label"], kind=n["kind"])
    for e in scene["edges"]:
        g.add_edge(e["src"], e["dst"], label=e["label"], id=e["id"])
    return g


def rm_graph(scene) -> nx.MultiGraph:
    """Route map: stations are nodes; each consecutive pair on a line is an edge keyed by line."""
    g = nx.MultiGraph()
    for s in scene["stations"]:
        g.add_node(s["id"], label=s["label"])
    for ln in scene["lines"]:
        for a, b in zip(ln["stops"][:-1], ln["stops"][1:]):
            g.add_edge(a, b, key=ln["name"])
    return g


def _label(scene, nid):
    for n in scene.get("nodes", scene.get("stations", [])):
        if n["id"] == nid:
            return n["label"]
    raise KeyError(nid)


def matches(scene, qtype, p):
    """All objects that satisfy a 'which' question (list of ids/labels)."""
    if scene["family"] == "flowchart":
        g = fc_graph(scene)
        if qtype == "next_step":
            outs = [(d, a["label"]) for _s, d, a in g.out_edges(p["node"], data=True)]
            if p.get("branch"):
                return sorted(d for d, lab in outs if lab == p["branch"])
            return sorted(d for d, _lab in outs)
        if qtype == "loop_member":
            cyc = set()
            for comp in nx.strongly_connected_components(g):
                if len(comp) > 1:
                    cyc |= comp
            cyc |= {u for u, v in g.edges() if u == v}
            return sorted(o for o in p["options"] if o in cyc)
    else:
        if qtype == "interchange":
            lines = {ln["name"]: set(ln["stops"]) for ln in scene["lines"]}
            both = lines[p["line_a"]] & lines[p["line_b"]]
            return sorted(both)
    raise ValueError(qtype)


def solve(scene, qtype, p):
    if scene["family"] == "flowchart":
        return _solve_fc(scene, qtype, p)
    return _solve_rm(scene, qtype, p)


def _solve_fc(scene, qtype, p):
    g = fc_graph(scene)
    if qtype in ("next_step", "loop_member"):
        m = matches(scene, qtype, p)
        return _label(scene, m[0]) if len(m) == 1 else None
    if qtype == "reachability":
        return "yes" if nx.has_path(g, p["src"], p["dst"]) else "no"
    if qtype == "shortest_path":
        try:
            return str(nx.shortest_path_length(g, p["src"], p["dst"]))
        except nx.NetworkXNoPath:
            return None
    if qtype == "in_degree":
        return str(g.in_degree(p["node"]))
    raise ValueError(qtype)


def _solve_rm(scene, qtype, p):
    lines = {ln["name"]: ln["stops"] for ln in scene["lines"]}
    if qtype == "stops_between":
        stops = lines[p["line"]]
        if p["src"] not in stops or p["dst"] not in stops:
            return None
        return str(abs(stops.index(p["src"]) - stops.index(p["dst"])))
    if qtype == "line_membership":
        names = [n for n, st in lines.items() if p["station"] in st]
        return set_answer(names) if names else None
    if qtype == "interchange":
        m = matches(scene, qtype, p)
        return _label(scene, m[0]) if len(m) == 1 else None
    if qtype == "min_interchanges":
        # state graph: (station, line) nodes; riding along a line costs 0, changing costs 1
        h = nx.DiGraph()
        for name, st in lines.items():
            for a, b in zip(st[:-1], st[1:]):
                h.add_edge((a, name), (b, name), weight=0)
                h.add_edge((b, name), (a, name), weight=0)
            for s in st:
                h.add_node((s, name))
        for s in {s for st in lines.values() for s in st}:
            on = [n for n, st in lines.items() if s in st]
            for a in on:
                for b in on:
                    if a != b:
                        h.add_edge((s, a), (s, b), weight=1)
        src_nodes = [(p["src"], n) for n, st in lines.items() if p["src"] in st]
        dst_nodes = {(p["dst"], n) for n, st in lines.items() if p["dst"] in st}
        if not src_nodes or not dst_nodes:
            return None
        h.add_node("S")
        for s in src_nodes:
            h.add_edge("S", s, weight=0)
        best = None
        dist = nx.single_source_dijkstra_path_length(h, "S", weight="weight")
        for d in dst_nodes:
            if d in dist and (best is None or dist[d] < best):
                best = dist[d]
        return None if best is None else str(best)
    raise ValueError(qtype)
