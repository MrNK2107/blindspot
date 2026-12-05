"""Validation gates G1-G6 and G8 (G7 blind control lives with the evaluator).

Each gate returns (ok: bool, reason: str).  Reasons are short and human readable; they go to
rejected.jsonl and the bad-task replay.
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image

from ..render import geom
from ..render.styles import STYLES, hex_rgb
from ..solve import independent, primary

GATE_ORDER = ("G1", "G2", "G3", "G4", "G5", "G6", "G8")


# ------------------------------------------------------------------ G1 / G2 / G3
def g1_truth(scene, qtype, params):
    a = primary.solve(scene, qtype, params)
    return (a is not None), ("solver answer" if a is not None else "question undefined on this graph")


def g2_independent(scene, qtype, params):
    a, b = primary.solve(scene, qtype, params), independent.solve(scene, qtype, params)
    return a == b, f"primary={a!r} independent={b!r}"


def g3_unique(scene, qtype, params):
    objs = scene.get("nodes") or scene.get("stations") or scene.get("rooms")
    labels = [o["label"] for o in objs]
    if len(set(l.lower() for l in labels)) != len(labels):
        return False, "duplicate labels in the diagram"
    if scene["family"] == "flowchart" and qtype in ("next_step", "loop_member", "case_trace"):
        m = primary.matches(scene, qtype, params)
        if len(m) != 1:
            return False, f"{len(m)} objects match the question (need exactly 1)"
    if scene["family"] == "floorplan" and qtype in ("adjacency", "direction"):
        m = primary.matches(scene, qtype, params)
        if len(m) != 1:
            return False, f"{len(m)} rooms match the question (need exactly 1)"
    if scene["family"] == "routemap" and qtype == "interchange":
        m = primary.matches(scene, qtype, params)
        if len(m) != 1:
            return False, f"{len(m)} stations connect the two lines (need exactly 1)"
    return True, "unique"


# ------------------------------------------------------------------ G4 render audit
def _in_shape(shape, box, x, y):
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return geom.inside_shape(shape, cx, cy, box[2] - box[0], box[3] - box[1], x, y)


def g4_flowchart(scene, rec):
    W, H = rec["size"]
    frame = (0, 0, W, H)
    if rec["font_px"] < 12 or rec["label_px"] < 12:
        return False, f"font {rec['font_px']}px < 12px"
    nodes = rec["nodes"]
    shapes = rec["shapes"]
    for nid, b in nodes.items():
        if not geom.box_inside(b, frame, -1):
            return False, f"node {nid} out of frame"
        tb = rec["node_text"][nid]
        corners = [(tb[0], tb[1]), (tb[2], tb[1]), (tb[0], tb[3]), (tb[2], tb[3])]
        if not all(_in_shape(shapes[nid], geom.inflate(b, -1), x, y) for x, y in corners):
            return False, f"text of {nid} spills out of its shape"
    ids = list(nodes)
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            if geom.boxes_overlap(nodes[ids[i]], nodes[ids[j]], 4):
                return False, f"nodes {ids[i]} and {ids[j]} overlap"
    ends = {e["id"]: (e["src"], e["dst"]) for e in scene["edges"]}
    dense = {eid: geom.densify(ed["points"], 2.0) for eid, ed in rec["edges"].items()}
    arrows = {eid: ed["arrow"] for eid, ed in rec["edges"].items()}
    for eid, pts in dense.items():
        if not geom.points_in_box(pts, frame).all():
            return False, f"edge {eid} leaves the frame"
        for nid, b in nodes.items():
            if nid in ends[eid]:
                continue
            if geom.points_in_box(pts, geom.inflate(b, 2)).any():
                return False, f"edge {eid} passes through node {nid}"
        a = arrows[eid]
        for nid, b in nodes.items():
            if nid != ends[eid][1] and geom.boxes_overlap(geom.inflate(a, -2), b):
                return False, f"arrowhead of {eid} hidden under {nid}"
    aids = list(arrows)
    for i in range(len(aids)):
        for j in range(i + 1, len(aids)):
            if geom.boxes_overlap(geom.inflate(arrows[aids[i]], -2), geom.inflate(arrows[aids[j]], -2)):
                return False, f"arrowheads of {aids[i]} and {aids[j]} overlap"
    labels = {eid: ed["label"] for eid, ed in rec["edges"].items() if ed.get("label")}
    for eid, lb in labels.items():
        if not geom.box_inside(lb, frame):
            return False, f"label of {eid} out of frame"
        tb = rec["edges"][eid].get("label_text")
        if tb and not geom.box_inside(tb, lb, 2):
            return False, f"label text of {eid} outside its box"
        for nid, b in nodes.items():
            if geom.boxes_overlap(lb, b, 1):
                return False, f"label of {eid} overlaps node {nid}"
        for oid, ob in labels.items():
            if oid != eid and geom.boxes_overlap(lb, ob, 1):
                return False, f"labels of {eid} and {oid} overlap"
        for oid, pts in dense.items():
            if oid != eid and geom.points_in_box(pts, geom.inflate(lb, 1)).any():
                return False, f"edge {oid} crosses the label of {eid}"
    # near-collinear overlapping edges (two arrows drawn on top of each other)
    from scipy.spatial import cKDTree
    eids = list(dense)
    trees = {eid: cKDTree(dense[eid]) for eid in eids}
    for i in range(len(eids)):
        for j in range(i + 1, len(eids)):
            a, b = eids[i], eids[j]
            shared = set(ends[a]) & set(ends[b])
            pa = dense[a]
            if shared:
                keep = np.ones(len(pa), bool)
                for nid in shared:
                    keep &= ~geom.points_in_box(pa, geom.inflate(nodes[nid], 16))
                pa = pa[keep]
            if len(pa) == 0:
                continue
            d, _ = trees[b].query(pa)
            run = best = 0
            for close in d < 2.5:
                run = run + 1 if close else 0
                best = max(best, run)
            if best * 2.0 > 14:
                return False, f"edges {a} and {b} run on top of each other"
    return True, "render audit passed"


# ------------------------------------------------------------------ G5 pixel re-derivation
def _components(img, rgb, tol, min_area):
    """Connected components (4-connectivity) of pixels within `tol` of a colour; area >= min_area."""
    from skimage.measure import label
    mask = np.all(np.abs(img[:, :, :3].astype(np.int16) - np.array(rgb, dtype=np.int16)) <= tol, axis=2)
    lab = label(mask, connectivity=1)
    areas = np.bincount(lab.ravel())[1:]
    return [i + 1 for i, a in enumerate(areas) if a >= min_area]


def g5_flowchart(scene, png_bytes, style):
    img = np.asarray(Image.open(io.BytesIO(png_bytes)).convert("RGB"))
    st = STYLES[style]
    groups = {}
    for n in scene["nodes"]:
        groups.setdefault(st["fill"][n["kind"]], []).append(n["id"])
    for fill, ids in sorted(groups.items()):
        comps = _components(img, hex_rgb(fill), 10, 150)
        if len(comps) != len(ids):
            return False, f"pixels show {len(comps)} shapes of colour {fill}, graph has {len(ids)}"
    return True, f"pixel shape count = {len(scene['nodes'])}"


# ------------------------------------------------------------------ G6 twin validity
def diff_bbox(png_a, png_b):
    a = np.asarray(Image.open(io.BytesIO(png_a)).convert("RGB")).astype(int)
    b = np.asarray(Image.open(io.BytesIO(png_b)).convert("RGB")).astype(int)
    if a.shape != b.shape:
        return "shape"
    d = np.any(a != b, axis=2)
    if not d.any():
        return None
    ys, xs = np.nonzero(d)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def g6_twin(a0, a1, png_a, png_b, edited_box, margin=4):
    if a0 == a1:
        return False, "answer does not change"
    db = diff_bbox(png_a, png_b)
    if db == "shape":
        return False, "twin image has a different size"
    if db is None:
        return False, "twin image is pixel-identical"
    if edited_box is None or not geom.box_inside(db, geom.inflate(edited_box, margin)):
        return False, f"pixel diff {db} outside edited region {edited_box}"
    return True, f"diff {db} within edited region"


def fc_edited_box(edit, rec_a, rec_b):
    boxes = []
    if edit["op"] == "swap_branch_labels":
        for rec in (rec_a, rec_b):
            for eid, ed in rec["edges"].items():
                if ed.get("label") and rec["edge_src"][eid] == edit["node"]:
                    boxes.append(ed["label"])
        return geom.box_union(*boxes)
    eid = edit["edge"]
    for rec in (rec_a, rec_b):
        ed = rec["edges"].get(eid)
        if ed:
            boxes += [ed["line"], ed["arrow"]] + ([ed["label"]] if ed.get("label") else [])
    return geom.box_union(*boxes)


# ------------------------------------------------------------------ route maps
def g4_routemap(scene, rec):
    W, H = rec["size"]
    frame = (0, 0, W, H)
    if rec["font_px"] < 12:
        return False, f"font {rec['font_px']}px < 12px"
    st, lb = rec["stations"], rec["labels"]
    for sid, b in st.items():
        if not geom.box_inside(b, frame):
            return False, f"station {sid} out of frame"
    ids = list(st)
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            if geom.boxes_overlap(st[ids[i]], st[ids[j]], 2):
                return False, f"stations {ids[i]} and {ids[j]} overlap"
    for s in scene["stations"]:
        if s["id"] not in lb:
            return False, f"station {s['id']} has no label"
    dense = np.vstack([geom.densify(p, 2.0) for p in rec["paths"].values()])
    members = {}
    for ln in scene["lines"]:
        for s in ln["stops"]:
            members.setdefault(s, set()).add(ln["name"])
    for name, path in rec["paths"].items():
        pts = geom.densify(path, 2.0)
        for sid, b in st.items():
            if name in members.get(sid, ()):
                continue
            if geom.points_in_box(pts, geom.inflate(b, 2)).any():
                return False, f"{name} line passes over station {sid} without stopping"
    lids = list(lb)
    for k, sid in enumerate(lids):
        b = lb[sid]
        if not geom.box_inside(b, frame):
            return False, f"label of {sid} out of frame"
        tb = rec["label_text"].get(sid)
        if tb and not geom.box_inside(tb, b, 3):
            return False, f"label text of {sid} outside its box"
        for oid in lids[k + 1:]:
            if geom.boxes_overlap(b, lb[oid], 1):
                return False, f"labels of {sid} and {oid} overlap"
        for oid, sb in st.items():
            if geom.boxes_overlap(b, sb, 0):
                return False, f"label of {sid} covers station {oid}"
        if geom.points_in_box(dense, geom.inflate(b, 3.5)).any():
            return False, f"a line crosses the label of {sid}"
        for name, lg in rec["legend"].items():
            if geom.boxes_overlap(b, lg, 2):
                return False, f"label of {sid} overlaps the legend"
    return True, "render audit passed"


def g5_routemap(scene, png_bytes, style, rec):
    """Count station discs from pixels and attribute each to a line colour (or interchange ring)."""
    from skimage.measure import label as cc_label, regionprops
    img = np.asarray(Image.open(io.BytesIO(png_bytes)).convert("RGB")).astype(np.int16)
    st = STYLES[style]
    fill = np.array(hex_rgb(st["station_fill"]), dtype=np.int16)
    mask = np.all(np.abs(img - fill) <= 14, axis=2)
    lab = cc_label(mask, connectivity=1)
    cols = {name: np.array(hex_rgb(c)) for name, c in rec["line_colors"].items()}
    cols["__inter__"] = np.array(hex_rgb(st["station_edge"]))
    counts = {k: 0 for k in cols}
    Hh, Ww = mask.shape
    for r in regionprops(lab):
        if not (40 <= r.area <= 600):
            continue
        y0, x0, y1, x1 = r.bbox
        if (y1 - y0) > 2.2 * (x1 - x0) or (x1 - x0) > 2.2 * (y1 - y0):
            continue
        cy, cx = r.centroid
        rad = np.sqrt(r.area / np.pi) + 1.6
        votes = {}
        for a in np.linspace(0, 2 * np.pi, 24, endpoint=False):
            px, py = int(round(cx + rad * np.cos(a))), int(round(cy + rad * np.sin(a)))
            if not (0 <= px < Ww and 0 <= py < Hh):
                continue
            c = img[py, px]
            best, bd = None, 1e9
            for k, v in cols.items():
                d = float(np.abs(c - v).max())
                if d < bd:
                    best, bd = k, d
            if bd <= 60:
                votes[best] = votes.get(best, 0) + 1
        if not votes:
            continue
        k, v = max(votes.items(), key=lambda kv: kv[1])
        if v >= 14:
            counts[k] += 1
    on = {}
    for ln in scene["lines"]:
        for s in ln["stops"]:
            on.setdefault(s, []).append(ln["name"])
    expect = {k: 0 for k in cols}
    for s, names in on.items():
        expect["__inter__" if len(names) > 1 else names[0]] += 1
    if counts != expect:
        diff = {k: (counts[k], expect[k]) for k in expect if counts[k] != expect[k]}
        return False, f"pixel station counts differ (seen, expected): {diff}"
    return True, f"pixel station counts match on {len(scene['lines'])} lines"


def rm_edited_box(edit, rec_a, rec_b):
    boxes = []
    for sid in (edit.get("station"), edit.get("other")):
        if sid is None:
            continue
        for rec in (rec_a, rec_b):
            for k in ("stations", "labels", "label_text"):
                if sid in rec[k]:
                    boxes.append(rec[k][sid])
    return geom.box_union(*boxes)


# ------------------------------------------------------------------ floor plans
def g4_floorplan(scene, rec):
    W, H = rec["size"]
    frame = (0, 0, W, H)
    if rec["font_px"] < 12:
        return False, f"font {rec['font_px']}px < 12px"
    if not geom.box_inside(rec["compass"], frame):
        return False, "north arrow out of frame"
    for rid, b in rec["rooms"].items():
        if geom.boxes_overlap(b, rec["compass"], 0):
            return False, "north arrow overlaps the plan"
        tb = rec["labels"][rid]
        if not geom.box_inside(tb, geom.inflate(b, -WALL_CLEAR), 0):
            return False, f"label of {rid} does not fit inside the room"
        for did, db in rec["doors"].items():
            if geom.boxes_overlap(tb, db, 2):
                return False, f"label of {rid} overlaps door {did}"
    dids = list(rec["doors"])
    for i in range(len(dids)):
        for j in range(i + 1, len(dids)):
            if geom.boxes_overlap(geom.inflate(rec["doors"][dids[i]], -3), geom.inflate(rec["doors"][dids[j]], -3)):
                return False, f"doors {dids[i]} and {dids[j]} overlap"
    return True, "render audit passed"


WALL_CLEAR = 4


def g5_floorplan(scene, png_bytes, style, rec, check_compass=True):
    """Door gaps re-derived from wall pixels; north arrow direction re-derived from the arrow's ink."""
    from ..render import floorplan as FP
    from ..scenes.floorplan import shared_walls
    img = np.asarray(Image.open(io.BytesIO(png_bytes)).convert("RGB")).astype(np.int16)
    st = STYLES[style]
    wall = np.array(hex_rgb(st["text"]), dtype=np.int16)
    rooms = [[r["r0"], r["c0"], r["r1"], r["c1"]] for r in scene["rooms"]]
    doors = {tuple(map(tuple, d["seg"])) for d in scene["doors"]}
    seen_doors = 0
    for (_i, _j), segs in shared_walls(rooms).items():
        for s in segs:
            (x0, y0), (x1, y1) = FP.to_px(scene, *s[0]), FP.to_px(scene, *s[1])
            n = 24
            ink = 0
            seg_len = float(np.hypot(x1 - x0, y1 - y0))
            half = (FP.DOOR_W / 2 - 5) / seg_len
            tc = FP.door_t(abs(x0 - x1) < 1e-6)
            for t in np.linspace(tc - half, tc + half, n):
                x, y = int(round(x0 + (x1 - x0) * t)), int(round(y0 + (y1 - y0) * t))
                if np.abs(img[y, x] - wall).max() <= 80:
                    ink += 1
            gap = ink < n * 0.3
            if gap != (s in doors):
                return False, f"wall {s}: pixels show {'a gap' if gap else 'solid wall'}, graph says {'door' if s in doors else 'no door'}"
            seen_doors += gap
    if seen_doors != len(scene["doors"]):
        return False, f"pixels show {seen_doors} doors, graph has {len(scene['doors'])}"
    if check_compass:
        cx, cy, cr = FP.COMPASS
        ys, xs = np.mgrid[int(cy - cr):int(cy + cr) + 1, int(cx - cr):int(cx + cr) + 1]
        inside = (xs - cx) ** 2 + (ys - cy) ** 2 <= (cr - 3) ** 2
        patch = img[int(cy - cr):int(cy + cr) + 1, int(cx - cr):int(cx + cr) + 1]
        ink = np.all(np.abs(patch - wall) <= 60, axis=2) & inside
        if ink.sum() < 20:
            return False, "north arrow not visible"
        mx, my = xs[ink].mean() - cx, ys[ink].mean() - cy
        ang = (np.degrees(np.arctan2(mx, -my)) + 360) % 360
        seen = int(round(ang / 90.0)) % 4 * 90
        if seen != scene["north"]:
            return False, f"arrow pixels point to {seen} deg, scene says {scene['north']}"
    return True, f"{seen_doors} door gaps and the north arrow match the plan"


def fp_edited_box(edit, rec_a, rec_b):
    boxes = []
    for rec in (rec_a, rec_b):
        if edit["op"] == "rotate_north":
            boxes.append(rec["compass"])
        elif edit["op"] in ("remove_door", "add_door"):
            if edit.get("door") in rec["doors"]:
                boxes.append(rec["doors"][edit["door"]])
        elif edit["op"] == "swap_room_labels":
            for rid in (edit["a"], edit["b"]):
                boxes.append(rec["labels"][rid])
    if edit["op"] in ("remove_door", "add_door"):
        # the wall piece that opens or closes
        boxes.append(tuple(edit["gap_box"]))
    return geom.box_union(*boxes)
