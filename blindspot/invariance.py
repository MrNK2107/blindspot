"""Invariance probes: the same diagram drawn differently, so the answer must NOT change.

Counterfactual twins test sensitivity (a one-element edit must flip the answer). Invariance probes
test the other half of reading structure: a change that leaves the graph alone must leave the answer
alone. A model that follows arrows keeps its answer; a model that keys on pixels, colours or layout
does not.

For each source pair (base + twin) we build up to three variant pairs, each again a base + twin, so
twin accuracy can be scored on the variants too:

  restyle   same scene and layout drawn in another visual style (clean / dark / sketch); built by
            re-running the deterministic pair pipeline with a different style, so every gate
            (G1-G6) runs again on the new images.
  relayout  flowcharts only: same scene, new node placement (layout direction flipped where it fits,
            else a fresh ordering); the twin's edited arrow is re-routed on the new layout; G1-G6 rerun.
  scan      the original PNGs "printed and photographed": paper margin, small rotation, perspective
            skew, uneven lighting, sensor noise, blur, downscale and JPEG compression. Base and twin get
            the identical degradation, so the only difference between them is still the edit.

Answers and question text are copied from the source and re-checked: a variant pair is kept only if
the regenerated pair has the same question and answers (restyle) or the solvers give the same answers
on the unchanged scene (relayout).
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import random
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from . import gates as G
from . import twins
from .render import draw, layout
from .render.styles import STYLE_NAMES
from .schema import public_view, read_jsonl, write_jsonl

KINDS = ("restyle", "relayout", "scan")
PAPER = (236, 232, 222)


# ------------------------------------------------------------------ scan degradation
def _perspective_coeffs(dst, src):
    """PIL PERSPECTIVE coefficients mapping output (dst) corners onto input (src) corners."""
    a = []
    b = []
    for (x, y), (u, v) in zip(dst, src):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b += [u, v]
    return np.linalg.solve(np.array(a, dtype=np.float64), np.array(b, dtype=np.float64)).tolist()


# scan severity levels for the scan sweep (kinds scan0..scan4); level 0 is a clean flat scan
SEVERITY = {
    "angle": [0.0, 1.0, 2.0, 3.5, 5.0],
    "skew": [0.0, 0.01, 0.02, 0.035, 0.05],
    "light_lo": [1.0, 0.92, 0.85, 0.75, 0.65],
    "noise": [0.0, 3.0, 6.0, 10.0, 15.0],
    "blur": [0.0, 0.4, 0.8, 1.3, 1.8],
    "scale": [1.0, 0.85, 0.7, 0.55, 0.42],
    "jpeg": [95, 70, 50, 30, 18],
}
SCAN_LEVELS = tuple(range(len(SEVERITY["angle"])))


def scan_params(seed: int, severity: int | None = None) -> dict:
    """Random moderate degradation (severity None), or a fixed level of the scan sweep (0-4)."""
    rng = np.random.default_rng(seed)
    if severity is not None:
        v = {k: lv[severity] for k, lv in SEVERITY.items()}
        return {
            "angle": float(v["angle"] * rng.choice([-1, 1])),
            "skew": [float(x) for x in rng.uniform(-v["skew"], v["skew"], size=8)] if v["skew"] else [0.0] * 8,
            "light": [float(x) for x in rng.uniform(v["light_lo"], 1.02 if severity else 1.0, size=4)],
            "noise": float(v["noise"]),
            "blur": float(v["blur"]),
            "scale": float(v["scale"]),
            "jpeg": int(v["jpeg"]),
            "noise_seed": int(rng.integers(0, 2**31 - 1)),
        }
    return {
        "angle": float(rng.uniform(1.0, 3.0) * rng.choice([-1, 1])),
        "skew": [float(x) for x in rng.uniform(-0.025, 0.025, size=8)],
        "light": [float(x) for x in rng.uniform(0.80, 1.02, size=4)],
        "noise": float(rng.uniform(4.0, 8.0)),
        "blur": float(rng.uniform(0.5, 0.9)),
        "scale": float(rng.uniform(0.72, 0.85)),
        "jpeg": int(rng.integers(35, 55)),
        "noise_seed": int(rng.integers(0, 2**31 - 1)),
    }


def scan_degrade(png: bytes, prm: dict) -> bytes:
    """Deterministic print-and-photograph simulation. Returns PNG bytes."""
    im = Image.open(io.BytesIO(png)).convert("RGB")
    w, h = im.size
    pad = int(0.05 * max(w, h))
    page = Image.new("RGB", (w + 2 * pad, h + 2 * pad), PAPER)
    page.paste(im, (pad, pad))
    page = page.rotate(prm["angle"], resample=Image.BICUBIC, expand=False, fillcolor=PAPER)
    W, H = page.size
    s = prm["skew"]
    dst = [(0, 0), (W, 0), (W, H), (0, H)]
    src = [(s[0] * W, s[1] * H), (W + s[2] * W, s[3] * H), (W + s[4] * W, H + s[5] * H), (s[6] * W, H + s[7] * H)]
    page = page.transform((W, H), Image.PERSPECTIVE, _perspective_coeffs(dst, src), Image.BICUBIC,
                          fillcolor=PAPER)
    arr = np.asarray(page).astype(np.float32)
    l0, l1, l2, l3 = prm["light"]
    gx = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
    gy = np.linspace(0.0, 1.0, H, dtype=np.float32)[:, None]
    light = (l0 * (1 - gx) * (1 - gy) + l1 * gx * (1 - gy) + l2 * gx * gy + l3 * (1 - gx) * gy)
    arr = arr * light[..., None]
    noise = np.random.default_rng(prm["noise_seed"]).normal(0.0, prm["noise"], size=arr.shape).astype(np.float32)
    arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
    out = Image.fromarray(arr, "RGB").filter(ImageFilter.GaussianBlur(prm["blur"]))
    out = out.resize((max(1, int(W * prm["scale"])), max(1, int(H * prm["scale"]))), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="JPEG", quality=prm["jpeg"])
    jpg = Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    buf = io.BytesIO()
    jpg.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


# ------------------------------------------------------------------ helpers
def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _variant_record(src, kind, detail, image_rel, sha, gates, style=None):
    pid = src["pair_id"] + "~" + kind
    is_twin = bool(src.get("twin_of"))
    r = copy.deepcopy(src)
    r["id"] = pid + ("-T" if is_twin else "")
    r["pair_id"] = pid
    r["twin_of"] = pid if is_twin else None
    r["twin"] = None if is_twin else pid + "-T"
    r["image"] = image_rel
    r["sha256"] = sha
    r["gates"] = gates
    r["variant"] = {"kind": kind, "of": src["id"], "detail": detail}
    if style:
        r["dials"] = dict(r["dials"], style=style)
    if kind == "scan":
        r["dials"] = dict(r["dials"], scan=True)
    return r


def _same_task(a, b):
    return a["question"] == b["question"] and a["answer"] == b["answer"]


def _regen(base):
    from .generate import make_pair
    sp = base["spec"]
    return make_pair(sp["family"], sp["seed"], sp["req"], sp["qtype"], sp["style"], base["pair_id"], base["sweep"])


# ------------------------------------------------------------------ variant builders
def restyle(base, twin, src_dir):
    from .generate import make_pair
    sp = base["spec"]
    style = STYLE_NAMES[(STYLE_NAMES.index(sp["style"]) + 1) % len(STYLE_NAMES)]
    res = make_pair(sp["family"], sp["seed"], sp["req"], sp["qtype"], style, base["pair_id"], base["sweep"])
    if len(res.tasks) != 2:
        return None, "restyled pair failed a gate"
    nb, nt = res.tasks
    if not (_same_task(nb, base) and _same_task(nt, twin)):
        return None, "restyled pair is not the same task"
    out = []
    for src, new in ((base, nb), (twin, nt)):
        png = res.images[new["image"]]
        out.append((src, png, dict(new["gates"]), style, f"style {sp['style']} -> {style}"))
    return out, None


def relayout(base, twin, src_dir):
    if base["family"] != "flowchart":
        return None, "relayout is flowchart-only"
    res = _regen(base)
    if len(res.tasks) != 2 or not res.extra:
        return None, "source pair did not regenerate"
    sc, tw = res.scenes[base["id"]], res.scenes[twin["id"]]
    ed = res.extra["edit"]
    from .generate import _check_render, _check_static
    rng = random.Random(f"relayout:{base['pair_id']}")
    flipped = "LR" if sc["layout"] == "TB" else "TB"
    tried = []
    cands = []  # (scene direction, layout or None, detail)
    for _ in range(4):
        cands.append((flipped, None, f"layout {sc['layout']} -> {flipped}"))
    cands.append((sc["layout"], mirror_layout(res.extra["lay"]), f"layout {sc['layout']} mirrored"))
    for direction, lay, detail in cands:
        sc2, tw2 = dict(sc, layout=direction), dict(tw, layout=direction)
        if lay is None:
            try:
                lay = layout.build(sc2, rng)
            except layout.LayoutError:
                tried.append(f"{direction}:no fit")
                continue
        tlay = twins.fc_twin_layout(lay, sc2, tw2, ed)
        if tlay is None:
            tried.append(f"{direction}:twin edge unroutable")
            continue
        tlay["crossings"] = layout.measure_crossings(tlay, tw2["edges"])
        style = base["spec"]["style"]
        png, _sha_b, rec = draw.render_flowchart(sc2, lay, style)
        tpng, _sha_t, trec = draw.render_flowchart(tw2, tlay, style)
        gb, gt = {}, {}
        fail = (_check_static(sc2, base["qtype"], base["params"], gb)
                or _check_render(sc2, png, rec, style, gb)
                or _check_static(tw2, twin["qtype"], twin["params"], gt)
                or _check_render(tw2, tpng, trec, style, gt))
        if fail:
            tried.append(f"{detail}:{fail[0]}")
            continue
        ok, why = G.g6_twin(base["answer"], twin["answer"], png, tpng, G.fc_edited_box(ed, rec, trec))
        if not ok:
            tried.append(f"{detail}:G6")
            continue
        gb["G6"] = gt["G6"] = True
        return [(base, png, gb, None, detail), (twin, tpng, gt, None, detail)], None
    return None, "no relayout passed the gates (" + ", ".join(tried[:4]) + ")"


def scan(base, twin, src_dir, severity=None):
    seed = int(_sha(f"scan:{base['pair_id']}".encode())[:8], 16)
    prm = scan_params(seed, severity)
    out = []
    pngs = []
    for src in (base, twin):
        png = scan_degrade((Path(src_dir) / src["image"]).read_bytes(), prm)
        pngs.append(png)
        g = {k: src["gates"].get(k) for k in ("G1", "G2", "G3")}
        lvl = "" if severity is None else f"level {severity}: "
        out.append([src, png, g, None, f"{lvl}scan angle {prm['angle']:.1f} deg, jpeg q{prm['jpeg']}, scale {prm['scale']:.2f}"])
    if pngs[0] == pngs[1]:
        return None, "scanned twins are identical"
    for o in out:
        o[2]["G6"] = True
    return [tuple(o) for o in out], None


def mirror_layout(lay):
    """Reflect a flowchart layout across its cross axis (TB: left<->right, LR: top<->bottom)."""
    m = copy.deepcopy(lay)
    W, H = lay["W"], lay["H"]
    if lay["direction"] == "TB":
        fx = lambda x, y: (round(W - x, 2), y)  # noqa: E731
    else:
        fx = lambda x, y: (x, round(H - y, 2))  # noqa: E731
    for n in m["nodes"].values():
        n["cx"], n["cy"] = fx(n["cx"], n["cy"])
    for e in m["edges"].values():
        e["points"] = [fx(x, y) for x, y in e["points"]]
        b = e.get("label_box")
        if b:
            (x0, y0), (x1, y1) = fx(b[0], b[1]), fx(b[2], b[3])
            e["label_box"] = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    return m


BUILDERS = {"restyle": restyle, "relayout": relayout, "scan": scan}


def builder(kind):
    """restyle | relayout | scan, or scan0..scan4 for a fixed level of the scan-severity sweep."""
    if kind in BUILDERS:
        return BUILDERS[kind]
    if kind.startswith("scan") and kind[4:].isdigit() and int(kind[4:]) in SCAN_LEVELS:
        lvl = int(kind[4:])
        return lambda b, t, d: scan(b, t, d, severity=lvl)
    raise KeyError(kind)


def valid_kind(kind) -> bool:
    try:
        builder(kind)
        return True
    except KeyError:
        return False


# ------------------------------------------------------------------ set builder
def pick_pairs(tasks, n_pairs, seed):
    """Stratified (family, qtype) pair-preserving subset of at most n_pairs base tasks."""
    bases = [r for r in tasks if not r.get("twin_of")]
    groups = {}
    for r in bases:
        groups.setdefault((r["family"], r["qtype"]), []).append(r)
    if n_pairs is None or n_pairs >= len(bases):
        return sorted(bases, key=lambda r: r["id"])
    rng = random.Random(f"{seed}:invariance")
    frac = n_pairs / len(bases)
    out = []
    for key in sorted(groups):
        g = sorted(groups[key], key=lambda r: r["id"])
        k = max(1, round(len(g) * frac))
        out += rng.sample(g, min(k, len(g)))
    return sorted(out, key=lambda r: r["id"])[:n_pairs]


def build_invariance(src_dir, out_dir, n_pairs=None, kinds=KINDS, seed=0, log=print):
    src_dir, out = Path(src_dir), Path(out_dir)
    (out / "img").mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    tasks = list(read_jsonl(src_dir / "tasks.jsonl"))
    by_id = {r["id"]: r for r in tasks}
    picked = pick_pairs(tasks, n_pairs, seed)
    kept, rejected = [], []
    funnel = {"source": str(src_dir).replace("\\", "/"), "source_pairs": len(picked),
              "attempted": {}, "kept_pairs": {}, "rejected": {}}
    for base in picked:
        twin = by_id[base["twin"]]
        for kind in kinds:
            if kind == "relayout" and base["family"] != "flowchart":
                continue
            funnel["attempted"][kind] = funnel["attempted"].get(kind, 0) + 1
            made, why = builder(kind)(base, twin, src_dir)
            if made is None:
                funnel["rejected"][kind] = funnel["rejected"].get(kind, 0) + 1
                rejected.append({"id": base["pair_id"] + "~" + kind, "variant_of": base["id"], "kind": kind,
                                 "reason": why})
                continue
            funnel["kept_pairs"][kind] = funnel["kept_pairs"].get(kind, 0) + 1
            for src, png, gates, style, detail in made:
                rid = src["pair_id"] + "~" + kind + ("-T" if src.get("twin_of") else "")
                rel = f"img/{rid}.png"
                (out / rel).write_bytes(png)
                gates.setdefault("G7", None)
                gates.setdefault("G8", None)
                rec = _variant_record(src, kind, detail, rel, _sha(png), gates, style)
                if kind[4:].isdigit():  # scan sweep: fit a breaking point along the severity dial
                    rec["sweep"] = {"dial": "scan", "value": int(kind[4:])}
                kept.append(rec)
    src_scenes = ({r["id"]: r["scene"] for r in read_jsonl(src_dir / "scenes.jsonl")}
                  if (src_dir / "scenes.jsonl").exists() else {})
    write_jsonl(out / "scenes.jsonl", [{"id": r["id"], "scene": src_scenes[r["variant"]["of"]]}
                                       for r in kept if r["variant"]["of"] in src_scenes])
    funnel["kept"] = len(kept)
    funnel["generated"] = 2 * sum(funnel["attempted"].values())
    funnel["pairs_kept"] = sum(funnel["kept_pairs"].values())
    funnel["rejected_by"] = {f"{k}": 2 * v for k, v in funnel["rejected"].items()}
    funnel["seconds"] = round(time.time() - t0, 1)
    write_jsonl(out / "tasks.jsonl", kept)
    write_jsonl(out / "public_tasks.jsonl", [public_view(_public(r)) for r in kept])
    write_jsonl(out / "rejected.jsonl", rejected)
    (out / "funnel.json").write_text(json.dumps(funnel, indent=2, sort_keys=True), encoding="utf-8")
    log(f"[invariance] {out}: {len(kept)} tasks from {len(picked)} source pairs in {funnel['seconds']}s; "
        f"kept_pairs={funnel['kept_pairs']} rejected={funnel['rejected']}")
    return funnel


def _public(r):
    r = dict(r)
    r.pop("params", None)
    v = dict(r.get("variant") or {})
    v.pop("of", None)  # the source id would hand over the source task's answer
    r["variant"] = v
    return r


def rebuild_pair(recs, src_dir, src_tasks):
    """Rebuild the PNGs of one variant pair from its source pair. Returns {id: png bytes} or None."""
    recs = sorted(recs, key=lambda r: r["id"])
    v = recs[0]["variant"]
    base = src_tasks[v["of"]] if not src_tasks[v["of"]].get("twin_of") else src_tasks[src_tasks[v["of"]]["twin_of"]]
    made, _ = builder(v["kind"])(base, src_tasks[base["twin"]], src_dir)
    if made is None:
        return None
    out = {}
    for s, png, *_rest in made:
        out[s["pair_id"] + "~" + v["kind"] + ("-T" if s.get("twin_of") else "")] = png
    return out


def same_pixels(png: bytes, path) -> bool:
    a = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    b = np.asarray(Image.open(path).convert("RGB"))
    return a.shape == b.shape and bool(np.array_equal(a, b))


def determinism_check(out_dir, src_dir, n=6, seed=0):
    """Rebuild n random variant pairs and compare pixels with the shipped PNGs (G8 for variants)."""
    out_dir, src_dir = Path(out_dir), Path(src_dir)
    kept = list(read_jsonl(out_dir / "tasks.jsonl"))
    src = {r["id"]: r for r in read_jsonl(src_dir / "tasks.jsonl")}
    by_pair = {}
    for r in kept:
        by_pair.setdefault(r["pair_id"], []).append(r)
    pairs = sorted(by_pair)
    sample = random.Random(f"{seed}:inv-g8").sample(pairs, min(n, len(pairs)))
    ok_all = True
    for pid in sample:
        again = rebuild_pair(by_pair[pid], src_dir, src)
        if again is None:
            ok_all = False
            continue
        for r in by_pair[pid]:
            if r["id"] not in again or not same_pixels(again[r["id"]], out_dir / r["image"]):
                ok_all = False
    return {"checked_pairs": len(sample), "pixel_identical": ok_all}
