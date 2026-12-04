"""Layered (Sugiyama-lite) flowchart layout with an exact, geometric crossing count.

Steps: size nodes from their wrapped labels -> longest-path layers -> dummy nodes for long
edges -> barycentre ordering (several candidates) -> coordinate assignment -> port spreading
-> smoothed routes -> edge-label placement.  Crossings are counted from the final polylines.
"""
from __future__ import annotations

import math
import random

import numpy as np

from . import geom
from .text import block_size, text_width, wrap

W = H = 1024
MARGIN = 28
ARROW_LEN = 11.0
LONG_SIDES = (1024, 1152, 1280, 1408, 1536)
LABEL_PX = 12.0

SHAPE = {"start": "ellipse", "end": "ellipse", "step": "rect", "decision": "diamond"}


class LayoutError(Exception):
    pass


def node_size(kind, label, px, direction):
    max_w = {"step": 104 if direction == "TB" else 92, "decision": 84, "start": 100, "end": 100}[kind]
    lines = wrap(label, px, max_w, max_lines=3)
    if lines is None:
        lines = wrap(label, px, max_w * 1.4, max_lines=3)
        if lines is None:
            raise LayoutError(f"label does not wrap: {label!r}")
    tw, th = block_size(lines, px)
    if kind == "step":
        w, h = max(tw + 22, 76), th + 18
    elif kind == "decision":
        w, h = 2 * (tw / 2 + 5) / 0.46, 2 * (th / 2 + 4) / 0.46
        w = max(w, 1.35 * h)
        h = max(h, 0.55 * w)
    else:
        w, h = max(tw * 1.45 + 22, 84), th * 1.75 + 14
    return lines, float(math.ceil(w)), float(math.ceil(h))


def _layers(scene):
    ids = [n["id"] for n in scene["nodes"]]
    succ = {i: [] for i in ids}
    indeg = {i: 0 for i in ids}
    for e in scene["edges"]:
        if not e["back"]:
            succ[e["src"]].append(e["dst"])
            indeg[e["dst"]] += 1
    layer = {i: 0 for i in ids}
    queue = [i for i in ids if indeg[i] == 0]
    k = 0
    while k < len(queue):
        u = queue[k]
        k += 1
        for v in succ[u]:
            layer[v] = max(layer[v], layer[u] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)
    return layer


class _Graph:
    """Layered graph with dummy nodes. Virtual node ids: real ids or 'eID#k'."""

    def __init__(self, scene, layer):
        self.layer = dict(layer)
        self.chains = {}  # eid -> list of vnodes from upper layer to lower layer
        self.reversed = {}
        for e in scene["edges"]:
            s, d = e["src"], e["dst"]
            up, lo = (s, d) if layer[s] < layer[d] else (d, s)
            chain = [up]
            for k, l in enumerate(range(layer[up] + 1, layer[lo])):
                v = f"{e['id']}#{k}"
                self.layer[v] = l
                chain.append(v)
            chain.append(lo)
            self.chains[e["id"]] = chain
            self.reversed[e["id"]] = up != s
        nl = max(self.layer.values()) + 1
        self.layers = [[] for _ in range(nl)]
        for v in self.layer:
            self.layers[self.layer[v]].append(v)
        self.up = {v: [] for v in self.layer}
        self.down = {v: [] for v in self.layer}
        for chain in self.chains.values():
            for a, b in zip(chain[:-1], chain[1:]):
                self.down[a].append(b)
                self.up[b].append(a)


def _order(g: _Graph, rng: random.Random, sweeps: int, shuffle: bool):
    layers = [list(l) for l in g.layers]
    if shuffle:
        for l in layers:
            rng.shuffle(l)
    else:
        # DFS discovery order from the top
        seen, order = set(), []
        def visit(v):
            stack = [v]
            while stack:
                u = stack.pop()
                if u in seen:
                    continue
                seen.add(u)
                order.append(u)
                stack.extend(reversed(g.down[u]))
        for v in layers[0]:
            visit(v)
        for l in layers:
            for v in l:
                visit(v)
        rank = {v: i for i, v in enumerate(order)}
        layers = [sorted(l, key=lambda v: rank[v]) for l in layers]
    pos = {}
    for l in layers:
        for i, v in enumerate(l):
            pos[v] = i
    for s in range(sweeps):
        rng_idx = range(1, len(layers)) if s % 2 == 0 else range(len(layers) - 2, -1, -1)
        for li in rng_idx:
            nb = g.up if s % 2 == 0 else g.down
            def key(v):
                ns = nb[v]
                return (sum(pos[n] for n in ns) / len(ns)) if ns else pos[v]
            layers[li].sort(key=lambda v: (key(v), pos[v]))
            for i, v in enumerate(layers[li]):
                pos[v] = i
    return layers


