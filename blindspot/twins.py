"""Counterfactual twins: one minimal edit that changes the answer, re-rendered on the same layout."""
from __future__ import annotations

import copy

from .render import layout as L
from .solve import primary


# ---------------------------------------------------------------- flowchart edits
def fc_edits(scene, rng, max_retarget=4, lay=None):
    edits = []
    ids = [n["id"] for n in scene["nodes"]]
    kind = {n["id"]: n["kind"] for n in scene["nodes"]}
    pairs = {(e["src"], e["dst"]) for e in scene["edges"]}
    for e in scene["edges"]:
        if not e["label"] and (e["dst"], e["src"]) not in pairs and kind[e["dst"]] != "end" and kind[e["src"]] != "start":
            edits.append({"op": "reverse_edge", "edge": e["id"]})
        edits.append({"op": "delete_edge", "edge": e["id"]})
        targets = [n for n in ids if n not in (e["src"], e["dst"]) and kind[n] != "start"
                   and (e["src"], n) not in pairs and (n, e["src"]) not in pairs]
        rng.shuffle(targets)
        if lay is not None:  # nearby targets keep the edit local and routable
            sn = lay["nodes"][e["src"]]
            targets.sort(key=lambda t: (lay["nodes"][t]["cx"] - sn["cx"]) ** 2 + (lay["nodes"][t]["cy"] - sn["cy"]) ** 2)
        for t in targets[:max_retarget]:
            edits.append({"op": "retarget_edge", "edge": e["id"], "dst": t})
    for n in scene["nodes"]:
        if n["kind"] == "decision":
            edits.append({"op": "swap_branch_labels", "node": n["id"]})
    rng.shuffle(edits)
    return edits


def edit_str(edit):
    if edit["op"] == "retarget_edge":
        return f"retarget_edge({edit['edge']}->{edit['dst']})"
    if edit["op"] == "swap_branch_labels":
        return f"swap_branch_labels({edit['node']})"
    if edit["op"] in ("move_station", "remove_station", "remove_interchange"):
        return f"{edit['op']}({edit.get('station')},{edit.get('line', '')})".replace(",)", ")")
    return f"{edit['op']}({edit['edge']})"


def fc_apply(scene, edit):
    s = dict(scene)
    s["edges"] = [dict(e) for e in scene["edges"]]
    if edit["op"] == "swap_branch_labels":
        outs = [e for e in s["edges"] if e["src"] == edit["node"] and e["label"]]
        if len(outs) != 2:
            return None
        outs[0]["label"], outs[1]["label"] = outs[1]["label"], outs[0]["label"]
        return s
    e = next(e for e in s["edges"] if e["id"] == edit["edge"])
    if edit["op"] == "reverse_edge":
        e["src"], e["dst"] = e["dst"], e["src"]
    elif edit["op"] == "delete_edge":
        s["edges"] = [x for x in s["edges"] if x["id"] != edit["edge"]]
    elif edit["op"] == "retarget_edge":
        e["dst"] = edit["dst"]
    # no isolated nodes
    deg = {n["id"]: 0 for n in s["nodes"]}
    for x in s["edges"]:
        deg[x["src"]] += 1
        deg[x["dst"]] += 1
    if any(v == 0 for v in deg.values()):
        return None
    return s


def fc_edited_edges(edit):
    return [] if edit["op"] == "swap_branch_labels" else [edit["edge"]]


