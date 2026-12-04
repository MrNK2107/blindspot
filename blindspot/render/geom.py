"""Small geometry helpers shared by layouts, renderers and gates.

Coordinates are image pixels: x to the right, y downwards, origin top-left.
Boxes are (x0, y0, x1, y1).
"""
from __future__ import annotations

import math

import numpy as np


def inside_shape(shape: str, cx: float, cy: float, w: float, h: float, x: float, y: float) -> bool:
    dx, dy = abs(x - cx), abs(y - cy)
    if shape == "diamond":
        return dx / (w / 2) + dy / (h / 2) <= 1.0
    if shape == "ellipse":
        return (dx / (w / 2)) ** 2 + (dy / (h / 2)) ** 2 <= 1.0
    if shape == "circle":
        r = min(w, h) / 2
        return dx * dx + dy * dy <= r * r
    return dx <= w / 2 and dy <= h / 2


def boundary_point(shape, cx, cy, w, h, outside, aim):
    """Point where the segment outside->aim (aim inside the shape) crosses the shape boundary."""
    (px, py), (ax, ay) = outside, aim
    if inside_shape(shape, cx, cy, w, h, px, py):
        return (ax, ay)
    lo, hi = 0.0, 1.0  # lo outside, hi inside
    for _ in range(40):
        mid = (lo + hi) / 2
        x, y = px + (ax - px) * mid, py + (ay - py) * mid
        if inside_shape(shape, cx, cy, w, h, x, y):
            hi = mid
        else:
            lo = mid
    t = hi
    return (px + (ax - px) * t, py + (ay - py) * t)


def chaikin(points, iterations=2):
    pts = [tuple(p) for p in points]
    if len(pts) <= 2:
        return pts
    for _ in range(iterations):
        out = [pts[0]]
        for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
            out.append((0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1))
            out.append((0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1))
        out.append(pts[-1])
        pts = out
    return pts


def densify(points, step=2.0):
    """Sample a polyline every `step` px (at least every vertex). Returns (n,2) array."""
    pts = np.asarray(points, dtype=float)
    seg = pts[1:] - pts[:-1]
    d = np.hypot(seg[:, 0], seg[:, 1])
    k = np.maximum(1, np.ceil(d / step).astype(int))
    idx = np.repeat(np.arange(len(seg)), k)
    start = np.concatenate([[0], np.cumsum(k)[:-1]])
    t = (np.arange(k.sum()) - np.repeat(start, k) + 1) / np.repeat(k, k)
    out = pts[idx] + seg[idx] * t[:, None]
    return np.vstack([pts[:1], out])


def polyline_length(points):
    pts = np.asarray(points, dtype=float)
    return float(np.sum(np.hypot(*(pts[1:] - pts[:-1]).T)))


def point_at(points, dist):
    """Point and unit direction at arc length `dist` along a polyline."""
    pts = [tuple(p) for p in points]
    acc = 0.0
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        d = math.hypot(x1 - x0, y1 - y0)
        if d > 0 and acc + d >= dist:
            t = (dist - acc) / d
            return (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t), ((x1 - x0) / d, (y1 - y0) / d)
        acc += d
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    d = math.hypot(x1 - x0, y1 - y0) or 1.0
    return (x1, y1), ((x1 - x0) / d, (y1 - y0) / d)


def trim_end(points, length):
    """Shorten a polyline at its end by `length` px (to leave room for an arrowhead)."""
    pts = [tuple(p) for p in points]
    total = polyline_length(pts)
    keep = max(total - length, 0.5)
    out = [pts[0]]
    acc = 0.0
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        d = math.hypot(x1 - x0, y1 - y0)
        if acc + d >= keep:
            t = (keep - acc) / d if d else 0
            out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
            return out
        out.append((x1, y1))
        acc += d
    return out


def arrow_triangle(tip, direction, length=11.0, width=9.0):
    (tx, ty), (dx, dy) = tip, direction
    bx, by = tx - dx * length, ty - dy * length
    nx, ny = -dy, dx
    return [(tx, ty), (bx + nx * width / 2, by + ny * width / 2), (bx - nx * width / 2, by - ny * width / 2)]


def bbox_of(points, pad=0.0):
    pts = np.asarray(points, dtype=float)
    return (float(pts[:, 0].min() - pad), float(pts[:, 1].min() - pad),
            float(pts[:, 0].max() + pad), float(pts[:, 1].max() + pad))


def box_union(*boxes):
    boxes = [b for b in boxes if b is not None]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def boxes_overlap(a, b, gap=0.0):
    return not (a[2] + gap <= b[0] or b[2] + gap <= a[0] or a[3] + gap <= b[1] or b[3] + gap <= a[1])


def box_inside(inner, outer, tol=0.0):
    return (inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol
            and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol)


def inflate(b, d):
    return (b[0] - d, b[1] - d, b[2] + d, b[3] + d)


def points_in_box(pts: np.ndarray, b) -> np.ndarray:
    return (pts[:, 0] >= b[0]) & (pts[:, 0] <= b[2]) & (pts[:, 1] >= b[1]) & (pts[:, 1] <= b[3])


def segments(points):
    pts = np.asarray(points, dtype=float)
    return np.hstack([pts[:-1], pts[1:]])


def count_crossings(polys: dict, exclude_boxes_for_pair=None) -> tuple[int, list]:
    """Exact count of proper intersections between polylines of different edges.

    polys: {edge_id: [(x,y),...]}.  exclude_boxes_for_pair(e1, e2) -> list of boxes in which an
    intersection does not count (shared endpoint nodes).  Returns (count, points).
    """
    keys = list(polys)
    segs, owner = [], []
    for i, k in enumerate(keys):
        s = segments(polys[k])
        segs.append(s)
        owner += [i] * len(s)
    if not segs:
        return 0, []
    S = np.vstack(segs)
    own = np.array(owner)
    p, r = S[:, :2], S[:, 2:] - S[:, :2]
    n = len(S)
    pts = []
    count = 0
    for i in range(n):
        j = np.arange(i + 1, n)
        j = j[own[j] != own[i]]
        if len(j) == 0:
            continue
        q, s = p[j], r[j]
        rxs = r[i, 0] * s[:, 1] - r[i, 1] * s[:, 0]
        qp = q - p[i]
        ok = np.abs(rxs) > 1e-9
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (qp[:, 0] * s[:, 1] - qp[:, 1] * s[:, 0]) / rxs
            u = (qp[:, 0] * r[i, 1] - qp[:, 1] * r[i, 0]) / rxs
        hit = ok & (t >= 0) & (t < 1) & (u >= 0) & (u < 1)
        for jj, tt in zip(j[hit], t[hit]):
            x, y = p[i] + r[i] * tt
            e1, e2 = keys[own[i]], keys[own[jj]]
            boxes = exclude_boxes_for_pair(e1, e2) if exclude_boxes_for_pair else []
            if any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes):
                continue
            count += 1
            pts.append((float(x), float(y), e1, e2))
    return count, pts