def _coords(g: _Graph, layers, ext_o, ext_l, direction, Wc, Hc):
    """Assign (order-axis, layer-axis) coordinates. Raises LayoutError if it does not fit."""
    span_o = (Wc if direction == "TB" else Hc) - 2 * MARGIN
    span_l = (Hc if direction == "TB" else Wc) - 2 * MARGIN
    gap_node = 26 if direction == "TB" else 20
    gap_dummy = 18

    def sep(a, b):
        da, db = a not in ext_o, b not in ext_o
        gap = gap_dummy if (da or db) else gap_node
        return (ext_o.get(a, 6) + ext_o.get(b, 6)) / 2 + gap

    # fit check along order axis
    for l in layers:
        need = sum(sep(a, b) for a, b in zip(l[:-1], l[1:])) + (ext_o.get(l[0], 6) + ext_o.get(l[-1], 6)) / 2
        if need > span_o:
            raise LayoutError("layer too wide")
    o = {}
    for l in layers:
        x = 0.0
        for i, v in enumerate(l):
            if i:
                x += sep(l[i - 1], v)
            o[v] = x
        shift = -x / 2
        for v in l:
            o[v] += shift
    for it in range(10):
        seq = range(len(layers)) if it % 2 == 0 else range(len(layers) - 1, -1, -1)
        for li in seq:
            l = layers[li]
            desired = []
            for v in l:
                ns = g.up[v] + g.down[v]
                if ns:
                    wts = [3.0 if (n not in ext_o) else 1.0 for n in ns]
                    d = sum(o[n] * w for n, w in zip(ns, wts)) / sum(wts)
                    if v not in ext_o:
                        d = 0.3 * o[v] + 0.7 * d
                else:
                    d = o[v]
                desired.append(d)
            n = len(l)
            left = list(desired)
            for i in range(1, n):
                left[i] = max(left[i], left[i - 1] + sep(l[i - 1], l[i]))
            right = list(desired)
            for i in range(n - 2, -1, -1):
                right[i] = min(right[i], right[i + 1] - sep(l[i], l[i + 1]))
            xs = [(a + b) / 2 for a, b in zip(left, right)]
            for i in range(1, n):
                xs[i] = max(xs[i], xs[i - 1] + sep(l[i - 1], l[i]))
            for v, x in zip(l, xs):
                o[v] = x
    lo = min(o[v] - ext_o.get(v, 6) / 2 for v in o)
    hi = max(o[v] + ext_o.get(v, 6) / 2 for v in o)
    if hi - lo > span_o:
        # compress: re-pack each layer around its mean (rare); fall back to failure
        raise LayoutError("drawing too wide")
    centre = MARGIN + span_o / 2
    shift = centre - (lo + hi) / 2
    for v in o:
        o[v] += shift
    # layer axis
    thick = [max([ext_l[v] for v in l if v in ext_l] or [0]) for l in layers]
    nl = len(layers)
    min_gap = 34 if direction == "TB" else 44
    if nl > 1:
        gap = (span_l - sum(thick)) / (nl - 1)
        if gap < min_gap:
            raise LayoutError("too many layers")
        gap = min(gap, 84 if direction == "TB" else 96)
    else:
        gap = 0
    total = sum(thick) + gap * (nl - 1)
    cur = MARGIN + (span_l - total) / 2
    lcoord = []
    for t in thick:
        lcoord.append(cur + t / 2)
        cur += t + gap
    lpos = {v: lcoord[g.layer[v]] for v in g.layer}
    g.thick = {i: t for i, t in enumerate(thick)}
    return o, lpos


def _xy(direction, o, l):
    return (o, l) if direction == "TB" else (l, o)


