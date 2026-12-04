"""Route-map layout (grid -> pixels, label placement, legend) and deterministic renderer."""
from __future__ import annotations

import copy
import math
import random

import numpy as np
from matplotlib.patches import Circle, FancyBboxPatch, Rectangle

from . import geom
from .draw import finish, new_canvas, text_bbox
from .styles import STYLES
from .text import px_to_pt, text_width

W, H = 1024, 1024
MAP_TOP, MAP_BOTTOM = 56, 900        # legend strip below
MAP_LEFT, MAP_RIGHT = 70, 954
FONT_PX = 13.0
R_STATION, R_INTER = 6.5, 10.0
LINE_W = 7.0
SIDES = ("N", "S", "E", "W", "NE", "NW", "SE", "SW")


class RMLayoutError(Exception):
    pass


def catmull_rom(pts, samples=10):
    P = [np.array(p, float) for p in pts]
    if len(P) < 3:
        return [tuple(p) for p in P]
    P = [2 * P[0] - P[1]] + P + [2 * P[-1] - P[-2]]
    out = []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for k in range(samples):
            t = k / samples
            t2, t3 = t * t, t * t * t
            q = 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
            out.append((float(q[0]), float(q[1])))
    out.append(tuple(P[-2]))
    return out


def station_xy(scene):
    G = scene["grid"]
    ux = (MAP_RIGHT - MAP_LEFT) / (G - 1)
    uy = (MAP_BOTTOM - MAP_TOP) / (G - 1)
    gxs = [s["gx"] for s in scene["stations"]]
    gys = [s["gy"] for s in scene["stations"]]
    # centre the network on the map area (whole grid units keep the octilinear look)
    ox = ((G - 1) - (max(gxs) + min(gxs))) // 2
    oy = ((G - 1) - (max(gys) + min(gys))) // 2
    return {s["id"]: (round(MAP_LEFT + (s["gx"] + ox) * ux, 2), round(MAP_TOP + (s["gy"] + oy) * uy, 2))
            for s in scene["stations"]}


def line_paths(scene, xy):
    out = {}
    for ln in scene["lines"]:
        pts = [xy[s] for s in ln["stops"]]
        if scene["shape"] == "curved":
            pts = catmull_rom(pts)
        out[ln["name"]] = [(round(x, 2), round(y, 2)) for x, y in pts]
    return out


def label_box(anchor, side, text, gap=13.0):
    w = text_width(text, FONT_PX) + 4
    h = FONT_PX * 1.25
    x, y = anchor
    dx, dy = {"N": (0, -1), "S": (0, 1), "E": (1, 0), "W": (-1, 0),
              "NE": (0.75, -0.75), "NW": (-0.75, -0.75), "SE": (0.75, 0.75), "SW": (-0.75, 0.75)}[side]
    cx = x + dx * (gap + (w / 2 if dx else 0))
    cy = y + dy * (gap + h / 2)
    if dx and dy:
        cx = x + dx * gap + (w / 2 if dx > 0 else -w / 2)
        cy = y + dy * gap + (h / 2 if dy > 0 else -h / 2)
    return (round(cx - w / 2, 2), round(cy - h / 2, 2), round(cx + w / 2, 2), round(cy + h / 2, 2))


def _place(order, xy, pref, labels, st_boxes, allpts, rr=None):
    placed = {}
    for s in order:
        rest = [c for c in SIDES if c not in pref[s]]
        if rr is not None:
            rr.shuffle(rest)
        cands = [(side, g) for g in (13.0, 21.0) for side in pref[s] + rest]
        ok = None
        for side, gap in cands:
            b = label_box(xy[s], side, labels[s], gap)
            if not geom.box_inside(b, (4, 4, W - 4, MAP_BOTTOM + 30)):
                continue
            if any(geom.boxes_overlap(b, ob[1], 2) for ob in placed.values()):
                continue
            if any(geom.boxes_overlap(b, sb, 1) for sb in st_boxes.values()):
                continue
            if geom.points_in_box(allpts, geom.inflate(b, LINE_W / 2 + 1)).any():
                continue
            ok = (side, b, gap)
            break
        if ok is None:
            return None
        placed[s] = ok
    return placed