def fc_twin_layout(lay, base_scene, twin_scene, edit):
    """Same node positions; only the edited edge changes. Returns layout or None."""
    t = copy.deepcopy(lay)
    if edit["op"] == "swap_branch_labels":
        outs = [e for e in twin_scene["edges"] if e["src"] == edit["node"] and e["label"]]
        for e in outs:
            ed = t["edges"][e["id"]]
            b = ed["label_box"]
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            w, h = L.label_size(e["label"])
            ed["label"] = e["label"]
            ed["label_box"] = (round(cx - w / 2, 2), round(cy - h / 2, 2), round(cx + w / 2, 2), round(cy + h / 2, 2))
        return t
    eid = edit["edge"]
    if edit["op"] == "delete_edge":
        del t["edges"][eid]
        return t
    e = next(x for x in twin_scene["edges"] if x["id"] == eid)
    if edit["op"] == "reverse_edge":
        t["edges"][eid]["points"] = list(reversed(t["edges"][eid]["points"]))
        return t
    if edit["op"] == "retarget_edge":
        old = t["edges"].pop(eid)
        pts = L.route_free(t, e["src"], e["dst"])
        if pts is None:
            return None
        t["edges"][eid] = {"points": pts, "label": e["label"], "label_box": None}
        if e["label"]:
            try:
                L.place_labels(t, [e], only={eid})
            except L.LayoutError:
                return None
        # keep dict order identical to the base so drawing order is unchanged
        order = list(lay["edges"])
        t["edges"] = {k: t["edges"][k] for k in order if k in t["edges"]}
        _ = old
        return t
    return None


def fc_candidates(scene, qtype, params_list, rng, limit=12, lay=None):
    """Yield (params, answer, twin_scene, twin_answer, edit) with answer != twin_answer."""
    found = 0
    edits = fc_edits(scene, rng, lay=lay)
    for p in params_list:
        a0 = primary.solve(scene, qtype, p)
        if a0 is None:
            continue
        for ed in edits:
            tw = fc_apply(scene, ed)
            if tw is None:
                continue
            a1 = primary.solve(tw, qtype, p)
            if a1 is None or a1 == a0:
                continue
            yield p, a0, tw, a1, ed
            found += 1
            if found >= limit:
                return


def loop_candidates(scene, rng, limit=12, lay=None):
    """loop_member: choose the edit first, then options with exactly one cycle member per twin."""
    kind = {n["id"]: n["kind"] for n in scene["nodes"]}
    cand_nodes = [n["id"] for n in scene["nodes"] if kind[n["id"]] in ("step", "decision")]

    def cyc(s):
        return set(primary.matches(s, "loop_member", {"options": cand_nodes}))

    c0 = cyc(scene)
    if not c0:
        return
    found = 0
    for ed in fc_edits(scene, rng, lay=lay):
        if ed["op"] == "swap_branch_labels":
            continue
        tw = fc_apply(scene, ed)
        if tw is None:
            continue
        c1 = cyc(tw)
        A, B = sorted(c0 - c1), sorted(c1 - c0)
        rest = sorted(set(cand_nodes) - c0 - c1)
        if not A or not B or len(rest) < 2:
            continue
        opts = [rng.choice(A), rng.choice(B)] + rng.sample(rest, 2)
        rng.shuffle(opts)
        p = {"options": opts}
        a0, a1 = primary.solve(scene, "loop_member", p), primary.solve(tw, "loop_member", p)
        if a0 is None or a1 is None or a0 == a1:
            continue
        yield p, a0, tw, a1, ed
        found += 1
        if found >= limit:
            return


def trace_facts(scene, rng):
    """One answer per decision; loop decisions take their forward branch so the walk ends."""
    facts = {}
    for n in scene["nodes"]:
        if n["kind"] != "decision":
            continue
        outs = [e for e in scene["edges"] if e["src"] == n["id"] and e["label"]]
        fwd = [e["label"] for e in outs if not e["back"]]
        facts[n["id"]] = fwd[0] if len(fwd) == 1 else rng.choice(["Yes", "No"])
    return facts


