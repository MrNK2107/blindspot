"""Build a task set on disk (see docs/CONTRACT.md).

Public entry points:
  make_pair(family, seed, req, qtype, pair_id) -> PairResult (pure function of its inputs)
  build_set(out_dir, family="flowchart", n_pairs=50, seed=0, sweep=None, styles=..., qtypes=None)
      -> funnel dict; writes tasks.jsonl, public_tasks.jsonl, rejected.jsonl, funnel.json,
         scenes.jsonl, diversity.json and img/.
"""
from __future__ import annotations

import hashlib
import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import gates as G
from . import twins
from .questions import flowchart as QF
from .render import draw, layout
from .render.styles import STYLE_NAMES
from .scenes import flowchart as SF
from .schema import public_view, write_jsonl

PREFIX = {"flowchart": "FC", "routemap": "RM", "floorplan": "FP"}
FAMILY_SETS = {"mix": ["flowchart", "routemap"], "all": ["flowchart", "routemap", "floorplan"]}
FAMILY_WEIGHT = {"flowchart": 2, "routemap": 1, "floorplan": 1}

# ------------------------------------------------------------------ dials
FC_LEVELS = {
    "nodes": [6, 8, 10, 12, 14, 16, 18, 20, 24, 28],
    "decisions": [0, 1, 2, 3, 4, 5, 6],
    "crossings": [0, 2, 4, 7, 10],
    "loops": [0, 1, 2, 3],
    "layout": ["TB", "LR"],
    "labels": ["neutral", "natural", "adversarial"],
}
FC_SWEEP_LEVELS = {
    "nodes": [6, 10, 14, 18, 22, 26, 30],
    "decisions": [0, 1, 2, 3, 4, 5, 6],
    "crossings": [0, 2, 4, 7, 10],
    "loops": [0, 1, 2, 3],
    "layout": ["TB", "LR"],
    "labels": ["neutral", "natural", "adversarial"],
}
FC_FIXED = {"nodes": 12, "decisions": 3, "loops": 1, "crossings": None, "layout": "TB", "labels": "natural"}
# sweeps hold the other dials at FIXED, except where a level would be unreachable
SWEEP_OVERRIDES = {("flowchart", "crossings"): {"nodes": 20, "decisions": 4, "loops": 1}}
CROSS_BAND = {0: (0, 0), 2: (1, 3), 4: (3, 5), 7: (6, 8), 10: (9, 12)}


def difficulty(rec):
    d = rec["dials"]
    if rec["family"] == "flowchart":
        n = d["nodes"]
        return "easy" if n <= 10 else ("medium" if n <= 18 else "hard")
    if rec["family"] == "floorplan":
        g = d["grid"]
        return "easy" if g <= 3 else ("medium" if g == 4 else "hard")
    n = d["lines"] * d["stations"]
    return "easy" if n <= 18 else ("medium" if n <= 30 else "hard")


@dataclass
class PairResult:
    tasks: list = field(default_factory=list)        # kept records (base, twin)
    rejected: list = field(default_factory=list)     # rejected records
    images: dict = field(default_factory=dict)       # relpath -> png bytes
    scenes: dict = field(default_factory=dict)       # id -> scene
    retries: dict = field(default_factory=dict)
    generated: int = 0
    extra: dict = field(default_factory=dict)        # flowchart: layouts + edit, for invariance re-renders


def _bump(d, k, n=1):
    d[k] = d.get(k, 0) + n


# ------------------------------------------------------------------ flowchart pair
def _fc_scene(rng, req, qtype, retries):
    target = req.get("crossings")
    band = CROSS_BAND.get(target) if target is not None else None
    max_layers = 20 if req["layout"] == "TB" else 9
    for _ in range(60):
        sc = SF.generate(rng, req["nodes"], req["decisions"], req["loops"], req["layout"], req["labels"],
                         max_layers=max_layers)
        if sc is None:
            _bump(retries, "graph_infeasible")
            continue
        try:
            lay = layout.build(sc, rng, target_crossings=target)
        except layout.LayoutError:
            _bump(retries, "layout_does_not_fit")
            continue
        if band and not (band[0] <= lay["crossings"] <= band[1]):
            _bump(retries, "crossings_off_target")
            continue
        if qtype == "loop_member":
            cands = list(twins.loop_candidates(sc, rng, lay=lay))
        elif qtype == "case_trace":
            cands = list(twins.trace_candidates(sc, rng, lay=lay))
        else:
            params = QF.sample_params(sc, qtype, rng)
            cands = list(twins.fc_candidates(sc, qtype, params, rng, lay=lay))
        if not cands:
            _bump(retries, "no_answer_flipping_twin")
            continue
        return sc, lay, cands
    return None