def build(scene):
    """Pixel layout: station positions, line paths, label boxes, legend. Raises RMLayoutError."""
    xy = station_xy(scene)
    paths = line_paths(scene, xy)
    lines_of = {}
    for ln in scene["lines"]:
        for s in ln["stops"]:
            lines_of.setdefault(s, []).append(ln["name"])
    radius = {s: (R_INTER if len(lines_of[s]) > 1 else R_STATION) for s in xy}
    dense = {k: geom.densify(v, 2.0) for k, v in paths.items()}
    allpts = np.vstack(list(dense.values()))
    st_boxes = {s: (x - radius[s] - 2, y - radius[s] - 2, x + radius[s] + 2, y + radius[s] + 2) for s, (x, y) in xy.items()}
    labels = {s["id"]: s["label"] for s in scene["stations"]}
    # preferred sides depend on local line direction; alternate along each line
    pref = {}
    for ln in scene["lines"]:
        st = ln["stops"]
        for i, s in enumerate(st):
            a = xy[st[max(i - 1, 0)]]
            b = xy[st[min(i + 1, len(st) - 1)]]
            dx, dy = b[0] - a[0], b[1] - a[1]
            ang = math.degrees(math.atan2(dy, dx)) % 180
            if ang < 22.5 or ang >= 157.5:
                sides = ["N", "S"]
            elif 67.5 <= ang < 112.5:
                sides = ["E", "W"]
            elif ang < 67.5:
                sides = ["NE", "SW"]
            else:
                sides = ["NW", "SE"]
            if i % 2:
                sides = sides[::-1]
            pref.setdefault(s, sides)
    base_order = sorted(xy, key=lambda s: (-len(lines_of[s]), xy[s][1], xy[s][0]))
    placed = None
    for attempt in range(8):
        rr = random.Random(attempt) if attempt else None
        order = list(base_order)
        if rr:
            rr.shuffle(order)
        placed = _place(order, xy, pref, labels, st_boxes, allpts, rr)
        if placed is not None:
            break
    if placed is None:
        raise RMLayoutError("no room for station labels")
    legend = {}
    x, y = 70.0, 968.0
    for ln in scene["lines"]:
        text = f"{ln['name']} line"
        tw = text_width(text, FONT_PX)
        legend[ln["name"]] = {"swatch": (x, y - 4, x + 34, y + 4), "text_at": (x + 42, y), "w": tw}
        x += 42 + tw + 34
    if x > W - 20:
        raise RMLayoutError("legend too wide")
    return {"W": W, "H": H, "font_px": FONT_PX, "xy": xy, "paths": paths, "radius": radius,
            "lines_of": lines_of,
            "labels": {s: {"side": v[0], "box": v[1], "gap": v[2]} for s, v in placed.items()},
            "legend": legend}


def relabel(lay, scene, ids):
    """Recompute label boxes for `ids` (same side and gap as before) after a name change."""
    t = copy.deepcopy(lay)
    names = {s["id"]: s["label"] for s in scene["stations"]}
    for s in ids:
        lb = t["labels"][s]
        lb["box"] = label_box(t["xy"][s], lb["side"], names[s], lb["gap"])
    return t


def remove_station(lay, sid):
    """Same geometry (line paths unchanged); only the station dot and its label disappear."""
    t = copy.deepcopy(lay)
    for k in ("labels", "xy", "radius", "lines_of"):
        t[k].pop(sid, None)
    return t


def render(scene, lay, style_name):
    st = STYLES[style_name]
    fig, ax = new_canvas(W, H, st["bg"])
    sk = st["sketch"]
    rec = {"size": [W, H], "font_px": FONT_PX, "stations": {}, "labels": {}, "label_text": {},
           "lines": {}, "legend": {}, "line_colors": {}}
    for ln in scene["lines"]:
        col = st["lines"][ln["color"]]
        pts = lay["paths"][ln["name"]]
        xs, ys = zip(*pts)
        l2, = ax.plot(xs, ys, color=col, lw=LINE_W * 72 / 100, solid_capstyle="round", solid_joinstyle="round", zorder=1)
        if sk:
            l2.set_sketch_params(0.8, 120.0, 4.0)
        rec["lines"][ln["name"]] = list(geom.bbox_of(pts, LINE_W / 2 + 3))
        rec["line_colors"][ln["name"]] = col
        rec.setdefault("paths", {})[ln["name"]] = [list(p) for p in pts]
    color_of = {ln["name"]: st["lines"][ln["color"]] for ln in scene["lines"]}
    for s in scene["stations"]:
        sid = s["id"]
        if sid not in lay["xy"]:
            continue
        x, y = lay["xy"][sid]
        on = [ln["name"] for ln in scene["lines"] if sid in ln["stops"]]
        if len(on) > 1:
            c = Circle((x, y), R_INTER, facecolor=st["station_fill"], edgecolor=st["station_edge"], lw=2.6 * 0.72, zorder=4)
            r = R_INTER
        else:
            c = Circle((x, y), R_STATION, facecolor=st["station_fill"], edgecolor=color_of[on[0]], lw=3.0 * 0.72, zorder=3)
            r = R_STATION
        ax.add_patch(c)
        rec["stations"][sid] = [x - r - 2, y - r - 2, x + r + 2, y + r + 2]
    texts = {}
    names = {s["id"]: s["label"] for s in scene["stations"]}
    for sid, lb in lay["labels"].items():
        if sid not in names:
            continue
        b = lb["box"]
        texts[("st", sid)] = ax.text((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, names[sid], ha="center", va="center",
                                     fontsize=px_to_pt(FONT_PX), color=st["text"], zorder=6)
        rec["labels"][sid] = list(b)
    for name, lg in lay["legend"].items():
        s0 = lg["swatch"]
        ax.add_patch(Rectangle((s0[0], s0[1]), s0[2] - s0[0], s0[3] - s0[1], facecolor=color_of[name],
                               edgecolor="none", zorder=2))
        texts[("lg", name)] = ax.text(lg["text_at"][0], lg["text_at"][1], f"{name} line", ha="left", va="center",
                                      fontsize=px_to_pt(FONT_PX), color=st["text"], zorder=6)
        rec["legend"][name] = list(s0)
    ax.add_patch(FancyBboxPatch((40, 940), W - 80, 56, boxstyle="round,pad=0,rounding_size=8",
                                facecolor="none", edgecolor=st["edge"], lw=0.8, zorder=1))
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    for (kind, k), t in texts.items():
        bb = text_bbox(t, rend, H)
        if kind == "st":
            rec["label_text"][k] = list(bb)
        else:
            rec["legend"][k] = list(geom.box_union(tuple(rec["legend"][k]), bb))
    data, sha = finish(fig, st["bg"])
    return data, sha, rec
