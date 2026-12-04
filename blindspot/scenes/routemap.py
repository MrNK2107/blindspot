"""Symbolic metro-style route-map generator.

Scene dict:
  {"family": "routemap", "shape": "straight"|"curved", "grid": G,
   "stations": [{"id", "label", "gx", "gy"}],
   "lines": [{"name": "Red", "color": 0, "stops": [station ids in order]}]}

Lines run on an integer grid using octilinear steps (H, V, 45 degrees).  Every grid point a
line passes through is a station of that line, so two lines can only meet at a shared
station (= an interchange); crossings between stations are rejected.  "straight" lines have
no bend, "curved" lines have one bend and are drawn as smooth splines through the stations.
"""
from __future__ import annotations

import random

LINE_NAMES = ["Red", "Blue", "Green", "Orange", "Purple", "Pink"]
GRID = 15

_FIRST = ["Lotus", "Banyan", "Neem", "Peacock", "Marigold", "Cedar", "Jasmine", "Teak", "Falcon",
          "Tulsi", "Mango", "Maple", "Willow", "Lantern", "Harbour", "Temple", "Market", "Station",
          "River", "Hill", "Garden", "Palace", "Canal", "Mill", "Fort", "Tower", "Oak", "Pine",
          "Lake", "Bamboo", "Sandal", "Orchid", "Kite", "Comet", "Meadow", "Spring", "Delta", "Quarry",
          "Elm", "Ash", "Fig", "Rose", "Moon", "Sun", "Star", "Dove", "Bay", "Port", "Salt", "Silk"]
_SECOND = ["Park", "Gate", "Square", "Bazaar", "Nagar", "Vihar", "Chowk", "Bagh", "Road", "Colony",
           "Hills", "Ghat", "Plaza", "Ganj", "Cross", "Lane", "Pur", "Bridge", "Point", "Bagh", "Wadi",
           "Tal", "Kund", "Pet", "End", "Row", "Hall", "Yard", "Dock"]
_SINGLE = ["Central", "Airport", "Museum", "Stadium", "Tech Park", "Old Fort", "Civil Lines",
           "Mint Street", "Bus Depot", "Ring Road", "City Hall", "Sea Face", "Zoo", "Library",
           "Courts", "Hospital", "Fairground", "Docks", "Mint", "Arena"]

DIRS = [(1, 0), (0, 1), (1, 1), (1, -1)]


def name_pool(rng):
    names = [f"{a} {b}" for a in _FIRST for b in _SECOND if a != b] + _SINGLE
    from ..render.text import text_width
    names = [n for n in names if text_width(n, 13.0) <= 74]
    rng.shuffle(names)
    # avoid near-duplicates sharing a first word too often: keep at most 2 per first word
    seen, out = {}, []
    for n in names:
        k = n.split()[0]
        if seen.get(k, 0) < 2:
            seen[k] = seen.get(k, 0) + 1
            out.append(n)
    return out


def _path(start, d1, n1, d2, n2):
    pts = [start]
    x, y = start
    for _ in range(n1):
        x, y = x + d1[0], y + d1[1]
        pts.append((x, y))
    for _ in range(n2):
        x, y = x + d2[0], y + d2[1]
        pts.append((x, y))
    return pts


def _segs_cross(p1, p2, p3, p4):
    """Proper intersection point of two segments (or None)."""
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = p1, p2, p3, p4
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if den == 0:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / den
    if 0 <= t <= 1 and 0 <= u <= 1:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def _compatible(new, lines):
    """New path may meet existing lines only at shared grid points, never overlap a segment."""
    sn = set(new)
    if len(sn) != len(new):
        return False
    segs_new = list(zip(new[:-1], new[1:]))
    for old in lines:
        so = set(old)
        shared = sn & so
        segs_old = set(zip(old[:-1], old[1:])) | set(zip(old[1:], old[:-1]))
        if any(s in segs_old for s in segs_new):
            return False
        for a, b in segs_new:
            for c, d in zip(old[:-1], old[1:]):
                p = _segs_cross(a, b, c, d)
                if p is None:
                    continue
                if abs(p[0] - round(p[0])) > 1e-9 or abs(p[1] - round(p[1])) > 1e-9:
                    return False
                if (round(p[0]), round(p[1])) not in shared:
                    return False
        # crowding: non-shared stations of the two lines too close together
        near = 0
        for p in sn - shared:
            for q in so - shared:
                if max(abs(p[0] - q[0]), abs(p[1] - q[1])) <= 1:
                    near += 1
        if near > 2 * len(shared):
            return False
        # a shared point must not be a 3+ way tangle at a bend (keeps interchange rings readable)
    return True


def generate(rng: random.Random, lines: int, stations: int, interchanges: int, shape: str = "straight",
             max_tries: int = 400):
    L, S, I = int(lines), int(stations), int(interchanges)
    if L < 2 or S < 3 or I < L - 1:
        return None
    G = min(GRID, max(S + 1, 10))
    for _ in range(max_tries):
        paths = []
        ok = True
        for li in range(L):
            placed = False
            for _t in range(120):
                d1 = rng.choice(DIRS)
                if rng.random() < 0.5:
                    d1 = (-d1[0], -d1[1])
                if shape == "curved" and S >= 4:
                    n1 = rng.randint(1, S - 2)
                    # a gentle bend only: 45 or 90 degrees (hairpins make splines loop)
                    opts = [d for d in DIRS + [(-a, -b) for a, b in DIRS]
                            if d != d1 and d[0] * d1[0] + d[1] * d1[1] >= 0]
                    d2 = rng.choice(opts)
                    n2 = S - 1 - n1
                else:
                    n1, d2, n2 = S - 1, d1, 0
                if li == 0:
                    start = (rng.randrange(G), rng.randrange(G))
                else:
                    pool = [p for path in paths for p in path]
                    anchor = rng.choice(pool)
                    k = rng.randrange(S)
                    # walk back k steps from the anchor along the path directions
                    probe = _path((0, 0), d1, n1, d2, n2)
                    start = (anchor[0] - probe[k][0], anchor[1] - probe[k][1])
                path = _path(start, d1, n1, d2, n2)
                if any(not (0 <= x < G and 0 <= y < G) for x, y in path):
                    continue
                if li and not any(set(path) & set(p) for p in paths):
                    continue
                if not _compatible(path, paths):
                    continue
                paths.append(path)
                placed = True
                break
            if not placed:
                ok = False
                break
        if not ok:
            continue
        count = {}
        for path in paths:
            for p in path:
                count[p] = count.get(p, 0) + 1
        inter = [p for p, c in count.items() if c > 1]
        if len(inter) != I:
            continue
        # build scene
        pts = sorted(count, key=lambda p: (p[1], p[0]))
        sid = {p: f"s{k}" for k, p in enumerate(pts)}
        names = name_pool(rng)
        stations = [{"id": sid[p], "label": names[k], "gx": p[0], "gy": p[1]} for k, p in enumerate(pts)]
        lines_out = [{"name": LINE_NAMES[i], "color": i, "stops": [sid[p] for p in path]}
                     for i, path in enumerate(paths)]
        return {"family": "routemap", "shape": shape, "grid": G, "stations": stations, "lines": lines_out}
    return None
