"""Symbolic process-flowchart generator.

A scene is a plain dict:
  {"family": "flowchart", "layout": "TB"|"LR", "labels": "neutral"|"natural"|"adversarial",
   "domain": str|None,
   "nodes": [{"id","kind","label"}],          kind in start|end|step|decision
   "edges": [{"id","src","dst","label","back"}], label in None|"Yes"|"No"; back = drawn as a loop-back
   "prior": {decision_id: {"Yes": label, "No": label}}}   commonsense targets (natural/adversarial)

Construction is block-structured, like real process maps: a Start -> step -> End spine
grown by if/else blocks, skips, early exits, loop-backs and plain steps.
"""
from __future__ import annotations

import copy
import random

from .vocab import DOMAINS

NODE_KINDS = ("start", "end", "step", "decision")


def _layers(n_nodes, edges):
    """Longest-path layers over forward (non-back) edges. Node 0 is Start."""
    succ = {i: [] for i in range(n_nodes)}
    indeg = {i: 0 for i in range(n_nodes)}
    for s, d, _l, back in edges:
        if not back:
            succ[s].append(d)
            indeg[d] += 1
    layer = {i: 0 for i in range(n_nodes)}
    order = [i for i in range(n_nodes) if indeg[i] == 0]
    k = 0
    while k < len(order):
        u = order[k]
        k += 1
        for v in succ[u]:
            layer[v] = max(layer[v], layer[u] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                order.append(v)
    if len(order) != n_nodes:
        raise ValueError("forward edges contain a cycle")
    return layer


def _ancestors(x, edges):
    pred = {}
    for s, d, _l, back in edges:
        if not back:
            pred.setdefault(d, []).append(s)
    seen, stack = set(), [x]
    while stack:
        u = stack.pop()
        for p in pred.get(u, []):
            if p not in seen:
                seen.add(p)
                stack.append(p)
    return seen


def generate(rng: random.Random, nodes: int, decisions: int, loops: int,
             layout: str = "TB", labels: str = "natural", max_layers: int = 12):
    """Return a flowchart scene dict, or None if this draw is infeasible."""
    N, D, L = int(nodes), int(decisions), int(loops)
    if L > D or N < 4:
        return None
    kinds = ["start", "step", "end"]
    edges = [[0, 1, None, False], [1, 2, None, False]]  # src, dst, label, back
    exit_node = None
    budget = N - 3

    # choose op types for decisions
    ops = ["loop"] * L
    for _ in range(D - L):
        ops.append(rng.choice(["ifelse", "ifelse", "ifelse", "skip", "skip", "exit"]))
    rng.shuffle(ops)
    ops.sort(key=lambda o: o == "loop")  # loops last: they need ancestors to jump back to

    def cost(op):
        return {"loop": 1, "exit": 1, "skip": 2, "ifelse": 3}[op]

    # downgrade expensive ops until the budget fits
    def total():
        c = sum(cost(o) for o in ops)
        return c + (1 if "exit" in ops else 0)

    while total() > budget:
        idx = [i for i, o in enumerate(ops) if o in ("ifelse", "skip")]
        if not idx:
            return None
        i = idx[0]
        ops[i] = "skip" if ops[i] == "ifelse" else "exit"
    if total() > budget:
        return None

    def new(kind):
        kinds.append(kind)
        return len(kinds) - 1

    def yn():
        return ("Yes", "No") if rng.random() < 0.5 else ("No", "Yes")

    for oi, op in enumerate(ops):
        fwd = [i for i, e in enumerate(edges) if not e[3]]
        if op == "loop":
            cands = []
            spare = budget - sum(cost(o) for o in ops[oi:])
            while spare > 0 and not any(kinds[edges[i][0]] in ("step", "decision") and edges[i][0] != 0
                                        and [a for a in _ancestors(edges[i][0], edges) if a != 0 and kinds[a] != "end"]
                                        for i in fwd):
                i = rng.choice(fwd)
                u, v, lab, _b = edges[i]
                w = new("step")
                edges[i] = [u, w, lab, False]
                edges.append([w, v, None, False])
                budget -= 1
                spare -= 1
                fwd = [i for i, e in enumerate(edges) if not e[3]]
            for i in fwd:
                x = edges[i][0]
                if kinds[x] in ("step", "decision") and x != 0:
                    anc = [a for a in sorted(_ancestors(x, edges)) if a != 0 and kinds[a] != "end"]
                    if anc:
                        cands.append((i, anc))
            if not cands:
                return None
            i, anc = cands[rng.randrange(len(cands))]
            x, z, lab, _ = edges[i]
            y = rng.choice(anc)
            d = new("decision")
            a, b = yn()
            edges[i] = [x, d, lab, False]
            edges.append([d, z, a, False])
            edges.append([d, y, b, True])
            budget -= 1
        else:
            cands = [i for i in fwd if not (op == "exit" and edges[i][1] == exit_node)]
            i = cands[rng.randrange(len(cands))]
            u, v, lab, _ = edges[i]
            d = new("decision")
            a, b = yn()
            edges[i] = [u, d, lab, False]
            if op == "ifelse":
                s1, s2 = new("step"), new("step")
                edges += [[d, s1, a, False], [d, s2, b, False], [s1, v, None, False], [s2, v, None, False]]
                budget -= 3
            elif op == "skip":
                s1 = new("step")
                edges += [[d, s1, a, False], [s1, v, None, False], [d, v, b, False]]
                budget -= 2
            else:  # exit
                if exit_node is None:
                    exit_node = new("end")
                    budget -= 1
                edges += [[d, v, a, False], [d, exit_node, b, False]]
                budget -= 1

    # fill remaining budget with plain steps, preferring edges with layer slack (keeps depth low)
    while budget > 0:
        layer = _layers(len(kinds), edges)
        weights = []
        lw = {}
        for k in layer.values():
            lw[k] = lw.get(k, 0) + 1
        for s, d, _l, back in edges:
            if back:
                weights.append(0.5)
            else:
                slack = layer[d] - layer[s] - 1
                weights.append(40.0 if slack > 0 else float(lw[layer[s]]) ** 2)
        i = rng.choices(range(len(edges)), weights=weights)[0]
        u, v, lab, back = edges[i]
        w = new("step")
        if back:
            edges[i] = [u, w, lab, False]
            edges.append([w, v, None, True])
        else:
            edges[i] = [u, w, lab, False]
            edges.append([w, v, None, False])
        budget -= 1

    layer = _layers(len(kinds), edges)
    if max(layer.values()) + 1 > max_layers:
        return None
    # loop-backs between adjacent layers would overlap their forward partner
    for s, d, _l, back in edges:
        if back and layer[s] - layer[d] < 2:
            return None
    pairs = [(s, d) for s, d, _l, _b in edges]
    if len(set(pairs)) != len(pairs) or any((d, s) in set(pairs) for s, d in pairs):
        return None

    # canonical ids: by (layer, creation index)
    order = sorted(range(len(kinds)), key=lambda i: (layer[i], i))
    rename = {old: f"n{k}" for k, old in enumerate(order)}
    nodes_out = [{"id": rename[o], "kind": kinds[o], "label": None} for o in order]
    edges_sorted = sorted(edges, key=lambda e: (order.index(e[0]), order.index(e[1])))
    edges_out = [{"id": f"e{k}", "src": rename[s], "dst": rename[d], "label": lab, "back": bool(back)}
                 for k, (s, d, lab, back) in enumerate(edges_sorted)]
    scene = {"family": "flowchart", "layout": layout, "labels": labels, "domain": None,
             "nodes": nodes_out, "edges": edges_out, "prior": {}}
    if not assign_labels(scene, rng):
        return None
    return scene


def assign_labels(scene, rng) -> bool:
    nodes = scene["nodes"]
    mode = scene["labels"]
    by_id = {n["id"]: n for n in nodes}
    ends = [n for n in nodes if n["kind"] == "end"]
    # the main End is the one with the most incoming arrows (ties: first)
    indeg = {n["id"]: 0 for n in nodes}
    for e in scene["edges"]:
        indeg[e["dst"]] += 1
    ends.sort(key=lambda n: -indeg[n["id"]])
    for n in nodes:
        if n["kind"] == "start":
            n["label"] = "Start"
    ends[0]["label"] = "End"
    steps = [n for n in nodes if n["kind"] == "step"]
    decs = [n for n in nodes if n["kind"] == "decision"]
    if mode == "neutral":
        if len(ends) > 1:
            ends[1]["label"] = "Exit"
        nums = list(range(1, len(steps) + 1))
        rng.shuffle(nums)
        for n, k in zip(steps, nums):
            n["label"] = f"Step {k}"
        letters = [chr(ord("A") + i) for i in range(len(decs))]
        rng.shuffle(letters)
        for n, c in zip(decs, letters):
            n["label"] = f"Check {c}?"
        return True

    domain = rng.choice(sorted(DOMAINS))
    voc = DOMAINS[domain]
    scene["domain"] = domain
    if len(ends) > 1:
        ends[1]["label"] = voc["exit"]
    out = {d["id"]: {} for d in decs}
    for e in scene["edges"]:
        if e["src"] in out and e["label"]:
            out[e["src"]][e["label"]] = e["dst"]
    templates = rng.sample(voc["decisions"], len(decs))
    used = {"Start", "End", voc["exit"]}
    paired = 0
    for d, (q, yes_lab, no_lab) in zip(decs, templates):
        d["label"] = q
        used.add(q)
        ty, tn = by_id[out[d["id"]]["Yes"]], by_id[out[d["id"]]["No"]]
        free_y = ty["kind"] == "step" and ty["label"] is None
        free_n = tn["kind"] == "step" and tn["label"] is None
        if free_y and free_n:
            if mode == "adversarial":
                ty["label"], tn["label"] = no_lab, yes_lab
            else:
                ty["label"], tn["label"] = yes_lab, no_lab
            scene["prior"][d["id"]] = {"Yes": yes_lab, "No": no_lab}
            used.update([yes_lab, no_lab])
            paired += 1
        elif mode != "adversarial":
            if free_y:
                ty["label"] = yes_lab
                used.add(yes_lab)
            if free_n:
                tn["label"] = no_lab
                used.add(no_lab)
    if mode == "adversarial" and paired == 0:
        return False
    pool = [s for s in voc["steps"] if s not in used]
    rest = [n for n in steps if n["label"] is None]
    if len(rest) > len(pool):
        return False
    picks = sorted(rng.sample(range(len(pool)), len(rest)))
    for n, k in zip(rest, picks):
        n["label"] = pool[k]
    labels = [n["label"] for n in nodes]
    return len(set(labels)) == len(labels)


def to_scene_copy(scene):
    return copy.deepcopy(scene)
