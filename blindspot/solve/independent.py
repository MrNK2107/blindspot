"""Independent solver: hand-written BFS / DFS / 0-1 BFS, no networkx.  G2 = agrees with primary."""
from __future__ import annotations

from collections import deque


def _adj(scene):
    out = {n["id"]: [] for n in scene["nodes"]}
    for e in scene["edges"]:
        out[e["src"]].append((e["dst"], e["label"]))
    return out


def _labels(scene):
    return {n["id"]: n["label"] for n in scene.get("nodes", scene.get("stations", []))}


def _bfs_dist(adj, src):
    dist = {src: 0}
    q = deque([src])
    while q:
        u = q.popleft()
        for v, _l in adj[u]:
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)
    return dist


def _on_cycle(adj, v):
    """True if v can reach itself through at least one arrow (iterative DFS)."""
    seen = set()
    stack = [w for w, _l in adj[v]]
    while stack:
        u = stack.pop()
        if u == v:
            return True
        if u in seen:
            continue
        seen.add(u)
        stack.extend(w for w, _l in adj[u])
    return False


def solve(scene, qtype, p):
    if scene["family"] == "flowchart":
        return _fc(scene, qtype, p)
    if scene["family"] == "floorplan":
        return _fp(scene, qtype, p)
    return _rm(scene, qtype, p)


def _fc(scene, qtype, p):
    adj = _adj(scene)
    lab = _labels(scene)
    if qtype == "next_step":
        hits = [v for v, l in adj[p["node"]] if (l == p["branch"] if p.get("branch") else True)]
        return lab[hits[0]] if len(hits) == 1 else None
    if qtype == "reachability":
        return "yes" if p["dst"] in _bfs_dist(adj, p["src"]) else "no"
    if qtype == "shortest_path":
        d = _bfs_dist(adj, p["src"])
        return str(d[p["dst"]]) if p["dst"] in d else None
    if qtype == "in_degree":
        return str(sum(1 for u in adj for v, _l in adj[u] if v == p["node"]))
    if qtype == "case_trace":
        kind = {n["id"]: n["kind"] for n in scene["nodes"]}
        u = next(i for i, k in kind.items() if k == "start")
        seen = [u]
        while kind[u] != "end":
            nxt = [v for v, l in adj[u] if kind[u] != "decision" or l == p["facts"].get(u)]
            if len(nxt) != 1 or nxt[0] in seen:
                return None
            u = nxt[0]
            seen.append(u)
        hits = [o for o in p["options"] if o in seen]
        return lab[hits[0]] if len(hits) == 1 else None
    if qtype == "loop_member":
        hits = [o for o in p["options"] if _on_cycle(adj, o)]
        return lab[hits[0]] if len(hits) == 1 else None
    raise ValueError(qtype)


def _rm(scene, qtype, p):
    lab = _labels(scene)
    lines = {}
    for ln in scene["lines"]:
        lines[ln["name"]] = list(ln["stops"])
    if qtype == "stops_between":
        st = lines[p["line"]]
        i = j = None
        for k, s in enumerate(st):
            if s == p["src"]:
                i = k
            if s == p["dst"]:
                j = k
        return None if i is None or j is None else str(abs(i - j))
    if qtype == "line_membership":
        names = sorted((n for n in lines if p["station"] in lines[n]), key=str.lower)
        return "|".join(names) if names else None
    if qtype == "interchange":
        a, b = lines[p["line_a"]], lines[p["line_b"]]
        hits = [s for s in a if s in b]
        return lab[hits[0]] if len(hits) == 1 else None
    if qtype == "min_interchanges":
        # 0-1 BFS over (station, line) states
        on = {}
        for n, st in lines.items():
            for s in st:
                on.setdefault(s, []).append(n)
        if p["src"] not in on or p["dst"] not in on:
            return None
        INF = 10 ** 9
        dist = {}
        dq = deque()
        for n in on[p["src"]]:
            dist[(p["src"], n)] = 0
            dq.append((p["src"], n))
        while dq:
            s, n = dq.popleft()
            d = dist[(s, n)]
            st = lines[n]
            k = st.index(s)
            for kk in (k - 1, k + 1):
                if 0 <= kk < len(st):
                    nxt = (st[kk], n)
                    if dist.get(nxt, INF) > d:
                        dist[nxt] = d
                        dq.appendleft(nxt)
            for m in on[s]:
                if m != n and dist.get((s, m), INF) > d + 1:
                    dist[(s, m)] = d + 1
                    dq.append((s, m))
        best = min((dist.get((p["dst"], n), INF) for n in on[p["dst"]]), default=INF)
        return None if best >= INF else str(best)
    raise ValueError(qtype)


def _fp(scene, qtype, p):
    """Cell-grid method: every cell knows its room; neighbours are found by stepping one cell."""
    lab = {r["id"]: r["label"] for r in scene["rooms"]}
    owner = {}
    for r in scene["rooms"]:
        for rr in range(r["r0"], r["r1"]):
            for cc in range(r["c0"], r["c1"]):
                owner[(rr, cc)] = r["id"]
    if qtype == "door_path":
        adj = {r: [] for r in lab}
        for d in scene["doors"]:
            adj[d["a"]].append((d["b"], None))
            adj[d["b"]].append((d["a"], None))
        dist = _bfs_dist(adj, p["src"])
        return str(dist[p["dst"]]) if p["dst"] in dist else None
    if qtype == "adjacency":
        nb = {r: set() for r in lab}
        for (rr, cc), r in owner.items():
            for dr, dc in ((0, 1), (1, 0)):
                o = owner.get((rr + dr, cc + dc))
                if o is not None and o != r:
                    nb[r].add(o)
                    nb[o].add(r)
        hits = sorted((nb[p["a"]] & nb[p["b"]]) - {p["a"], p["b"]})
        return lab[hits[0]] if len(hits) == 1 else None
    if qtype == "direction":
        turns = ["N", "E", "S", "W"]
        side = turns[(turns.index(p["dir"]) + scene["north"] // 90) % 4]
        dr, dc = {"N": (-1, 0), "S": (1, 0), "E": (0, 1), "W": (0, -1)}[side]
        hits = set()
        for (rr, cc), r in owner.items():
            if r == p["room"]:
                o = owner.get((rr + dr, cc + dc))
                if o is not None and o != r:
                    hits.add(o)
        hits = sorted(hits)
        return lab[hits[0]] if len(hits) == 1 else None
    raise ValueError(qtype)
