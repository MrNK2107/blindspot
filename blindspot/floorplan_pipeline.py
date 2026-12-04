"""Floor-plan pair pipeline: scene -> question -> twin -> gates."""
from __future__ import annotations

import random

from . import gates as G
from . import twins
from .questions import floorplan as QP
from .render import floorplan as FR
from .render import geom
from .scenes import floorplan as SP

QTYPES = QP.QTYPES
LEVELS = {"grid": [2, 3, 4, 5, 6], "doors": ["sparse", "medium", "dense"], "north": [0, 90, 180, 270],
          "names": ["distinct", "similar"]}
SWEEP_LEVELS = {"grid": [3, 4, 5, 6], "doors": ["sparse", "medium", "dense"], "north": [0, 90, 180, 270],
                "names": ["distinct", "similar"]}
FIXED = {"grid": 4, "doors": "medium", "north": 0, "names": "distinct"}
DIFF_GRID = {"easy": [2, 3], "medium": [4], "hard": [5, 6]}


def sample_req(rng, qtype, diff=None):
    grid = rng.choice(DIFF_GRID[diff] if diff else LEVELS["grid"])
    if grid == 2 and qtype == "adjacency":
        grid = 3
    north = rng.choice(LEVELS["north"]) if rng.random() < 0.75 else 0
    return {"grid": grid, "doors": rng.choice(LEVELS["doors"]), "north": north,
            "names": "similar" if rng.random() < 0.25 else "distinct"}


def _scene(rng, req, qtype, retries):
    for _ in range(30):
        sc = SP.generate(rng, req["grid"], req["grid"], req["doors"], req["north"], req["names"])
        if sc is None:
            retries["graph_infeasible"] = retries.get("graph_infeasible", 0) + 1
            continue
        params = QP.sample_params(sc, qtype, rng)
        cands = list(twins.fp_candidates(sc, qtype, params, rng))
        if not cands:
            retries["no_answer_flipping_twin"] = retries.get("no_answer_flipping_twin", 0) + 1
            continue
        return sc, cands
    return None


def _record(pid, sc, qtype, p, q_text, ans, req, style, seed, edit, sweep, is_twin):
    tid = pid + ("-T" if is_twin else "")
    dials = {"grid": sc["rows"], "rooms": len(sc["rooms"]), "doors": req["doors"], "north": sc["north"],
             "names": sc["names"], "style": style}
    return {
        "id": tid, "family": "floorplan", "qtype": qtype, "seed": seed, "dials": dials,
        "image": f"img/{tid}.png", "question": q_text, "answer": ans, "answer_type": QP.ANSWER_TYPE[qtype],
        "choices": sorted({r["label"] for r in sc["rooms"]}, key=str.lower),
        "twin_of": pid if is_twin else None, "twin": None if is_twin else pid + "-T",
        "edit": twins.fp_edit_str(edit), "pair_id": pid, "prior_answer": None, "sweep": sweep,
        "gates": {}, "sha256": None,
        "spec": {"family": "floorplan", "seed": seed, "qtype": qtype, "req": req, "style": style},
        "params": p,
    }


def _static(sc, qtype, p, gates):
    for name, fn in (("G1", G.g1_truth), ("G2", G.g2_independent), ("G3", G.g3_unique)):
        ok, why = fn(sc, qtype, p)
        gates[name] = ok
        if not ok:
            return name, why
    return None


def _render(sc, style, gates):
    try:
        png, sha, rec = FR.render(sc, style)
    except FR.FPLayoutError as ex:
        gates["G4"] = False
        return None, None, None, ("G4", str(ex))
    ok, why = G.g4_floorplan(sc, rec)
    gates["G4"] = ok
    if not ok:
        return png, sha, rec, ("G4", why)
    ok, why = G.g5_floorplan(sc, png, style, rec)
    gates["G5"] = ok
    if not ok:
        return png, sha, rec, ("G5", why)
    return png, sha, rec, None


def make_fp_pair(seed, req, qtype, style, pid, sweep=None, max_twin_tries=6):
    from .generate import PairResult
    res = PairResult()
    rng = random.Random(seed)
    got = _scene(rng, req, qtype, res.retries)
    if got is None:
        return res
    sc, cands = got
    p = cands[0][0]
    q_text = QP.text(sc, qtype, p)
    base = _record(pid, sc, qtype, p, q_text, cands[0][1], req, style, seed, cands[0][4], sweep, False)
    res.generated += 1
    fail = _static(sc, qtype, p, base["gates"])
    png = rec = None
    if not fail:
        png, sha, rec, fail = _render(sc, style, base["gates"])
        base["sha256"] = sha
    if fail:
        base.update(rejected_by=fail[0], reason=fail[1])
        res.rejected.append(base)
        if png:
            base["_img"] = f"img/rejected/{base['id']}.png"
            res.images[base["_img"]] = png
        return res
    tries = 0
    for p_c, a0, tw, a1, ed, tp in cands:
        if p_c != p:
            continue
        if tries >= max_twin_tries:
            break
        tries += 1
        twin = _record(pid, tw, qtype, tp, q_text, a1, req, style, seed, ed, sweep, True)
        res.generated += 1
        fail = _static(tw, qtype, tp, twin["gates"])
        tpng = None
        if not fail:
            tpng, tsha, trec, fail = _render(tw, style, twin["gates"])
            twin["sha256"] = tsha
            if not fail:
                if ed["op"] in ("add_door", "remove_door"):
                    d = next(x for x in (sc["doors"] + tw["doors"]) if x["id"] == ed["door"])
                    g0, g1 = FR.door_geom(tw if ed["op"] == "add_door" else sc, d)["gap"]
                    ed = dict(ed, gap_box=geom.bbox_of([g0, g1], FR.WALL_PX + 2))
                ok, why = G.g6_twin(a0, a1, png, tpng, G.fp_edited_box(ed, rec, trec))
                twin["gates"]["G6"] = ok
                if not ok:
                    fail = ("G6", why)
        if fail:
            twin.update(rejected_by=fail[0], reason=fail[1])
            res.rejected.append(twin)
            if tpng:
                twin["_img"] = f"img/rejected/{twin['id']}_try{tries}.png"
                res.images[twin["_img"]] = tpng
            continue
        base["edit"] = twin["edit"]
        base["gates"]["G6"] = True
        for r in (base, twin):
            r["gates"].setdefault("G7", None)
            r["gates"]["G8"] = None
        res.tasks = [base, twin]
        res.images[base["image"]] = png
        res.images[twin["image"]] = tpng
        res.scenes[base["id"]] = sc
        res.scenes[twin["id"]] = tw
        return res
    base.update(rejected_by="PAIR", reason="no twin passed all gates")
    res.rejected.append(base)
    return res
