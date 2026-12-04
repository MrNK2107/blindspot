"""Deterministic matplotlib (Agg) renderer for flowcharts. Records bboxes of everything drawn."""
from __future__ import annotations

import hashlib
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Ellipse, FancyBboxPatch, Polygon  # noqa: E402

from . import geom  # noqa: E402
from .layout import ARROW_LEN  # noqa: E402
from .styles import STYLES  # noqa: E402
from .text import DPI, px_to_pt  # noqa: E402

plt.rcParams["font.family"] = "DejaVu Sans"
plt.rcParams["svg.hashsalt"] = "blindspot"


def new_canvas(W, H, bg):
    fig = plt.figure(figsize=(W / DPI, H / DPI), dpi=DPI, facecolor=bg)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(H, 0)
    ax.axis("off")
    ax.set_facecolor(bg)
    return fig, ax


def finish(fig, bg):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=DPI, facecolor=bg, metadata={"Software": None})
    plt.close(fig)
    data = buf.getvalue()
    return data, hashlib.sha256(data).hexdigest()


def text_bbox(t, renderer, H):
    bb = t.get_window_extent(renderer)
    return (round(bb.x0, 2), round(H - bb.y1, 2), round(bb.x1, 2), round(H - bb.y0, 2))


def render_flowchart(scene, lay, style_name):
    st = STYLES[style_name]
    W, H = lay["W"], lay["H"]
    fig, ax = new_canvas(W, H, st["bg"])
    sk = st["sketch"]
    rec = {"size": [W, H], "font_px": lay["font_px"], "label_px": lay["label_px"],
           "nodes": {}, "node_text": {}, "edges": {},
           "shapes": {i: d["shape"] for i, d in lay["nodes"].items()},
           "edge_src": {e["id"]: e["src"] for e in scene["edges"]},
           "crossings": lay.get("crossings")}
    texts = {}
    labels = {e["id"]: e["label"] for e in scene["edges"]}
    for e in scene["edges"]:
        ed = lay["edges"][e["id"]]
        pts = ed["points"]
        line = geom.trim_end(pts, ARROW_LEN - 1.0)
        xs, ys = zip(*line)
        ln, = ax.plot(xs, ys, color=st["edge"], lw=st["lw"], solid_capstyle="butt", zorder=1)
        if sk:
            ln.set_sketch_params(*sk)
        (tx, ty) = pts[-1]
        _p, direction = geom.point_at(pts, geom.polyline_length(pts))
        tri = geom.arrow_triangle((tx, ty), direction, ARROW_LEN, 9.0)
        ax.add_patch(Polygon(tri, closed=True, facecolor=st["edge"], edgecolor=st["edge"], lw=0.8, zorder=2))
        rec["edges"][e["id"]] = {"line": geom.bbox_of(pts, st["lw"] + (3 if sk else 1)), "arrow": geom.bbox_of(tri, 1.0),
                                 "label": None, "points": [list(p) for p in pts]}
        if e["label"] and ed.get("label_box"):
            b = ed["label_box"]
            ax.add_patch(FancyBboxPatch((b[0] + 2, b[1] + 2), b[2] - b[0] - 4, b[3] - b[1] - 4,
                                        boxstyle="round,pad=2,rounding_size=3", facecolor=st["label_bg"],
                                        edgecolor="none", zorder=5))
            texts[("label", e["id"])] = ax.text((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, labels[e["id"]],
                                                 ha="center", va="center", fontsize=px_to_pt(lay["label_px"]),
                                                 fontweight="bold", color=st["label_text"], zorder=6)
            rec["edges"][e["id"]]["label"] = list(b)
    for n in scene["nodes"]:
        d = lay["nodes"][n["id"]]
        cx, cy, w, h = d["cx"], d["cy"], d["w"], d["h"]
        kw = dict(facecolor=st["fill"][n["kind"]], edgecolor=st["stroke"][n["kind"]], lw=st["lw"], zorder=3)
        if d["shape"] == "rect":
            p = FancyBboxPatch((cx - w / 2 + 6, cy - h / 2 + 6), w - 12, h - 12,
                               boxstyle="round,pad=6,rounding_size=7", **kw)
        elif d["shape"] == "diamond":
            p = Polygon([(cx, cy - h / 2), (cx + w / 2, cy), (cx, cy + h / 2), (cx - w / 2, cy)], closed=True, **kw)
        else:
            p = Ellipse((cx, cy), w, h, **kw)
        if sk:
            p.set_sketch_params(*sk)
        ax.add_patch(p)
        texts[("node", n["id"])] = ax.text(cx, cy, "\n".join(d["lines"]), ha="center", va="center",
                                           fontsize=px_to_pt(lay["font_px"]), color=st["text"],
                                           linespacing=1.2, zorder=4)
        rec["nodes"][n["id"]] = list(geom.bbox_of([(cx - w / 2, cy - h / 2), (cx + w / 2, cy + h / 2)]))
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    for (kind, k), t in texts.items():
        bb = text_bbox(t, r, H)
        if kind == "node":
            rec["node_text"][k] = list(bb)
        else:
            rec["edges"][k]["label_text"] = list(bb)
    data, sha = finish(fig, st["bg"])
    return data, sha, rec
