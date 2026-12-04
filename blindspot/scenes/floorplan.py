"""Symbolic floor-plan generator: rectangular rooms on a cell grid, doors on shared walls,
and a north arrow that is not always "up".

Scene dict:
  {"family": "floorplan", "rows": R, "cols": C, "north": 0|90|180|270, "names": "distinct"|"similar",
   "rooms": [{"id", "label", "r0", "c0", "r1", "c1"}],      cells [r0, r1) x [c0, c1)
   "doors": [{"id", "a", "b", "seg": [[x0, y0], [x1, y1]]}]}   seg = the one-cell wall piece the door sits on
North: 0 = up in the image, 90 = right, 180 = down, 270 = left (the arrow's direction).
"""
from __future__ import annotations

import random

ROOM_NAMES = ["Kitchen", "Lobby", "Lab", "Server room", "Storage", "Pantry", "Meeting room", "Reception",
              "Library", "Studio", "Archive", "Workshop", "Lounge", "Gym", "Clinic", "Mail room",
              "Print room", "Study", "Laundry", "Garage", "Utility", "Cafe", "Atrium", "Vault", "Lockers",
              "Wardrobe", "Nursery", "Chapel", "Gallery", "Showroom", "Boardroom", "Darkroom", "Pharmacy",
              "Canteen", "Dorm", "Cellar", "Attic", "Den", "Foyer", "Office"]
SIMILAR = ["Lab {}", "Office {}", "Store {}", "Meeting {}"]

SIDE_VEC = {"N": (-1, 0), "S": (1, 0), "E": (0, 1), "W": (0, -1)}   # (dr, dc) in the image grid


def image_side(compass_dir: str, north: int) -> str:
    """Image side ('N' = up, 'E' = right, ...) that lies in compass direction `compass_dir`."""
    order = ["N", "E", "S", "W"]
    return order[(order.index(compass_dir) + north // 90) % 4]


def _partition(rng, R, C, merge_p):
    owner = [[None] * C for _ in range(R)]
    rooms = []
    cells = [(r, c) for r in range(R) for c in range(C)]
    for r, c in cells:
        if owner[r][c] is not None:
            continue
        r1, c1 = r + 1, c + 1
        if rng.random() < merge_p:
            if rng.random() < 0.5 and c + 1 < C and owner[r][c + 1] is None:
                c1 = c + 2
            elif r + 1 < R and owner[r + 1][c] is None:
                r1 = r + 2
        k = len(rooms)
        for rr in range(r, r1):
            for cc in range(c, c1):
                owner[rr][cc] = k
        rooms.append([r, c, r1, c1])
    return rooms, owner


def shared_walls(rooms):
    """{(i, j): [unit segments]} for rooms i<j that share a wall. Segments in cell units (x=col, y=row)."""
    out = {}
    for i, a in enumerate(rooms):
        for j, b in enumerate(rooms):
            if j <= i:
                continue
            segs = []
            for p, q in ((a, b), (b, a)):
                if p[3] == q[1]:  # p's east wall = q's west wall at x = p.c1
                    for y in range(max(p[0], q[0]), min(p[2], q[2])):
                        segs.append(((p[3], y), (p[3], y + 1)))
                if p[2] == q[0]:  # p's south wall = q's north wall at y = p.r1
                    for x in range(max(p[1], q[1]), min(p[3], q[3])):
                        segs.append(((x, p[2]), (x + 1, p[2])))
            if segs:
                out[(i, j)] = sorted(segs)
    return out


def generate(rng: random.Random, rows: int, cols: int, doors: str = "medium", north: int = 0,
             names: str = "distinct"):
    R, C = int(rows), int(cols)
    merge_p = 0.25 if R * C >= 9 else 0.1
    rooms, _owner = _partition(rng, R, C, merge_p)
    if len(rooms) < 3:
        return None
    walls = shared_walls(rooms)
    pairs = sorted(walls)
    # spanning tree (random Kruskal) + extra doors by density
    parent = list(range(len(rooms)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    order = list(pairs)
    rng.shuffle(order)
    chosen = []
    for i, j in order:
        if find(i) != find(j):
            parent[find(i)] = find(j)
            chosen.append((i, j))
    extra_p = {"sparse": 0.0, "medium": 0.3, "dense": 0.6}[doors]
    for pr in order:
        if pr not in chosen and rng.random() < extra_p:
            chosen.append(pr)
    chosen.sort()
    if names == "similar":
        pool = [t.format(k) for t in SIMILAR for k in range(1, 7)]
    else:
        pool = list(ROOM_NAMES)
    if len(pool) < len(rooms):
        return None
    labels = rng.sample(pool, len(rooms))
    rooms_out = [{"id": f"r{k}", "label": labels[k], "r0": r[0], "c0": r[1], "r1": r[2], "c1": r[3]}
                 for k, r in enumerate(rooms)]
    doors_out = []
    for k, (i, j) in enumerate(chosen):
        seg = rng.choice(walls[(i, j)])
        doors_out.append({"id": f"d{k}", "a": f"r{i}", "b": f"r{j}", "seg": [list(seg[0]), list(seg[1])]})
    return {"family": "floorplan", "rows": R, "cols": C, "north": int(north), "names": names,
            "rooms": rooms_out, "doors": doors_out}


def free_walls(scene):
    """Unit wall pieces between two rooms that carry no door (candidate spots for a new door)."""
    rooms = [[r["r0"], r["c0"], r["r1"], r["c1"]] for r in scene["rooms"]]
    walls = shared_walls(rooms)
    used = {tuple(map(tuple, d["seg"])) for d in scene["doors"]}
    out = []
    for (i, j), segs in sorted(walls.items()):
        for s in segs:
            if s not in used:
                out.append((f"r{i}", f"r{j}", [list(s[0]), list(s[1])]))
    return out
