"""Route-map question templates and parameter sampling."""
from __future__ import annotations

from ..solve import primary

QTYPES = ("stops_between", "min_interchanges", "line_membership", "interchange")
ANSWER_TYPE = {"stops_between": "int", "min_interchanges": "int", "line_membership": "set", "interchange": "label"}
SUFFIX = " End your reply with a line of the form 'ANSWER: <answer>'."


def _lab(scene, sid):
    for s in scene["stations"]:
        if s["id"] == sid:
            return s["label"]
    raise KeyError(sid)


def text(scene, qtype, p):
    L = lambda sid: _lab(scene, sid)  # noqa: E731
    if qtype == "stops_between":
        q = (f'On this metro map, ride the {p["line"]} line from "{L(p["src"])}" to "{L(p["dst"])}". '
             f'How many stops do you travel (count "{L(p["dst"])}" but not "{L(p["src"])}")? Answer with a number.')
    elif qtype == "min_interchanges":
        q = (f'On this metro map, what is the fewest number of times you must change lines to travel from '
             f'"{L(p["src"])}" to "{L(p["dst"])}"? Answer with a number (0 if no change is needed).')
    elif qtype == "line_membership":
        q = (f'On this metro map, which lines stop at "{L(p["station"])}"? List every line by its colour name, '
             f'separated by "|" (for example: Red|Blue).')
    elif qtype == "interchange":
        q = (f'On this metro map, which station is the interchange between the {p["line_a"]} line and the '
             f'{p["line_b"]} line? Give the exact station name.')
    else:
        raise ValueError(qtype)
    return q + SUFFIX


def sample_params(scene, qtype, rng, k=10):
    lines = {ln["name"]: ln["stops"] for ln in scene["lines"]}
    names = list(lines)
    on = {}
    for n, st in lines.items():
        for s in st:
            on.setdefault(s, []).append(n)
    sids = [s["id"] for s in scene["stations"]]
    out = []
    if qtype == "stops_between":
        for _ in range(40):
            n = rng.choice(names)
            st = lines[n]
            i, j = rng.sample(range(len(st)), 2)
            if abs(i - j) >= 2:
                out.append({"line": n, "src": st[i], "dst": st[j]})
    elif qtype == "min_interchanges":
        want = rng.choice([0, 1, 1, 2, 2, 3])
        pairs = [(a, b) for a in sids for b in sids if a != b]
        rng.shuffle(pairs)
        good, other = [], []
        for a, b in pairs[:400]:
            ans = primary.solve(scene, qtype, {"src": a, "dst": b})
            if ans is None:
                continue
            (good if int(ans) == want else other).append({"src": a, "dst": b})
        out = good[:k] + other[:k]
    elif qtype == "line_membership":
        inter = [s for s in sids if len(on[s]) > 1]
        plain = [s for s in sids if len(on[s]) == 1]
        rng.shuffle(inter)
        rng.shuffle(plain)
        first, second = (inter, plain) if rng.random() < 0.6 else (plain, inter)
        out = [{"station": s} for s in first + second]
    elif qtype == "interchange":
        for a in names:
            for b in names:
                if a < b:
                    p = {"line_a": a, "line_b": b}
                    if len(primary.matches(scene, "interchange", p)) == 1:
                        out.append(p)
        rng.shuffle(out)
    seen, uniq = set(), []
    for p in out:
        key = tuple(sorted(p.items()))
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    return uniq[:k]


def referenced(p):
    return {v for k, v in p.items() if k in ("src", "dst", "station")}