def trace_candidates(scene, rng, limit=12, lay=None, min_decisions=2, tries=6):
    """case_trace: a case (one answer per decision) walks the chart; the edit moves its route.
    Options hold one step only on the base route, one only on the twin route, and 1-2 on neither."""
    kind = {n["id"]: n["kind"] for n in scene["nodes"]}
    decs = [i for i, k in kind.items() if k == "decision"]
    need = min(min_decisions, len(decs))
    found = 0
    for _ in range(tries):
        facts = trace_facts(scene, rng)
        r0 = primary.fc_route(scene, facts)
        if r0 is None or sum(1 for u in r0 if kind[u] == "decision") < need:
            continue
        order = list(decs)
        rng.shuffle(order)
        edits = fc_edits(scene, rng, lay=lay)
        # a re-labelled branch on the route is the most natural process change: try those first
        edits.sort(key=lambda e: not (e["op"] == "swap_branch_labels" and e["node"] in r0))
        for ed in edits:
            tw = fc_apply(scene, ed)
            if tw is None:
                continue
            r1 = primary.fc_route(tw, facts)
            if r1 is None:
                continue
            A = sorted(u for u in set(r0) - set(r1) if kind[u] == "step")
            B = sorted(u for u in set(r1) - set(r0) if kind[u] == "step")
            rest = sorted(u for u in kind if kind[u] == "step" and u not in r0 and u not in r1)
            if not A or not B or not rest:
                continue
            opts = [rng.choice(A), rng.choice(B)] + rng.sample(rest, min(2, len(rest)))
            rng.shuffle(opts)
            p = {"facts": facts, "fact_order": order, "options": opts}
            a0, a1 = primary.solve(scene, "case_trace", p), primary.solve(tw, "case_trace", p)
            if a0 is None or a1 is None or a0 == a1:
                continue
            yield p, a0, tw, a1, ed
            found += 1
            if found >= limit:
                return
        if found:
            return


# ---------------------------------------------------------------- route-map edits
def rm_edits(scene, rng, protect=(), max_swaps=60):
    """remove_station(s): drop a plain interior station (dot + name vanish, line unchanged).
    move_station(a<->b): the names of two stations trade places (one station moves)."""
    on = {}
    interior = set()
    for ln in scene["lines"]:
        for i, s in enumerate(ln["stops"]):
            on.setdefault(s, []).append(ln["name"])
            if 0 < i < len(ln["stops"]) - 1:
                interior.add(s)
    edits = [{"op": "remove_station", "station": s} for s in sorted(interior)
             if len(on[s]) == 1 and s not in protect]
    ids = [s["id"] for s in scene["stations"]]
    pairs = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]]
    rng.shuffle(pairs)
    edits += [{"op": "move_station", "station": a, "other": b} for a, b in pairs[:max_swaps]]
    rng.shuffle(edits)
    return edits


def rm_edit_str(edit):
    if edit["op"] == "move_station":
        return f"move_station({edit['station']}<->{edit['other']})"
    return f"remove_station({edit['station']})"


def rm_apply(scene, edit):
    s = dict(scene)
    s["stations"] = [dict(x) for x in scene["stations"]]
    s["lines"] = [dict(ln, stops=list(ln["stops"])) for ln in scene["lines"]]
    if edit["op"] == "remove_station":
        sid = edit["station"]
        s["stations"] = [x for x in s["stations"] if x["id"] != sid]
        for ln in s["lines"]:
            ln["stops"] = [x for x in ln["stops"] if x != sid]
            if len(ln["stops"]) < 3:
                return None
        return s
    a = next(x for x in s["stations"] if x["id"] == edit["station"])
    b = next(x for x in s["stations"] if x["id"] == edit["other"])
    a["label"], b["label"] = b["label"], a["label"]
    return s


def rm_translate(p, base, twin):
    """Question params name stations by label; map them to the twin's station ids."""
    lab = {s["id"]: s["label"] for s in base["stations"]}
    by_label = {s["label"]: s["id"] for s in twin["stations"]}
    out = dict(p)
    for k in ("src", "dst", "station"):
        if k in out:
            if lab[out[k]] not in by_label:
                return None
            out[k] = by_label[lab[out[k]]]
    return out


