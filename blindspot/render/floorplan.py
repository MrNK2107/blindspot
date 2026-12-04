"""Floor-plan renderer: rooms, walls with door gaps and swing arcs, a rotatable north arrow."""
from __future__ import annotations

import math

from matplotlib.patches import Arc, Circle, FancyArrow, Rectangle

from . import geom
from .draw import finish, new_canvas, text_bbox
from .styles import STYLES
from .text import px_to_pt, wrap, block_size

W = H = 1024
PLAN = (48.0, 120.0, 908.0, 980.0)       # x0, y0, x1, y1
COMPASS = (962.0, 66.0, 34.0)            # cx, cy, r
FONT_PX = 15.0
DOOR_W = 30.0
WALL_PX = 5.0

ROOM_FILLS = {"clean": ["#f4f1ea", "#eaf1f7", "#eef6ec", "#f8efe9"],
              "dark": ["#262b36", "#232a33", "#262f2b", "#2e2a2a"],
              "sketch": ["#fbf6e6", "#eef3f6", "#f1f6ea", "#f9eee6"]}


class FPLayoutError(Exception):
    pass


def cell_size(scene):
    return min((PLAN[2] - PLAN[0]) / scene["cols"], (PLAN[3] - PLAN[1]) / scene["rows"])


def to_px(scene, x, y):
    u = cell_size(scene)
    ox = PLAN[0] + ((PLAN[2] - PLAN[0]) - u * scene["cols"]) / 2
    oy = PLAN[1] + ((PLAN[3] - PLAN[1]) - u * scene["rows"]) / 2
    return (ox + x * u, oy + y * u)


def room_box(scene, r):
    x0, y0 = to_px(scene, r["c0"], r["r0"])
    x1, y1 = to_px(scene, r["c1"], r["r1"])
    return (x0, y0, x1, y1)


def door_t(vertical):
    """Where along its unit wall a door sits: off-centre on vertical walls so the swing never
    meets the room name, which is centred."""
    return 0.28 if vertical else 0.5


def door_geom(scene, d):
    """Gap segment (px), hinge, swing radius, arc angles, and a bbox of the door drawing."""
    (x0, y0), (x1, y1) = to_px(scene, *d["seg"][0]), to_px(scene, *d["seg"][1])
    t = door_t(abs(x0 - x1) < 1e-6)
    mx, my = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
    if abs(x0 - x1) < 1e-6:   # vertical wall: gap along y
        g0, g1 = (mx, my - DOOR_W / 2), (mx, my + DOOR_W / 2)
        hinge = g0
        arc = (hinge, 0.0, 90.0)     # opens into the room on the east side
        box = (mx - 2, my - DOOR_W / 2 - 2, mx + DOOR_W + 2, my + DOOR_W / 2 + 2)
    else:
        g0, g1 = (mx - DOOR_W / 2, my), (mx + DOOR_W / 2, my)
        hinge = g0
        arc = (hinge, 0.0, 90.0)     # opens into the room on the south side
        box = (mx - DOOR_W / 2 - 2, my - 2, mx + DOOR_W / 2 + 2, my + DOOR_W + 2)
    return {"gap": (g0, g1), "hinge": hinge, "vertical": abs(x0 - x1) < 1e-6, "box": box}


def label_lines(label, room_w):
    lines = wrap(label, FONT_PX, max(room_w - 24, 40), max_lines=2)
    if lines is None:
        raise FPLayoutError(f"label {label!r} does not fit")
    return lines