def _fc_record(pid, sc, lay, qtype, p, ans, req, style, seed, edit, sweep, is_twin):
    labels = sorted({n["label"] for n in sc["nodes"]}, key=str.lower)
    lab = {n["id"]: n["label"] for n in sc["nodes"]}
    choices = [lab[o] for o in p["options"]] if qtype in ("loop_member", "case_trace") else labels
    prior = None
    if sc["labels"] == "adversarial" and qtype == "next_step" and p.get("branch") and p["node"] in sc["prior"]:
        prior = sc["prior"][p["node"]][p["branch"]]
        # the prior is the commonsense answer for THIS task; when the drawn truth already
        # agrees with it (e.g. the twin of a swap_branch_labels edit) nothing can be captured
        if prior is not None and str(prior).strip().casefold() == str(ans).strip().casefold():
            prior = None
    tid = pid + ("-T" if is_twin else "")
    dials = {"nodes": len(sc["nodes"]), "decisions": sum(1 for n in sc["nodes"] if n["kind"] == "decision"),
             "crossings": lay["crossings"], "loops": req["loops"], "layout": sc["layout"],
             "labels": sc["labels"], "style": style}
    return {
        "id": tid, "family": "flowchart", "qtype": qtype, "seed": seed, "dials": dials,
        "image": f"img/{tid}.png", "question": QF.text(sc, qtype, p), "answer": ans,
        "answer_type": QF.ANSWER_TYPE[qtype], "choices": choices,
        "twin_of": pid if is_twin else None, "twin": None if is_twin else pid + "-T",
        "edit": twins.edit_str(edit), "pair_id": pid, "prior_answer": prior, "sweep": sweep,
        "gates": {}, "sha256": None,
        "spec": {"family": "flowchart", "seed": seed, "qtype": qtype, "req": req, "style": style},
        "params": p,
    }


def _check_static(sc, qtype, p, gates):
    for name, fn in (("G1", G.g1_truth), ("G2", G.g2_independent), ("G3", G.g3_unique)):
        ok, why = fn(sc, qtype, p)
        gates[name] = ok
        if not ok:
            return name, why
    return None


def _check_render(sc, png, rec, style, gates):
    ok, why = G.g4_flowchart(sc, rec)
    gates["G4"] = ok
    if not ok:
        return "G4", why
    ok, why = G.g5_flowchart(sc, png, style)
    gates["G5"] = ok
    if not ok:
        return "G5", why
    return None


def make_fc_pair(seed, req, qtype, style, pid, sweep=None, max_twin_tries=6):
    res = PairResult()
    rng = random.Random(seed)
    got = _fc_scene(rng, req, qtype, res.retries)
    if got is None:
        return res
    sc, lay, cands = got
    p, a0, _tw, _a1, ed0 = cands[0]
    base = _fc_record(pid, sc, lay, qtype, p, a0, req, style, seed, ed0, sweep, False)
    res.generated += 1
    fail = _check_static(sc, qtype, p, base["gates"])
    png = rec = None
    if not fail:
        png, sha, rec = draw.render_flowchart(sc, lay, style)
        base["sha256"] = sha
        fail = _check_render(sc, png, rec, style, base["gates"])
    if fail:
        base.update(rejected_by=fail[0], reason=fail[1])
        res.rejected.append(base)
        if png:
            base["_img"] = f"img/rejected/{base['id']}.png"
            res.images[base["_img"]] = png
        return res
    # twins: same question params as the base candidate set, first that passes everything
    tries = 0
    for p_c, a0_c, tw, a1, ed in cands:
        if p_c != p:
            continue
        if tries >= max_twin_tries:
            break
        tries += 1
        twin = _fc_record(pid, tw, lay, qtype, p, a1, req, style, seed, ed, sweep, True)
        res.generated += 1
        fail = _check_static(tw, qtype, p, twin["gates"])
        tpng = None
        if not fail:
            tlay = twins.fc_twin_layout(lay, sc, tw, ed)
            if tlay is None:
                fail = ("G6", "edited arrow cannot be routed on the fixed layout")
                twin["gates"]["G6"] = False
            else:
                tlay["crossings"] = layout.measure_crossings(tlay, tw["edges"])
                tpng, tsha, trec = draw.render_flowchart(tw, tlay, style)
                twin["sha256"] = tsha
                fail = _check_render(tw, tpng, trec, style, twin["gates"])
                if not fail:
                    ok, why = G.g6_twin(a0, a1, png, tpng, G.fc_edited_box(ed, rec, trec))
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
        res.extra = {"lay": lay, "tlay": tlay, "edit": ed}
        return res
    base.update(rejected_by="PAIR", reason="no twin passed all gates")
    res.rejected.append(base)
    return res