def rm_candidates(scene, qtype, params_list, rng, limit=12):
    from .questions.routemap import referenced
    found = 0
    for p in params_list:
        a0 = primary.solve(scene, qtype, p)
        if a0 is None:
            continue
        for ed in rm_edits(scene, rng, protect=referenced(p)):
            tw = rm_apply(scene, ed)
            if tw is None:
                continue
            tp = rm_translate(p, scene, tw)
            if tp is None:
                continue
            if qtype == "stops_between" and not (tp["src"] in next(l for l in tw["lines"] if l["name"] == p["line"])["stops"]):
                continue
            a1 = primary.solve(tw, qtype, tp)
            if a1 is None or a1 == a0:
                continue
            yield p, a0, tw, a1, ed, tp
            found += 1
            if found >= limit:
                return


# ---------------------------------------------------------------- floor-plan edits
def fp_edits(scene, rng, max_add=12, max_swap=20):
    from .scenes.floorplan import free_walls
    edits = []
    for d in scene["doors"]:
        edits.append({"op": "remove_door", "door": d["id"]})
    adds = free_walls(scene)
    rng.shuffle(adds)
    for k, (a, b, seg) in enumerate(adds[:max_add]):
        edits.append({"op": "add_door", "door": f"d{len(scene['doors']) + k}", "a": a, "b": b, "seg": seg})
    for n in (0, 90, 180, 270):
        if n != scene["north"]:
            edits.append({"op": "rotate_north", "north": n, "old": scene["north"]})
    ids = [r["id"] for r in scene["rooms"]]
    pairs = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]]
    rng.shuffle(pairs)
    for a, b in pairs[:max_swap]:
        edits.append({"op": "swap_room_labels", "a": a, "b": b})
    rng.shuffle(edits)
    return edits


def fp_edit_str(e):
    if e["op"] == "rotate_north":
        return f"rotate_north({e['old']}->{e['north']})"
    if e["op"] == "swap_room_labels":
        return f"swap_room_labels({e['a']}<->{e['b']})"
    if e["op"] == "add_door":
        return f"add_door({e['a']}-{e['b']})"
    return f"remove_door({e['door']})"


def fp_apply(scene, e):
    s = dict(scene)
    s["rooms"] = [dict(r) for r in scene["rooms"]]
    s["doors"] = [dict(d) for d in scene["doors"]]
    if e["op"] == "rotate_north":
        s["north"] = e["north"]
    elif e["op"] == "swap_room_labels":
        a = next(r for r in s["rooms"] if r["id"] == e["a"])
        b = next(r for r in s["rooms"] if r["id"] == e["b"])
        a["label"], b["label"] = b["label"], a["label"]
    elif e["op"] == "remove_door":
        s["doors"] = [d for d in s["doors"] if d["id"] != e["door"]]
        import networkx as nx
        if not nx.is_connected(primary.fp_door_graph(s)):
            return None   # every room must stay reachable
    elif e["op"] == "add_door":
        s["doors"].append({"id": e["door"], "a": e["a"], "b": e["b"], "seg": e["seg"]})
    return s


def fp_translate(p, base, twin):
    """Questions name rooms by label: map them to the twin's room ids."""
    lab = {r["id"]: r["label"] for r in base["rooms"]}
    by = {r["label"]: r["id"] for r in twin["rooms"]}
    return {k: (by[lab[v]] if k in ("src", "dst", "a", "b", "room") else v) for k, v in p.items()}


def fp_candidates(scene, qtype, params_list, rng, limit=12):
    found = 0
    for p in params_list:
        a0 = primary.solve(scene, qtype, p)
        if a0 is None:
            continue
        edits = fp_edits(scene, rng)
        # the most natural minimal edit per question comes first (doors for paths, the arrow for
        # directions); label moves are the fallback
        pref = {"door_path": ("remove_door", "add_door"), "direction": ("rotate_north",),
                "adjacency": ("swap_room_labels",)}.get(qtype, ())
        edits.sort(key=lambda e: e["op"] not in pref)
        for ed in edits:
            tw = fp_apply(scene, ed)
            if tw is None:
                continue
            tp = fp_translate(p, scene, tw)
            a1 = primary.solve(tw, qtype, tp)
            if a1 is None or a1 == a0:
                continue
            yield p, a0, tw, a1, ed, tp
            found += 1
            if found >= limit:
                return