def build(scene, rng: random.Random, target_crossings=None, n_candidates=6, n_orderings=40, font_px=14.0):
    """Lay out a flowchart scene. Returns a layout dict; raises LayoutError."""
    direction = scene["layout"]
    nodes = {}
    for n in scene["nodes"]:
        lines, w, h = node_size(n["kind"], n["label"], font_px, direction)
        nodes[n["id"]] = {"kind": n["kind"], "shape": SHAPE[n["kind"]], "lines": lines, "w": w, "h": h}
    layer = _layers(scene)
    g = _Graph(scene, layer)
    ext_o = {i: (d["w"] if direction == "TB" else d["h"]) for i, d in nodes.items()}
    ext_l = {i: (d["h"] if direction == "TB" else d["w"]) for i, d in nodes.items()}

    goal = 0 if target_crossings is None else target_crossings
    base = _order(g, rng, sweeps=8, shuffle=False)
    cands = [base]
    for c in range(n_orderings - 1):
        # perturb the crossing-minimised order with a few adjacent swaps; the number of swaps
        # (and so the crossings) grows with the target
        lay_ = [list(l) for l in base]
        n_sw = rng.randint(1, 3 + 2 * goal)
        for _ in range(n_sw):
            multi = [l for l in lay_ if len(l) > 1]
            if not multi:
                break
            l = rng.choice(multi)
            i = rng.randrange(len(l) - 1)
            l[i], l[i + 1] = l[i + 1], l[i]
        cands.append(lay_)
    scored = sorted(range(len(cands)), key=lambda i: (abs(_comb_crossings(g, cands[i]) - goal), i))
    best, best_key, errors = None, None, []
    for rank, i in enumerate(scored[:n_candidates]):
        try:
            lay = _finish(scene, g, nodes, cands[i], ext_o, ext_l, direction, font_px)
        except LayoutError as ex:
            errors.append(str(ex))
            continue
        key = (abs(lay["crossings"] - goal), rank)
        if best_key is None or key < best_key:
            best, best_key = lay, key
        if best_key[0] == 0:
            break
    if best is None:
        raise LayoutError(errors[0] if errors else "no layout")
    return best


def _comb_crossings(g, layers):
    """Crossings implied by the ordering alone (straight segments between adjacent layers)."""
    pos = {v: i for l in layers for i, v in enumerate(l)}
    total = 0
    for l in layers[:-1]:
        segs = [(pos[u], pos[v]) for u in l for v in g.down[u]]
        segs.sort()
        for i in range(len(segs)):
            a1, b1 = segs[i]
            for j in range(i + 1, len(segs)):
                a2, b2 = segs[j]
                if a2 > a1 and b2 < b1:
                    total += 1
    return total


def _finish(scene, g, nodes, layers, ext_o, ext_l, direction, font_px):
    o = lpos = None
    for long_side in LONG_SIDES:
        Wc, Hc = (W, long_side) if direction == "TB" else (long_side, H)
        try:
            o, lpos = _coords(g, layers, ext_o, ext_l, direction, Wc, Hc)
            break
        except LayoutError as ex:
            if "layers" not in str(ex):
                raise
    if o is None:
        raise LayoutError("too many layers")
    vpos = {v: _xy(direction, o[v], lpos[v]) for v in g.layer}
    out_nodes = {}
    for i, d in nodes.items():
        cx, cy = vpos[i]
        out_nodes[i] = dict(d, cx=round(cx, 2), cy=round(cy, 2))
    lay = {"W": Wc, "H": Hc, "direction": direction, "font_px": font_px, "label_px": LABEL_PX,
           "nodes": out_nodes, "edges": {}}
    raw = {}
    for e in scene["edges"]:
        chain = g.chains[e["id"]]
        pts = [vpos[chain[0]]]
        for v in chain[1:-1]:
            # dummies run straight through their layer's band, bends happen in the gaps
            half = g.thick[g.layer[v]] / 2 + 2
            pts.append(_xy(direction, o[v], lpos[v] - half))
            pts.append(_xy(direction, o[v], lpos[v] + half))
        pts.append(vpos[chain[-1]])
        if g.reversed[e["id"]]:
            pts = pts[::-1]
        raw[e["id"]] = pts
    routes = assign_ports(lay, scene["edges"], raw)
    for e in scene["edges"]:
        lay["edges"][e["id"]] = {"points": routes[e["id"]], "label": e["label"], "label_box": None}
    clear_of_nodes(lay, scene["edges"])
    place_labels(lay, scene["edges"])
    lay["crossings"] = measure_crossings(lay, scene["edges"])
    return lay


def clear_of_nodes(lay, edges):
    nodes = lay["nodes"]
    boxes = {k: node_box(n, 4) for k, n in nodes.items()}
    for e in edges:
        pts = geom.densify(lay["edges"][e["id"]]["points"], 3.0)
        for nid, b in boxes.items():
            if nid != e["src"] and nid != e["dst"] and geom.points_in_box(pts, b).any():
                raise LayoutError("edge through node")