def make_pair(family, seed, req, qtype, style, pid, sweep=None):
    if family == "flowchart":
        return make_fc_pair(seed, req, qtype, style, pid, sweep)
    if family == "routemap":
        from . import routemap_pipeline
        return routemap_pipeline.make_rm_pair(seed, req, qtype, style, pid, sweep)
    if family == "floorplan":
        from . import floorplan_pipeline
        return floorplan_pipeline.make_fp_pair(seed, req, qtype, style, pid, sweep)
    raise ValueError(family)


# ------------------------------------------------------------------ sampling of requests
FC_DIFF_NODES = {"easy": [6, 8, 10], "medium": [12, 14, 16, 18], "hard": [20, 22, 24, 28]}


def sample_fc_req(rng, qtype, diff=None):
    nodes = rng.choice(FC_DIFF_NODES[diff] if diff else FC_LEVELS["nodes"])
    decisions = rng.choice([d for d in FC_LEVELS["decisions"] if d <= max(1, (nodes - 3) // 2)])
    labels = rng.choice(FC_LEVELS["labels"])
    if qtype == "loop_member":
        decisions = max(decisions, 1)
    if qtype == "case_trace":  # a multi-hop route needs room for 2+ decisions
        nodes = max(nodes, 10)
        decisions = max(decisions, 2 if nodes < 14 else 3)
    if labels == "adversarial":
        decisions = max(decisions, 2)
    loops = rng.choice([l for l in FC_LEVELS["loops"] if l <= min(decisions, 3)])
    if qtype == "loop_member":
        loops = max(loops, 1)
    layout_ = "LR" if (nodes <= 10 and rng.random() < 0.4) else "TB"
    xs = [0, 2] if nodes < 10 else ([0, 2, 4] if nodes < 16 else [0, 2, 4, 7])
    return {"nodes": nodes, "decisions": decisions, "loops": loops, "crossings": rng.choice(xs),
            "layout": layout_, "labels": labels}


def _diff_of(req, fam):
    if fam == "floorplan":
        return "easy" if req["grid"] <= 3 else ("medium" if req["grid"] == 4 else "hard")
    if fam == "flowchart":
        n = req["nodes"]
        return "easy" if n <= 10 else ("medium" if n <= 18 else "hard")
    n = req["lines"] * req["stations"]
    return "easy" if n <= 18 else ("medium" if n <= 30 else "hard")


def _family_api(family):
    if family == "flowchart":
        return QF.QTYPES, sample_fc_req, FC_FIXED, FC_SWEEP_LEVELS
    if family == "floorplan":
        from . import floorplan_pipeline as FPP
        return FPP.QTYPES, FPP.sample_req, FPP.FIXED, FPP.SWEEP_LEVELS
    from . import routemap_pipeline as RP
    return RP.QTYPES, RP.sample_req, RP.FIXED, RP.SWEEP_LEVELS


def plan(family, n_pairs, seed, sweep=None, styles=STYLE_NAMES, qtypes=None):
    """Deterministic list of pair specs (family, seed, req, qtype, style, sweep)."""
    fams = FAMILY_SETS.get(family, [family]) if isinstance(family, str) else list(family)
    wsum = sum(FAMILY_WEIGHT[f] for f in fams)
    specs = []
    for fi, fam in enumerate(fams):
        Q, sampler, fixed, levels = _family_api(fam)
        qs = list(qtypes or Q)
        if sweep:
            vals = sweep.get("values") or levels[sweep["dial"]]
            per = sweep.get("per_level", max(1, n_pairs // len(vals)))
            k = 0
            for v in vals:
                for j in range(per):
                    rng = random.Random(f"{seed}:{fam}:sweep:{sweep['dial']}:{v}:{j}")
                    q = qs[k % len(qs)]
                    req = dict(fixed)
                    req.update(SWEEP_OVERRIDES.get((fam, sweep["dial"]), {}))
                    if fam == "flowchart" and q == "loop_member":
                        req["loops"] = max(req["loops"], 1)
                    req[sweep["dial"]] = v
                    if fam == "flowchart":
                        if sweep["dial"] != "decisions":
                            req["decisions"] = min(req["decisions"], (req["nodes"] - 2) // 2)
                        req["loops"] = min(req["loops"], req["decisions"])
                        if q == "loop_member" and req["loops"] == 0:
                            q = qs[(k + 1) % len(qs)] if qs[(k + 1) % len(qs)] != "loop_member" else "next_step"
                    specs.append((fam, rng.getrandbits(31), req, q, styles[k % len(styles)],
                                  {"dial": sweep["dial"], "value": v}))
                    k += 1
        else:
            n_f = n_pairs * FAMILY_WEIGHT[fam] // wsum
            if fi == len(fams) - 1:
                n_f = n_pairs - sum(n_pairs * FAMILY_WEIGHT[f] // wsum for f in fams[:-1])
            for k in range(n_f):
                rng = random.Random(f"{seed}:{fam}:core:{k}")
                q = qs[k % len(qs)]
                diff = ("easy", "medium", "hard")[(k // len(qs)) % 3]
                style = styles[(k + k // (len(qs) * 3)) % len(styles)]
                specs.append((fam, rng.getrandbits(31), sampler(rng, q, diff), q, style, None))
    return specs


# ------------------------------------------------------------------ set builder
def build_set(out_dir, family="flowchart", n_pairs=50, seed=0, sweep=None, styles=STYLE_NAMES,
              qtypes=None, max_attempts_factor=3, g8_fraction=0.10, save_rejected_images=40, log=print):
    out = Path(out_dir)
    (out / "img").mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    styles = tuple(styles)
    target = n_pairs if not sweep else None
    specs = plan(family, n_pairs, seed, sweep, styles, qtypes)
    # extra specs to replace failed pairs (core mix only)
    kept, rejected, scenes = [], [], {}
    funnel = {"generated": 0, "rejected_by": {}, "kept": 0, "pairs_kept": 0, "retries": {}}
    counters = {}
    attempt = 0
    queue = list(specs)
    extra_k = 0
    saved_rej = 0
    seen_wl = set()
    while queue:
        fam, pseed, req, q, style, sw = queue.pop(0)
        prefix = PREFIX[fam]
        counters[prefix] = counters.get(prefix, 0) + 1
        pid = f"{prefix}-{seed % 1000:03d}{counters[prefix]:04d}"
        attempt += 1
        res = make_pair(fam, pseed, req, q, style, pid, sw)
        funnel["generated"] += res.generated
        for k, v in res.retries.items():
            _bump(funnel["retries"], k, v)
        if res.tasks:
            h = wl_hash(res.scenes[res.tasks[0]["id"]])
            if h in seen_wl:  # structural duplicate of a kept graph: replace it
                _bump(funnel["retries"], "duplicate_graph")
                res.tasks = []
            else:
                seen_wl.add(h)
        for r in res.rejected:
            _bump(funnel["rejected_by"], r["rejected_by"])
            rejected.append(r)
        for r in res.rejected:
            rel = r.pop("_img", None)
            r["image"] = None
            if rel and saved_rej < save_rejected_images:
                saved_rej += 1
                (out / "img" / "rejected").mkdir(exist_ok=True)
                (out / rel).write_bytes(res.images[rel])
                r["image"] = rel
        for rel, data in res.images.items():
            if not rel.startswith("img/rejected/") and res.tasks:
                (out / rel).write_bytes(data)
        if res.tasks:
            kept.extend(res.tasks)
            scenes.update(res.scenes)
            funnel["pairs_kept"] += 1
        elif target is None and attempt < len(specs) * max_attempts_factor:
            extra_k += 1  # sweep: retry the same level with a fresh seed
            rng = random.Random(f"{seed}:{fam}:sweep-extra:{extra_k}")
            queue.append((fam, rng.getrandbits(31), req, q, style, sw))
        elif target is not None and attempt < n_pairs * max_attempts_factor:
            extra_k += 1
            rng = random.Random(f"{seed}:{fam}:extra:{extra_k}")
            _Q, sampler, _f, _l = _family_api(fam)
            queue.append((fam, rng.getrandbits(31), sampler(rng, q, _diff_of(req, fam)), q, style, sw))
        if target is not None and funnel["pairs_kept"] >= target:
            break
    # G8 determinism on a sample of kept pairs
    pairs = sorted({r["pair_id"] for r in kept})
    rng = random.Random(f"{seed}:g8")
    n_s = max(1, round(len(pairs) * g8_fraction)) if pairs else 0
    sample = set(rng.sample(pairs, n_s)) if pairs else set()
    by_pair = {}
    for r in kept:
        by_pair.setdefault(r["pair_id"], []).append(r)
    drop = set()
    for pid in sorted(sample):
        recs = by_pair[pid]
        sp = recs[0]["spec"]
        res = make_pair(sp["family"], sp["seed"], sp["req"], sp["qtype"], sp["style"], pid, recs[0]["sweep"])
        again = {r["id"]: r for r in res.tasks}
        ok = len(again) == 2 and all(
            again.get(r["id"], {}).get("sha256") == r["sha256"]
            and _canon(again[r["id"]]) == _canon(r) for r in recs)
        for r in recs:
            r["gates"]["G8"] = ok
        if not ok:
            drop.add(pid)
    funnel["g8_checked_pairs"] = len(sample)
    if drop:
        for r in kept:
            if r["pair_id"] in drop:
                rr = dict(r, rejected_by="G8", reason="regeneration not byte-identical")
                rejected.append(rr)
                _bump(funnel["rejected_by"], "G8")
        kept = [r for r in kept if r["pair_id"] not in drop]
        funnel["pairs_kept"] -= len(drop)
    funnel["kept"] = len(kept)
    funnel["seconds"] = round(time.time() - t0, 1)
    funnel["family"] = family
    funnel["seed"] = seed
    funnel["sweep"] = sweep
    for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G8", "PAIR"):
        funnel["rejected_by"].setdefault(g, 0)
    write_jsonl(out / "tasks.jsonl", kept)
    write_jsonl(out / "public_tasks.jsonl", [public_view(_strip(r)) for r in kept])
    write_jsonl(out / "rejected.jsonl", rejected)
    write_jsonl(out / "scenes.jsonl", [{"id": k, "scene": v} for k, v in scenes.items() if k in {r["id"] for r in kept}])
    (out / "funnel.json").write_text(json.dumps(funnel, indent=2, sort_keys=True), encoding="utf-8")
    # remove images of dropped pairs
    for pid in drop:
        for suffix in ("", "-T"):
            f = out / "img" / f"{pid}{suffix}.png"
            if f.exists():
                f.unlink()
    div = diversity(out)
    (out / "diversity.json").write_text(json.dumps(div, indent=2, sort_keys=True), encoding="utf-8")
    log(f"[generate] {out}: kept {funnel['pairs_kept']} pairs ({funnel['kept']} tasks) from "
        f"{funnel['generated']} generated in {funnel['seconds']}s; rejected_by={funnel['rejected_by']}")
    return funnel


def _strip(r):
    r = dict(r)
    r.pop("params", None)
    sp = dict(r.get("spec") or {})
    r["spec"] = sp
    return r


def _canon(r):
    r = dict(r)
    r.pop("gates", None)
    return json.dumps(r, sort_keys=True)


# ------------------------------------------------------------------ diversity
def wl_hash(sc):
    import networkx as nx
    import warnings
    if sc["family"] == "flowchart":
        g = nx.DiGraph()
        for n in sc["nodes"]:
            g.add_node(n["id"], a=n["kind"])
        for e in sc["edges"]:
            g.add_edge(e["src"], e["dst"], a=e["label"] or "")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return nx.weisfeiler_lehman_graph_hash(g, node_attr="a", edge_attr="a", iterations=3)
    if sc["family"] == "floorplan":
        g = nx.Graph()
        for r in sc["rooms"]:
            g.add_node(r["id"], a=f"{r['r1'] - r['r0']}x{r['c1'] - r['c0']}")
        for d in sc["doors"]:
            g.add_edge(d["a"], d["b"], a="door")
        w = primary_fp_walls(sc)
        for a, b in w:
            if not g.has_edge(a, b):
                g.add_edge(a, b, a="wall")
        return nx.weisfeiler_lehman_graph_hash(g, node_attr="a", edge_attr="a", iterations=3) + f"|n{sc['north']}"
    g = nx.Graph()
    for st in sc["stations"]:
        g.add_node(st["id"])
    for ln in sc["lines"]:
        for a, b in zip(ln["stops"][:-1], ln["stops"][1:]):
            g.add_edge(a, b, a=ln["name"])
    return nx.weisfeiler_lehman_graph_hash(g, edge_attr="a", iterations=3)


def diversity(set_dir):
    import networkx as nx
    from PIL import Image
    import imagehash
    from .schema import read_jsonl

    set_dir = Path(set_dir)
    tasks = list(read_jsonl(set_dir / "tasks.jsonl"))
    scenes = {r["id"]: r["scene"] for r in read_jsonl(set_dir / "scenes.jsonl")} if (set_dir / "scenes.jsonl").exists() else {}
    hashes = {tid: wl_hash(sc) for tid, sc in scenes.items()}
    base_hashes = [h for t, h in hashes.items() if not t.endswith("-T")]
    ph = {}
    for r in tasks:
        with Image.open(set_dir / r["image"]) as im:
            ph[r["id"]] = imagehash.phash(im.convert("L"), hash_size=16)
    ids = sorted(ph)
    near = []
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = ids[i], ids[j]
            if a.replace("-T", "") == b.replace("-T", ""):
                continue  # twins are near-duplicates by design
            if ph[a] - ph[b] <= 8:
                near.append([a, b, int(ph[a] - ph[b])])
    cov = {}
    for r in tasks:
        key = f"{r['family']}|{r['qtype']}|{difficulty(r)}"
        cov[key] = cov.get(key, 0) + 1
    return {
        "tasks": len(tasks),
        "wl_unique_graphs": len(set(base_hashes)),
        "wl_base_graphs": len(base_hashes),
        "wl_unique_fraction": round(len(set(base_hashes)) / len(base_hashes), 4) if base_hashes else None,
        "phash_bits": 256,
        "phash_near_dup_threshold": 8,
        "phash_near_duplicate_pairs": len(near),
        "phash_near_duplicates": near[:50],
        "coverage": dict(sorted(cov.items())),
    }


# ------------------------------------------------------------------ convenience
SWEEP_DIALS = {"flowchart": ["nodes", "decisions", "crossings", "loops", "labels", "layout"],
               "routemap": ["lines", "stations", "interchanges", "shape"],
               "floorplan": ["grid", "doors", "north", "names"]}


def primary_fp_walls(sc):
    from .solve.primary import fp_wall_graph
    return sorted(fp_wall_graph(sc).edges())


def build_sweeps(root, family="flowchart", dials=None, per_level=10, seed=0, styles=STYLE_NAMES, log=print):
    """One task set per dial: <root>/sweep_<family>_<dial>/. Returns {dial: funnel}."""
    out = {}
    for d in dials or SWEEP_DIALS[family]:
        out[d] = build_set(Path(root) / f"sweep_{family}_{d}", family, 0, seed=seed,
                           sweep={"dial": d, "per_level": per_level}, styles=styles, log=log)
    return out


def write_samples(set_dir, out_dir="data/samples"):
    """3x3 contact sheet per family plus a twin-pair sheet; returns the written paths."""
    from .render.contact import contact_sheet
    from .schema import read_jsonl
    fams = sorted({r["family"] for r in read_jsonl(Path(set_dir) / "tasks.jsonl")})
    paths = []
    for fam in fams:
        paths.append(contact_sheet(set_dir, Path(out_dir) / f"{fam}_contact.png", family=fam))
        paths.append(contact_sheet(set_dir, Path(out_dir) / f"{fam}_twins.png", family=fam, twins=True,
                                   n=6, cols=2, cell=640))
    return [str(p) for p in paths]
