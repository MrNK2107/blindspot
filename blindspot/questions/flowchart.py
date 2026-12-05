"""Flowchart question templates and parameter sampling."""
from __future__ import annotations

from ..solve import primary

QTYPES = ("next_step", "reachability", "shortest_path", "in_degree", "loop_member")
# v2 question types: built with `--qtypes`, kept out of QTYPES so the v1 release set stays byte-identical
EXTRA_QTYPES = ("case_trace",)
ANSWER_TYPE = {"next_step": "label", "reachability": "yesno", "shortest_path": "int",
               "in_degree": "int", "loop_member": "label", "case_trace": "label"}
SUFFIX = " End your reply with a line of the form 'ANSWER: <answer>'."


def _lab(scene, nid):
    for n in scene["nodes"]:
        if n["id"] == nid:
            return n["label"]
    raise KeyError(nid)


def text(scene, qtype, p):
    L = lambda nid: _lab(scene, nid)  # noqa: E731
    if qtype == "next_step":
        if p.get("branch"):
            q = (f'In this flowchart, start at the decision "{L(p["node"])}". If the answer is '
                 f'"{p["branch"]}", which step comes next? Give the exact label of that step.')
        else:
            q = f'In this flowchart, which step comes directly after "{L(p["node"])}"? Give the exact label of that step.'
    elif qtype == "reachability":
        q = (f'In this flowchart, following the arrows only in their direction, can you get from '
             f'"{L(p["src"])}" to "{L(p["dst"])}"? Answer yes or no.')
    elif qtype == "shortest_path":
        q = (f'In this flowchart, what is the fewest number of arrows you must follow to get from '
             f'"{L(p["src"])}" to "{L(p["dst"])}"? Answer with a number.')
    elif qtype == "in_degree":
        q = f'In this flowchart, how many arrowheads point into "{L(p["node"])}"? Answer with a number.'
    elif qtype == "loop_member":
        opts = ", ".join(f'"{L(o)}"' for o in p["options"])
        q = (f"In this flowchart, exactly one of these steps can be visited more than once when you "
             f"follow the arrows: {opts}. Which one? Give its exact label.")
    elif qtype == "case_trace":
        facts = "; ".join(f'"{L(d)}" = {p["facts"][d]}' for d in p["fact_order"])
        opts = ", ".join(f'"{L(o)}"' for o in p["options"])
        q = (f"A case is handled with this process flowchart. The answers for this case are: {facts}. "
             f'Start at "Start", follow the arrows, and at every decision take the branch that matches '
             f"the case's answer. Exactly one of these steps is on the case's route: {opts}. "
             f"Which one? Give its exact label.")
    else:
        raise ValueError(qtype)
    return q + SUFFIX


def sample_params(scene, qtype, rng, k=8):
    """Up to k candidate parameter dicts (well-defined answers on the base scene)."""
    ids = [n["id"] for n in scene["nodes"]]
    kind = {n["id"]: n["kind"] for n in scene["nodes"]}
    out = []
    if qtype == "next_step":
        decs = [n for n in ids if kind[n] == "decision"]
        steps = [n for n in ids if kind[n] in ("step", "start")
                 and sum(1 for e in scene["edges"] if e["src"] == n) == 1]
        for d in decs:
            for b in ("Yes", "No"):
                out.append({"node": d, "branch": b})
        rng.shuffle(out)
        extra = [{"node": s, "branch": None} for s in steps]
        rng.shuffle(extra)
        # decisions first (that is the interesting case), plain steps as a fallback
        if scene.get("labels") == "adversarial":
            adv = [p for p in out if p["node"] in scene.get("prior", {})]
            out = adv + [p for p in out if p not in adv]
        out = out + extra if decs else extra
    elif qtype == "reachability":
        want = rng.choice(["yes", "no"])
        pairs = [(a, b) for a in ids for b in ids if a != b]
        rng.shuffle(pairs)
        good = []
        for a, b in pairs:
            ans = primary.solve(scene, qtype, {"src": a, "dst": b})
            if ans == want and kind[a] != "end" and kind[b] != "start":
                good.append({"src": a, "dst": b})
            if len(good) >= k:
                break
        out = good
    elif qtype == "shortest_path":
        pairs = [(a, b) for a in ids for b in ids if a != b and kind[a] != "end"]
        rng.shuffle(pairs)
        for a, b in pairs:
            ans = primary.solve(scene, qtype, {"src": a, "dst": b})
            if ans is not None and int(ans) >= 2:
                out.append({"src": a, "dst": b})
            if len(out) >= k:
                break
    elif qtype == "in_degree":
        nodes = [n for n in ids if kind[n] != "start"]
        rng.shuffle(nodes)
        indeg = {n: sum(1 for e in scene["edges"] if e["dst"] == n) for n in nodes}
        if rng.random() < 0.65:  # most nodes have one arrow in; ask about merge points more often
            nodes.sort(key=lambda n: indeg[n] < 2)
        out = [{"node": n} for n in nodes]
    elif qtype in ("loop_member", "case_trace"):
        return []  # options are chosen together with the twin edit (twins.loop_pairs)
    return out[:k]
