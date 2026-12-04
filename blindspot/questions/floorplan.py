"""Floor-plan question templates and parameter sampling."""
from __future__ import annotations

from ..solve import primary

QTYPES = ("door_path", "adjacency", "direction")
ANSWER_TYPE = {"door_path": "int", "adjacency": "label", "direction": "label"}
SUFFIX = " End your reply with a line of the form 'ANSWER: <answer>'."
DIR_WORD = {"N": "north", "S": "south", "E": "east", "W": "west"}


def _lab(scene, rid):
    return next(r["label"] for r in scene["rooms"] if r["id"] == rid)


def text(scene, qtype, p):
    L = lambda rid: _lab(scene, rid)  # noqa: E731
    if qtype == "door_path":
        q = (f'On this floor plan, what is the fewest number of doors you must pass through to walk from '
             f'"{L(p["src"])}" to "{L(p["dst"])}"? Answer with a number.')
    elif qtype == "adjacency":
        q = (f'On this floor plan, exactly one room shares a wall with both "{L(p["a"])}" and "{L(p["b"])}". '
             f'Which room is it? Give its exact name.')
    elif qtype == "direction":
        q = (f'On this floor plan, the arrow marked "N" points north (it may not point up). Which room lies '
             f'directly {DIR_WORD[p["dir"]]} of "{L(p["room"])}", sharing its {DIR_WORD[p["dir"]]} wall? '
             f'Give its exact name.')
    else:
        raise ValueError(qtype)
    return q + SUFFIX


def sample_params(scene, qtype, rng, k=10):
    ids = [r["id"] for r in scene["rooms"]]
    out = []
    if qtype == "door_path":
        pairs = [(a, b) for a in ids for b in ids if a != b]
        rng.shuffle(pairs)
        for a, b in pairs:
            ans = primary.solve(scene, qtype, {"src": a, "dst": b})
            if ans is not None and int(ans) >= 2:
                out.append({"src": a, "dst": b})
            if len(out) >= k:
                break
    elif qtype == "adjacency":
        pairs = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]]
        rng.shuffle(pairs)
        for a, b in pairs:
            p = {"a": a, "b": b}
            if len(primary.matches(scene, qtype, p)) == 1:
                out.append(p)
            if len(out) >= k:
                break
    elif qtype == "direction":
        cand = [{"room": r, "dir": d} for r in ids for d in ("N", "S", "E", "W")]
        rng.shuffle(cand)
        for p in cand:
            if len(primary.matches(scene, qtype, p)) == 1:
                out.append(p)
            if len(out) >= k:
                break
    return out