def render(scene, style_name):
    st = STYLES[style_name]
    fig, ax = new_canvas(W, H, st["bg"])
    sk = st["sketch"]
    wall_col = st["text"]
    fills = ROOM_FILLS[style_name]
    rec = {"size": [W, H], "font_px": FONT_PX, "rooms": {}, "labels": {}, "doors": {}, "compass": None,
           "walls": []}
    texts = {}
    for k, r in enumerate(scene["rooms"]):
        x0, y0, x1, y1 = room_box(scene, r)
        ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor=fills[(r["r0"] + r["c0"]) % 2 * 2 + (k % 2)],
                               edgecolor="none", zorder=1))
        rec["rooms"][r["id"]] = [x0, y0, x1, y1]
        lines = label_lines(r["label"], x1 - x0)
        texts[r["id"]] = ax.text((x0 + x1) / 2, (y0 + y1) / 2, "\n".join(lines), ha="center", va="center",
                                 fontsize=px_to_pt(FONT_PX), color=st["text"], zorder=5, linespacing=1.15)
    # walls: every unit cell edge that is a room boundary, minus door gaps
    gaps = {}
    for d in scene["doors"]:
        gaps[tuple(map(tuple, d["seg"]))] = d
    owner = {}
    for r in scene["rooms"]:
        for rr in range(r["r0"], r["r1"]):
            for cc in range(r["c0"], r["c1"]):
                owner[(rr, cc)] = r["id"]
    R, C = scene["rows"], scene["cols"]
    segs = []
    for rr in range(R + 1):
        for cc in range(C):
            above, below = owner.get((rr - 1, cc)), owner.get((rr, cc))
            if above != below:
                segs.append(((cc, rr), (cc + 1, rr)))
    for cc in range(C + 1):
        for rr in range(R):
            left, right = owner.get((rr, cc - 1)), owner.get((rr, cc))
            if left != right:
                segs.append(((cc, rr), (cc, rr + 1)))
    lw = WALL_PX * 0.72
    for s in segs:
        p0, p1 = to_px(scene, *s[0]), to_px(scene, *s[1])
        pieces = [(p0, p1)]
        if s in gaps:
            dg = door_geom(scene, gaps[s])
            g0, g1 = dg["gap"]
            pieces = [(p0, g0), (g1, p1)]
        for a, b in pieces:
            ln, = ax.plot([a[0], b[0]], [a[1], b[1]], color=wall_col, lw=lw, solid_capstyle="projecting", zorder=3)
            if sk:
                ln.set_sketch_params(0.8, 60.0, 3.0)
            rec["walls"].append([a[0], a[1], b[0], b[1]])
    for d in scene["doors"]:
        dg = door_geom(scene, d)
        hx, hy = dg["hinge"]
        if dg["vertical"]:
            leaf_end = (hx + DOOR_W, hy)
            arc = Arc((hx, hy), 2 * DOOR_W, 2 * DOOR_W, theta1=0, theta2=90, color=st["edge"], lw=1.0, zorder=4)
        else:
            leaf_end = (hx, hy + DOOR_W)
            arc = Arc((hx, hy), 2 * DOOR_W, 2 * DOOR_W, theta1=0, theta2=90, color=st["edge"], lw=1.0, zorder=4)
        # y axis is inverted (image coords): theta 0..90 sweeps right->down, i.e. into the room
        ax.add_patch(arc)
        ax.plot([hx, leaf_end[0]], [hy, leaf_end[1]], color=st["edge"], lw=1.6, zorder=4)
        rec["doors"][d["id"]] = list(dg["box"])
    # compass
    cx, cy, cr = COMPASS
    ang = math.radians(scene["north"])
    dx, dy = math.sin(ang), -math.cos(ang)
    ax.add_patch(Circle((cx, cy), cr, facecolor=st["bg"], edgecolor=st["edge"], lw=1.2, zorder=6))
    ax.add_patch(FancyArrow(cx - dx * cr * 0.4, cy - dy * cr * 0.4, dx * cr * 1.15, dy * cr * 1.15,
                            width=5, head_width=16, head_length=14, length_includes_head=True,
                            color=st["text"], zorder=7))
    texts["__N__"] = ax.text(cx + dx * (cr + 13), cy + dy * (cr + 13), "N", ha="center", va="center",
                             fontsize=px_to_pt(16), fontweight="bold", color=st["text"], zorder=7)
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    for k, t in texts.items():
        bb = text_bbox(t, rend, H)
        if k == "__N__":
            rec["compass"] = list(geom.box_union((cx - cr - 2, cy - cr - 2, cx + cr + 2, cy + cr + 2), bb))
        else:
            rec["labels"][k] = list(bb)
    data, sha = finish(fig, st["bg"])
    return data, sha, rec
