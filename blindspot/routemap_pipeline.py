"""Route-map pair pipeline: scene -> layout -> question -> twin -> gates."""
from __future__ import annotations

import random

from . import gates as G
from . import twins
from .questions import routemap as QR
from .render import routemap as RR
from .scenes import routemap as SR

QTYPES = QR.QTYPES
LEVELS = {
    "lines": [2, 3, 4, 5, 6],
    "stations": [4, 6, 8, 10, 12, 15],
    "interchanges": [1, 2, 3, 4, 5, 6, 8],
    "shape": ["straight", "curved"],
}
SWEEP_LEVELS = {
    "lines": [2, 3, 4, 5, 6],
    "stations": [4, 6, 8, 10, 12, 15],
    "interchanges": [2, 3, 4, 5, 6],
    "shape": ["straight", "curved"],
}
FIXED = {"lines": 3, "stations": 8, "interchanges": 3, "shape": "straight"}


DIFF_RANGE = {"easy": (8, 18), "medium": (19, 30), "hard": (31, 48)}


def sample_req(rng, qtype, diff=None):
    lo, hi = DIFF_RANGE[diff] if diff else (8, 48)
    for _ in range(200):
        lines = rng.choice(LEVELS["lines"])
        stations = rng.choice(LEVELS["stations"])
        if not (lo <= lines * stations <= hi) or (lines >= 5 and stations > 8):
            continue
        shape = rng.choice(LEVELS["shape"])
        max_i = lines * (lines - 1) // 2 if shape == "straight" else lines * (lines - 1)
        opts = [i for i in LEVELS["interchanges"] if lines - 1 <= i <= min(max_i, lines + 3)]
        if not opts:
            continue
        return {"lines": lines, "stations": stations, "interchanges": rng.choice(opts), "shape": shape}
    return dict(FIXED)


def normalise(req):
    """Sweeps vary one dial; keep the others feasible (interchanges >= lines - 1)."""
    r = dict(req)
    r["interchanges"] = max(r["interchanges"], r["lines"] - 1)
    if r["shape"] == "straight":
        r["interchanges"] = min(r["interchanges"], r["lines"] * (r["lines"] - 1) // 2)
    return r


def _scene(rng, req, qtype, retries):
    for _ in range(25):
        sc = SR.generate(rng, req["lines"], req["stations"], req["interchanges"], req["shape"], max_tries=150)
        if sc is None:
            retries["graph_infeasible"] = retries.get("graph_infeasible", 0) + 1
            continue
        try:
            lay = RR.build(sc)
        except RR.RMLayoutError:
            retries["layout_does_not_fit"] = retries.get("layout_does_not_fit", 0) + 1
            continue
        params = QR.sample_params(sc, qtype, rng)
        cands = list(twins.rm_candidates(sc, qtype, params, rng))
        if not cands:
            retries["no_answer_flipping_twin"] = retries.get("no_answer_flipping_twin", 0) + 1
            continue
        return sc, lay, cands
    return None


def _record(pid, sc, lay, qtype, p, q_text, ans, req, style, seed, edit, sweep, is_twin):
    tid = pid + ("-T" if is_twin else "")
    if qtype == "line_membership":
        choices = [ln["name"] for ln in sc["lines"]]
    else:
        choices = sorted({s["label"] for s in sc["stations"]}, key=str.lower)
    dials = {"lines": len(sc["lines"]), "stations": req["stations"], "interchanges": req["interchanges"],
             "shape": sc["shape"], "style": style}
    return {
        "id": tid, "family": "routemap", "qtype": qtype, "seed": seed, "dials": dials,
        "image": f"img/{tid}.png", "question": q_text, "answer": ans, "answer_type": QR.ANSWER_TYPE[qtype],
        "choices": choices, "twin_of": pid if is_twin else None, "twin": None if is_twin else pid + "-T",
        "edit": twins.rm_edit_str(edit), "pair_id": pid, "prior_answer": None, "sweep": sweep,
        "gates": {}, "sha256": None,
        "spec": {"family": "routemap", "seed": seed, "qtype": qtype, "req": req, "style": style},
        "params": p,
    }


def _static(sc, qtype, p, gates):
    for name, fn in (("G1", G.g1_truth), ("G2", G.g2_independent), ("G3", G.g3_unique)):
        ok, why = fn(sc, qtype, p)
        gates[name] = ok
        if not ok:
            return name, why
    return None


def _render_gates(sc, png, rec, style, gates):
    ok, why = G.g4_routemap(sc, rec)
    gates["G4"] = ok
    if not ok:
        return "G4", why
    ok, why = G.g5_routemap(sc, png, style, rec)
    gates["G5"] = ok
    if not ok:
        return "G5", why
    return None


def make_rm_pair(seed, req, qtype, style, pid, sweep=None, max_twin_tries=6):
    from .generate import PairResult
    res = PairResult()
    req = normalise(req)
    rng = random.Random(seed)
    got = _scene(rng, req, qtype, res.retries)
    if got is None:
        return res
    sc, lay, cands = got
    p = cands[0][0]
    q_text = QR.text(sc, qtype, p)
    base = _record(pid, sc, lay, qtype, p, q_text, cands[0][1], req, style, seed, cands[0][4], sweep, False)
    res.generated += 1
    fail = _static(sc, qtype, p, base["gates"])
    png = None
    if not fail:
        png, sha, rec = RR.render(sc, lay, style)
        base["sha256"] = sha
        fail = _render_gates(sc, png, rec, style, base["gates"])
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
        twin = _record(pid, tw, lay, qtype, tp, q_text, a1, req, style, seed, ed, sweep, True)
        res.generated += 1
        fail = _static(tw, qtype, tp, twin["gates"])
        tpng = None
        if not fail:
            if ed["op"] == "remove_station":
                tlay = RR.remove_station(lay, ed["station"])
            else:
                tlay = RR.relabel(lay, tw, [ed["station"], ed["other"]])
            tpng, tsha, trec = RR.render(tw, tlay, style)
            twin["sha256"] = tsha
            fail = _render_gates(tw, tpng, trec, style, twin["gates"])
            if not fail:
                ok, why = G.g6_twin(a0, a1, png, tpng, G.rm_edited_box(ed, rec, trec))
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