def _side(direction, node, nb):
    """Which side of the node a neighbouring point lies on, and its order-axis coordinate."""
    dx, dy = nb[0] - node["cx"], nb[1] - node["cy"]
    if direction == "TB":
        if abs(dy) > node["h"] / 2:
            return ("down" if dy > 0 else "up"), nb[0]
        return ("right" if dx > 0 else "left"), nb[1]
    if abs(dx) > node["w"] / 2:
        return ("down" if dx > 0 else "up"), nb[1]
    return ("right" if dy > 0 else "left"), nb[0]


def assign_ports(lay, edges, raw):
    """Spread attachment points of the edges on each node side; return smoothed routes."""
    direction = lay["direction"]
    nodes = lay["nodes"]
    groups = {}
    for e in edges:
        pts = raw[e["id"]]
        for end, nid, nb in (("src", e["src"], pts[1]), ("dst", e["dst"], pts[-2])):
            side, key = _side(direction, nodes[nid], nb)
            groups.setdefault((nid, side), []).append((key, e["id"], end))
    aim = {}
    side_of = {}
    for (nid, side), items in groups.items():
        for _k, eid, end in items:
            side_of[(eid, end)] = side
        items.sort()
        n = nodes[nid]
        along_o = side in ("up", "down")
        ext = (n["w"] if direction == "TB" else n["h"]) if along_o else (n["h"] if direction == "TB" else n["w"])
        k = len(items)
        frac = 0.5 if n["shape"] == "rect" else 0.34
        spread = min(ext * frac, 16.0 * (k - 1))
        for idx, (_key, eid, end) in enumerate(items):
            off = 0.0 if k == 1 else -spread / 2 + spread * idx / (k - 1)
            if along_o == (direction == "TB"):
                aim[(eid, end)] = (n["cx"] + off, n["cy"])
            else:
                aim[(eid, end)] = (n["cx"], n["cy"] + off)
    routes = {}
    for e in edges:
        pts = list(raw[e["id"]])
        s, d = nodes[e["src"]], nodes[e["dst"]]
        a_s, a_d = aim[(e["id"], "src")], aim[(e["id"], "dst")]
        nb1 = pts[1] if len(pts) > 2 else a_d
        nb2 = pts[-2] if len(pts) > 2 else a_s
        nb1 = _probe(direction, side_of[(e["id"], "src")], a_s, nb1)
        nb2 = _probe(direction, side_of[(e["id"], "dst")], a_d, nb2)
        p0 = geom.boundary_point(s["shape"], s["cx"], s["cy"], s["w"], s["h"], nb1, a_s)
        p1 = geom.boundary_point(d["shape"], d["cx"], d["cy"], d["w"], d["h"], nb2, a_d)
        mid = pts[1:-1]
        route = [p0, p1]
        if mid:
            route = geom.chaikin([p0] + mid + [p1], iterations=3)
            if _hits_nodes(route, nodes, e["src"], e["dst"]):
                route = [p0] + mid + [p1]  # smoothing cut a corner into a node: keep the polyline
        routes[e["id"]] = [(round(x, 2), round(y, 2)) for x, y in route]
    return routes


def _hits_nodes(route, nodes, src, dst):
    pts = geom.densify(route, 3.0)
    for nid, n in nodes.items():
        if nid != src and nid != dst and geom.points_in_box(pts, node_box(n, 5)).any():
            return True
    return False


def _probe(direction, side, aim, nb):
    """Ports on a layer-facing side sit straight above/below (TB) or beside (LR) the aim point,
    so a shallow edge never leaves through the node's flank."""
    if side not in ("up", "down"):
        return nb
    sgn = 1 if side == "down" else -1
    return (aim[0], aim[1] + sgn * 5000) if direction == "TB" else (aim[0] + sgn * 5000, aim[1])


def node_box(n, pad=0.0):
    return (n["cx"] - n["w"] / 2 - pad, n["cy"] - n["h"] / 2 - pad, n["cx"] + n["w"] / 2 + pad, n["cy"] + n["h"] / 2 + pad)


def label_size(text):
    return text_width(text, LABEL_PX, "bold") + 8, LABEL_PX * 1.17 + 6


