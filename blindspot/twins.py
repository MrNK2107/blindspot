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