def place_labels(lay, edges, only=None):
    """Put Yes/No labels on the first part of their edge, avoiding nodes, edges and other labels."""
    nodes = lay["nodes"]
    dense = {eid: geom.densify(ed["points"], 2.0) for eid, ed in lay["edges"].items()}
    placed = [ed["label_box"] for eid, ed in lay["edges"].items() if ed.get("label_box") and (only is None or eid not in only)]
    for e in edges:
        if not e["label"] or (only is not None and e["id"] not in only):
            continue
        ed = lay["edges"][e["id"]]
        w, h = label_size(e["label"])
        length = geom.polyline_length(ed["points"])
        ok_box = None
        for dist in (24, 32, 42, 54, 68, 18):
            if dist > length - ARROW_LEN - 10:
                continue
            (px, py), (dx, dy) = geom.point_at(ed["points"], dist)
            for off in (0.0, 14.0, -14.0):
                cx, cy = px - dy * off, py + dx * off
                box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                if not geom.box_inside(box, (2, 2, lay["W"] - 2, lay["H"] - 2)):
                    continue
                if any(geom.boxes_overlap(box, node_box(n, 3)) for n in nodes.values()):
                    continue
                if any(geom.boxes_overlap(box, b, 3) for b in placed):
                    continue
                if any(geom.points_in_box(pts, geom.inflate(box, 2)).any() for eid, pts in dense.items() if eid != e["id"]):
                    continue
                ok_box = box
                break
            if ok_box:
                break
        if ok_box is None:
            raise LayoutError(f"no room for label on {e['id']}")
        ed["label_box"] = tuple(round(v, 2) for v in ok_box)
        placed.append(ok_box)


def measure_crossings(lay, edges):
    nodes = lay["nodes"]
    ends = {e["id"]: (e["src"], e["dst"]) for e in edges}

    def excl(e1, e2):
        shared = set(ends[e1]) & set(ends[e2])
        return [node_box(nodes[n], 6) for n in sorted(shared)]

    c, _pts = geom.count_crossings({e["id"]: lay["edges"][e["id"]]["points"] for e in edges}, excl)
    return c


def route_free(lay, src, dst, avoid_edges=()):
    """Route a new edge src->dst on a fixed layout: straight, or with one bend. Returns points or None."""
    nodes = lay["nodes"]
    s, d = nodes[src], nodes[dst]
    others = {k: geom.densify(v["points"], 2.0) for k, v in lay["edges"].items() if k not in avoid_edges}
    labels = [v["label_box"] for k, v in lay["edges"].items() if v.get("label_box") and k not in avoid_edges]
    sc, dc = (s["cx"], s["cy"]), (d["cx"], d["cy"])
    vx, vy = dc[0] - sc[0], dc[1] - sc[1]
    L = math.hypot(vx, vy) or 1.0
    nx, ny = -vy / L, vx / L
    cands = [None]
    for k in (1, -1, 2, -2, 3, -3, 4, -4):
        cands.append(k * 45.0)
    for off in cands:
        if off is None:
            mid = []
        else:
            mid = [((sc[0] + dc[0]) / 2 + nx * off, (sc[1] + dc[1]) / 2 + ny * off)]
        nb1 = mid[0] if mid else dc
        nb2 = mid[0] if mid else sc
        p0 = geom.boundary_point(s["shape"], s["cx"], s["cy"], s["w"], s["h"], nb1, sc)
        p1 = geom.boundary_point(d["shape"], d["cx"], d["cy"], d["w"], d["h"], nb2, dc)
        pts = geom.chaikin([p0] + mid + [p1], 3) if mid else [p0, p1]
        pts = [(round(x, 2), round(y, 2)) for x, y in pts]
        if route_ok(lay, pts, src, dst, others, labels):
            return pts
    return None


def route_ok(lay, pts, src, dst, others, labels):
    dense = geom.densify(pts, 2.0)
    if not geom.points_in_box(dense, (2, 2, lay["W"] - 2, lay["H"] - 2)).all():
        return False
    for nid, n in lay["nodes"].items():
        if nid in (src, dst):
            continue
        if geom.points_in_box(dense, node_box(n, 6)).any():
            return False
    for b in labels:
        if geom.points_in_box(dense, geom.inflate(b, 2)).any():
            return False
    ends = [node_box(lay["nodes"][src], 14), node_box(lay["nodes"][dst], 14)]
    keep = ~(geom.points_in_box(dense, ends[0]) | geom.points_in_box(dense, ends[1]))
    core = dense[keep]
    if len(core) == 0:
        return True
    from scipy.spatial import cKDTree
    for k, op in others.items():
        tree = cKDTree(op)
        dist, _ = tree.query(core)
        close = dist < 3.0
        if _longest_run(close) * 2.0 > 12:
            return False
    return True


def _longest_run(mask):
    best = cur = 0
    for m in mask:
        cur = cur + 1 if m else 0
        best = max(best, cur)
    return best
