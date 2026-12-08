"""`blindspot` command line: generate, validate, check, eval, report, samples, all.

A thin dispatcher over the generator (blindspot.generate), the gates
(blindspot.gates), the evaluator (blindspot.eval) and the report
(blindspot.report.build). Run `blindspot <command> --help` for details.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

FAMILIES = ("flowchart", "routemap", "floorplan", "mix", "all")
BASELINE_MODELS = ("oracle", "random")
QUICK_PAIRS = 24

EPILOG = """\
examples:
  blindspot all --quick                         # 24 twin pairs, oracle + random, report.html (no API key, no GPU)
  blindspot generate --family all --pairs 80 --seed 0 --out data/demo
  blindspot generate --family flowchart --sweep nodes --per-level 10 --out data/sweep_nodes
  blindspot validate data/demo
  blindspot eval data/demo --model oracle --model random --model ollama:gemma3:4b
  blindspot report data/demo data/sweep_nodes --out results/report.html
  blindspot samples data/demo --out data/samples

model specs: oracle | random | ollama:<model> | gemini:<model> | openai_compat:<model> | blind:<spec>
  ollama needs a running server (OLLAMA_HOST, default http://127.0.0.1:11434);
  gemini needs GEMINI_API_KEY; openai_compat needs BLINDSPOT_OPENAI_API_KEY (+ BLINDSPOT_OPENAI_BASE_URL).
"""


class CLIError(Exception):
    """A user-facing error: printed without a traceback, exit code 2."""


def say(msg="", **kw):
    print(msg, flush=True, **kw)


def _isatty():
    try:
        return sys.stdout.isatty()
    except Exception:
        return False


# --------------------------------------------------------------------------- snippet
def generate_snippet(family="all", pairs=1, seed=7, out="data/demo") -> str:
    return (
        "$ pip install .\n"
        f"$ blindspot generate --family {family} --pairs {pairs} --seed {seed} --out {out}\n"
        f"$ blindspot validate {out}\n"
        f"$ blindspot eval {out} --model oracle --model random\n"
        f"$ blindspot report {out} --out results/report.html\n"
        "# or everything at once, no API key needed:\n"
        "$ blindspot all --quick --out out"
    )


# --------------------------------------------------------------------------- progress
@contextlib.contextmanager
def _pair_progress(total, label="generate"):
    """Count make_pair calls inside build_set to show a progress line (no generator edits)."""
    from blindspot import generate as gen

    orig = gen.make_pair
    state = {"n": 0, "t0": time.time()}
    tty = _isatty()

    def wrapped(*a, **kw):
        state["n"] += 1
        n = state["n"]
        if tty:
            tot = f"/{total}" if total else ""
            print(f"\r[{label}] pair attempt {n}{tot}  {time.time() - state['t0']:.0f}s ", end="", flush=True)
        elif n % 10 == 0:
            say(f"[{label}] {n} pair attempts, {time.time() - state['t0']:.0f}s")
        return orig(*a, **kw)

    gen.make_pair = wrapped
    try:
        yield state
    finally:
        gen.make_pair = orig
        if tty and state["n"]:
            print("\r" + " " * 60 + "\r", end="", flush=True)


# --------------------------------------------------------------------------- generate
def cmd_generate(a) -> int:
    from blindspot import generate as gen

    out = Path(a.out)
    if a.sweep:
        fams = gen.FAMILY_SETS.get(a.family, [a.family])
        valid = sorted({d for f in fams for d in gen.SWEEP_DIALS[f]})
        if a.sweep not in valid:
            raise CLIError(f"--sweep {a.sweep!r} is not a dial of {a.family}; choose one of: {', '.join(valid)}")
        sweep = {"dial": a.sweep, "per_level": a.per_level}
        say(f"[generate] sweep '{a.sweep}' for {a.family}, {a.per_level} pairs per level, seed {a.seed} -> {out}")
    else:
        if a.pairs < 1:
            raise CLIError("--pairs must be at least 1")
        sweep = None
        say(f"[generate] {a.pairs} twin pairs of {a.family}, seed {a.seed} -> {out}")
    with _pair_progress(None if sweep else a.pairs):
        qtypes = [q.strip() for q in a.qtypes.split(",")] if a.qtypes else None
        funnel = gen.build_set(out, family=a.family, n_pairs=0 if sweep else a.pairs, seed=a.seed,
                               sweep=sweep, qtypes=qtypes, log=say)
    print_funnel(funnel)
    if funnel.get("kept", 0) == 0:
        raise CLIError("no task passed every gate; try another --seed or a larger --pairs")
    return 0


def cmd_invariance(a) -> int:
    from blindspot import invariance as inv

    kinds = tuple(k.strip() for k in a.kinds.split(",")) if a.kinds else inv.KINDS
    bad = [k for k in kinds if not inv.valid_kind(k)]
    if bad:
        raise CLIError(f"unknown variant kind(s) {bad}; choose from {', '.join(inv.KINDS)} or scan0..scan4")
    funnel = inv.build_invariance(a.dir, a.out, n_pairs=a.pairs, kinds=kinds, seed=a.seed, log=say)
    det = inv.determinism_check(a.out, a.dir, n=a.g8_pairs, seed=a.seed)
    funnel["g8"] = det
    Path(a.out, "funnel.json").write_text(json.dumps(funnel, indent=2, sort_keys=True), encoding="utf-8")
    say(f"[invariance] G8 on {det['checked_pairs']} rebuilt variant pairs: "
        f"{'pixel-identical' if det['pixel_identical'] else 'MISMATCH'}")
    if funnel.get("kept", 0) == 0:
        raise CLIError("no variant passed its gates")
    return 0 if det["pixel_identical"] else 1


def cmd_rescore(a) -> int:
    from blindspot.eval.metrics import summarise
    from blindspot.eval.runner import rescore
    log = {}
    for d in a.dirs:
        log[Path(d).name] = rescore(d, a.results, log=say)
        summarise(d, Path(a.results) / Path(d).name)
    if a.json:
        Path(a.json).write_text(json.dumps(log, indent=2), encoding="utf-8")
    return 0


def print_funnel(f, leaky=None):
    rb = f.get("rejected_by") or {}
    rej = ", ".join(f"{k}={v}" for k, v in rb.items() if v) or "none"
    say(f"  funnel: {f.get('generated')} generated -> {f.get('kept')} kept "
        f"({f.get('pairs_kept')} twin pairs); rejected: {rej}")
    if f.get("g7"):
        g = f["g7"]
        say(f"  G7 blind control ({g['model']}): {g['leaky']} leaky of {g['checked']} tasks")


# --------------------------------------------------------------------------- validate
def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _same_pixels(png_bytes, path: Path) -> bool:
    """True if two PNGs decode to exactly the same pixels (size, mode and every value)."""
    import io

    import numpy as np
    from PIL import Image

    if not png_bytes or not path.exists():
        return False
    a = Image.open(io.BytesIO(png_bytes))
    b = Image.open(path)
    if a.size != b.size or a.mode != b.mode:
        return False
    return bool(np.array_equal(np.asarray(a), np.asarray(b)))


def _sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


RENDER_PINS = ("matplotlib", "pillow", "numpy")


def render_env_drift(lock_path=None) -> list[str]:
    """Rendering libraries whose installed version differs from requirements-lock.txt.

    Pixel-exact regeneration of the shipped images needs the pinned versions (see README).
    Returns human-readable "name installed != locked" strings; empty when everything matches
    or when no lock file is available.
    """
    from importlib import metadata

    lock = Path(lock_path) if lock_path else Path(__file__).resolve().parents[1] / "requirements-lock.txt"
    if not lock.exists():
        return []
    pins = {}
    for line in lock.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if "==" in line and not line.startswith("#"):
            name, ver = line.split("==", 1)
            pins[name.strip().lower()] = ver.split(";")[0].strip()
    out = []
    for name in RENDER_PINS:
        want = pins.get(name)
        if not want:
            continue
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
        if have != want:
            out.append(f"{name} {have} != locked {want}")
    return out


def validate_set(set_dir, g8_fraction=0.10, g8_min=1, seed=0, log=say) -> dict:
    """Re-check a task set on disk. Returns a report dict; report["ok"] is False if a kept task fails.

    Every task: image present and sha256 matches the record; G1-G3 re-run on the stored
    scene; the primary solver's answer equals the stored answer. A sample of pairs is
    regenerated from its spec (this re-runs G1-G6); each image must be byte-identical or, across
    operating systems whose PNG encoders differ, decode to exactly the same pixels (G8).
    """
    from blindspot import gates as G
    from blindspot import generate as gen
    from blindspot.schema import read_jsonl
    from blindspot.solve import primary

    d = Path(set_dir)
    if not (d / "tasks.jsonl").exists():
        raise CLIError(f"{d} is not a task set (no tasks.jsonl). Create one with: blindspot generate --out {d}")
    tasks = list(read_jsonl(d / "tasks.jsonl"))
    scenes = {}
    if (d / "scenes.jsonl").exists():
        scenes = {r["id"]: r["scene"] for r in read_jsonl(d / "scenes.jsonl")}
    funnel = json.loads((d / "funnel.json").read_text(encoding="utf-8")) if (d / "funnel.json").exists() else None
    failures = []
    checked = {"image_sha": 0, "G1-G3": 0, "answer": 0}
    for t in tasks:
        tid = t["id"]
        img = d / t["image"]
        if not img.exists():
            failures.append((tid, "image", f"missing {t['image']}"))
            continue
        if t.get("sha256") and _sha(img) != t["sha256"]:
            failures.append((tid, "image", "sha256 of the png does not match the record"))
        checked["image_sha"] += 1
        sc, p = scenes.get(tid), t.get("params")
        if sc is None or p is None:
            failures.append((tid, "scene", "no stored scene/params to re-check"))
            continue
        for name, fn in (("G1", G.g1_truth), ("G2", G.g2_independent), ("G3", G.g3_unique)):
            ok, why = fn(sc, t["qtype"], p)
            if not ok:
                failures.append((tid, name, why))
        checked["G1-G3"] += 1
        sol = primary.solve(sc, t["qtype"], p)
        if sol is not None and str(sol) != t["answer"]:
            failures.append((tid, "answer", f"stored {t['answer']!r} but solver says {sol!r}"))
        checked["answer"] += 1
        bad = [k for k, v in (t.get("gates") or {}).items() if v is False or v == "leaky"]
        if [k for k in bad if k != "G7"]:
            failures.append((tid, "gates", f"record marks {bad} as failed"))

    # G8: regenerate a sample of pairs from their spec
    by_pair = {}
    for t in tasks:
        by_pair.setdefault(t["pair_id"], []).append(t)
    pairs = sorted(by_pair)
    n_s = min(len(pairs), max(g8_min, round(len(pairs) * g8_fraction))) if pairs else 0
    sample = sorted(random.Random(f"{seed}:validate-g8").sample(pairs, n_s)) if pairs else []
    g8_fail = []
    g8_level = {"bytes": 0, "pixels": 0}
    t0 = time.time()
    src_tasks = None
    for i, pid in enumerate(sample, 1):
        recs = by_pair[pid]
        if recs[0].get("variant"):  # invariance set: rebuild the variant from its source pair
            from blindspot import invariance as inv
            src_dir = Path((funnel or {}).get("source", ""))
            if src_tasks is None:
                src_tasks = {r["id"]: r for r in read_jsonl(src_dir / "tasks.jsonl")}
            again = inv.rebuild_pair(recs, src_dir, src_tasks)
            for r in recs:
                if again is None or r["id"] not in again:
                    g8_fail.append((r["id"], "variant not reproduced"))
                elif _sha_bytes(again[r["id"]]) == r.get("sha256"):
                    g8_level["bytes"] += 1
                elif inv.same_pixels(again[r["id"]], d / r["image"]):
                    g8_level["pixels"] += 1
                else:
                    g8_fail.append((r["id"], "rebuilt variant differs in pixels"))
            continue
        sp = recs[0].get("spec")
        if not sp:
            g8_fail.append((pid, "no spec in record"))
            continue
        res = gen.make_pair(sp["family"], sp["seed"], sp["req"], sp["qtype"], sp["style"], pid, recs[0].get("sweep"))
        again = {r["id"]: r for r in res.tasks}
        if len(again) != len(recs):
            why = res.rejected[-1].get("reason") if res.rejected else "pair not reproduced"
            g8_fail.append((pid, f"regenerated pair failed a gate: {why}"))
            continue
        for r in recs:
            a2 = again.get(r["id"])
            if a2 is None:
                g8_fail.append((r["id"], "regenerated pair lost this task"))
            elif a2.get("answer") != r.get("answer") or a2.get("question") != r.get("question"):
                g8_fail.append((r["id"], "regenerated question or answer differs"))
            elif a2.get("sha256") == r.get("sha256"):
                g8_level["bytes"] += 1
            elif _same_pixels(res.images.get(r["image"]), d / r["image"]):
                # Same pixels, different PNG encoding (zlib/libpng builds differ across OSes).
                g8_level["pixels"] += 1
            else:
                g8_fail.append((r["id"], "regenerated image differs in pixels"))
        if _isatty():
            print(f"\r[validate] G8 regenerating {i}/{len(sample)} pairs ", end="", flush=True)
    if _isatty() and sample:
        print("\r" + " " * 50 + "\r", end="", flush=True)
    # A pixel difference under different rendering-library versions is environment drift, not a
    # broken task: the stored image hash already matched above. Report it, but do not fail.
    drift = render_env_drift()
    g8_drift = [(i, w) for i, w in g8_fail if drift and "differs in pixels" in w]
    g8_fail = [(i, w) for i, w in g8_fail if (i, w) not in g8_drift]
    for pid, why in g8_fail:
        failures.append((pid, "G8", why))
    rep = {"set": str(d), "tasks": len(tasks), "pairs": len(pairs), "checked": checked,
           "g8_sample_pairs": len(sample), "g8_failures": len(g8_fail), "g8_seconds": round(time.time() - t0, 1),
           "g8_byte_identical": g8_level["bytes"], "g8_pixel_identical_only": g8_level["pixels"],
           "g8_env_drift": len(g8_drift), "env_drift": drift,
           "failures": [{"id": i, "check": c, "reason": r} for i, c, r in failures],
           "funnel": funnel, "ok": not failures and bool(tasks)}
    return rep


def print_validation(rep):
    say(f"[validate] {rep['set']}: {rep['tasks']} tasks in {rep['pairs']} twin pairs")
    if rep["funnel"]:
        print_funnel(rep["funnel"])
    c = rep["checked"]
    say(f"  re-checked: {c['image_sha']} image hashes, {c['G1-G3']} x G1-G3 (truth, independent solver, uniqueness), "
        f"{c['answer']} stored answers")
    say(f"  G8 determinism: {rep['g8_sample_pairs']} sampled pairs regenerated (re-runs G1-G6) in {rep['g8_seconds']}s: "
        f"{rep['g8_byte_identical']} images byte-identical, {rep['g8_pixel_identical_only']} pixel-identical "
        f"(same pixels, different PNG encoder build), {rep['g8_failures']} failed")
    if rep.get("g8_env_drift"):
        say(f"  WARN: {rep['g8_env_drift']} regenerated image(s) differ in pixels because the rendering libraries "
            f"are not the locked ones ({'; '.join(rep['env_drift'])}).")
        say("        The stored image hashes matched, so the shipped set is intact. For pixel-exact "
            "regeneration: pip install -r requirements-lock.txt (or use the Docker image).")
    if rep["failures"]:
        say(f"  FAIL: {len(rep['failures'])} problem(s):")
        for f in rep["failures"][:20]:
            say(f"    {f['id']}: {f['check']}: {f['reason']}")
        if len(rep["failures"]) > 20:
            say(f"    ... and {len(rep['failures']) - 20} more")
    elif not rep["tasks"]:
        say("  FAIL: the set has no tasks")
    else:
        say("  PASS: every kept task passed its re-check")


def run_g7(set_dir, spec, cache_root=None, log=say) -> dict:
    """G7 blind control: ask a text-only model every question; write gates.G7 and a leaky count."""
    from blindspot.eval.g7 import blind_control
    from blindspot.schema import read_jsonl, write_jsonl

    d = Path(set_dir)
    if not spec.startswith("blind:"):
        spec = "blind:" + spec
    check_models([spec])
    tasks = list(read_jsonl(d / "tasks.jsonl"))
    log(f"[G7] blind control with {spec} on {len(tasks)} tasks (question text only, no image)")
    cache_root = cache_root or os.environ.get("BLINDSPOT_CACHE", "results/cache")
    verdicts = blind_control(tasks, spec, cache_root=cache_root)
    leaky = 0
    for t in tasks:
        v = verdicts.get(t["id"], {}).get("verdict")
        t.setdefault("gates", {})["G7"] = v
        leaky += v == "leaky"
    write_jsonl(d / "tasks.jsonl", tasks)
    fp = d / "funnel.json"
    funnel = json.loads(fp.read_text(encoding="utf-8")) if fp.exists() else {}
    funnel["leaky"] = leaky
    funnel["g7"] = {"model": spec, "checked": len(tasks), "leaky": leaky, "tries": 1}
    fp.write_text(json.dumps(funnel, indent=2, sort_keys=True), encoding="utf-8")
    log(f"[G7] {leaky} of {len(tasks)} tasks are leaky (answerable without the image); "
        f"marked in tasks.jsonl gates.G7, count in funnel.json 'leaky'")
    return funnel["g7"]


def cmd_validate(a) -> int:
    if a.blind_model:
        run_g7(a.dir, a.blind_model)
    rep = validate_set(a.dir, g8_fraction=a.g8_fraction)
    print_validation(rep)
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=2), encoding="utf-8")
    return 0 if rep["ok"] else 1


# --------------------------------------------------------------------------- eval
def _ollama_specs(specs):
    from blindspot.eval.adapters import PREFIXES
    out = []
    for s in specs:
        inner = s[len("blind:"):] if s.startswith("blind:") else s
        if s.startswith("blind:") and inner.split(":", 1)[0] not in PREFIXES + ("oracle", "random"):
            inner = "ollama:" + inner
        if inner.startswith("ollama:"):
            out.append(inner[len("ollama:"):])
    return out


def check_models(specs):
    """Fail fast with a helpful message before any long run."""
    from blindspot.eval.adapters import make_adapter
    for s in specs:
        try:
            make_adapter(s)
        except ValueError as e:
            raise CLIError(f"{e}. Valid specs: oracle, random, ollama:<m>, gemini:<m>, openai_compat:<m>, blind:<spec>")
        inner = s[len("blind:"):] if s.startswith("blind:") else s
        if inner.startswith("gemini:") and not (os.environ.get("GEMINI_API_KEY")
                                                 or os.environ.get("BLINDSPOT_GEMINI_KEY_FILE")):
            raise CLIError(f"{s} needs an API key: set GEMINI_API_KEY (or BLINDSPOT_GEMINI_KEY_FILE). "
                           "To run without a key use --model oracle --model random.")
        if inner.startswith("openai_compat:") and not (os.environ.get("BLINDSPOT_OPENAI_API_KEY")
                                                        or os.environ.get("OPENAI_API_KEY")):
            raise CLIError(f"{s} needs BLINDSPOT_OPENAI_API_KEY (and BLINDSPOT_OPENAI_BASE_URL for a non-OpenAI endpoint).")
    models = _ollama_specs(specs)
    if models:
        import requests
        host = (os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
        if not host.startswith("http"):
            host = "http://" + host
        try:
            r = requests.get(f"{host}/api/tags", timeout=5)
            r.raise_for_status()
            have = {m.get("name") for m in r.json().get("models", [])}
        except Exception as e:  # noqa: BLE001
            raise CLIError(
                f"Ollama is not reachable at {host} ({type(e).__name__}).\n"
                "  Start it with `ollama serve` (or open the Ollama app), or point OLLAMA_HOST at it,\n"
                "  or run without a model: --model oracle --model random.")
        for m in models:
            if have and m not in have and f"{m}:latest" not in have:
                raise CLIError(f"Ollama at {host} does not have model {m!r}. Pull it with: ollama pull {m}")


def eval_set(set_dir, specs, results="results", limit=None, max_calls=None, sample=None, log=say,
             ids_file=None) -> dict:
    from blindspot.eval.metrics import summarise
    from blindspot.eval.runner import load_tasks, run, sample_ids

    d = Path(set_dir)
    if not (d / "tasks.jsonl").exists():
        raise CLIError(f"{d} is not a task set (no tasks.jsonl)")
    check_models(specs)
    ids = sample_ids(load_tasks(d), sample) if sample else None
    if ids_file:
        wanted = {ln.strip() for ln in Path(ids_file).read_text(encoding="utf-8").splitlines() if ln.strip()}
        ids = [i for i in (ids or [t["id"] for t in load_tasks(d)]) if i in wanted]
    stats = {}
    for spec in specs:
        log(f"[eval] {spec} on {d.name}")
        quiet = spec in BASELINE_MODELS
        st = run(d, spec, limit=limit, out_root=results, max_calls=max_calls, ids=ids,
                 log=None if quiet else log)
        stats[spec] = st
        extra = " (stopped by --max-calls budget)" if st.get("stopped_by_budget") else ""
        extra += " (ABORTED after repeated errors, see run.log)" if st.get("aborted") else ""
        acc = st.get("accuracy")
        log(f"  {st['adapter']}: {st['correct']}/{st['n']} correct"
            f" ({100 * acc:.1f}%)" if acc is not None else f"  {st['adapter']}: no tasks answered")
        if extra:
            log("  " + extra.strip())
    sm = summarise(d, Path(results) / d.name)
    return {"stats": stats, "summary": sm}


def print_summary(sm):
    lb = sm.get("leaderboard") or []
    if lb:
        say(f"  {'adapter':<34} {'accuracy':>9} {'twin acc':>9} {'n':>5}")
        for e in lb:
            acc = "n/a" if e["accuracy"] is None else f"{100 * e['accuracy']:.1f}%"
            tw = "n/a" if e["twin_accuracy"] is None else f"{100 * e['twin_accuracy']:.1f}%"
            say(f"  {e['adapter']:<34} {acc:>9} {tw:>9} {e['n']:>5}")
    g9 = sm.get("g9") or {}
    if g9:
        parts = []
        if "oracle" in g9:
            parts.append(f"oracle {100 * (g9['oracle']['accuracy'] or 0):.1f}%")
        if "random" in g9:
            r = g9["random"]
            lo, hi = r["chance_interval_correct"]
            parts.append(f"random {r['correct']}/{r['n']} correct, chance interval [{lo}, {hi}]")
        say(f"  G9 harness sanity: {'PASS' if g9.get('pass') else 'FAIL'} ({'; '.join(parts)})")


def cmd_eval(a) -> int:
    specs = [s for m in a.model for s in m.split(",") if s.strip()]
    res = eval_set(a.dir, specs, results=a.results, limit=a.limit, max_calls=a.max_calls, sample=a.sample,
                   ids_file=a.ids)
    print_summary(res["summary"])
    say(f"  results: {Path(a.results) / Path(a.dir).name}")
    return 0


# --------------------------------------------------------------------------- check
def cmd_check(a) -> int:
    from blindspot import generate as gen
    from blindspot.check import print_check, run_check

    set_dir = a.dir
    if not set_dir:
        shipped = Path("data/release")
        if (shipped / "tasks.jsonl").exists():
            set_dir = str(shipped)
        else:  # e.g. the Docker image, which ships no data: build and check a fresh quick set
            set_dir = str(Path(a.out) / "data" / "check")
            say(f"[check] no data/release here; generating a {QUICK_PAIRS}-pair set -> {set_dir}")
            gen.build_set(set_dir, family="all", n_pairs=QUICK_PAIRS, seed=0, log=lambda *_a, **_k: None)
    res = run_check(set_dir, out=a.out, mutation=a.mutation, g8_fraction=a.g8_fraction)
    print_check(res, say)
    say(f"  report: {Path(a.out) / 'check.json'}")
    return 0 if res["ok"] else 1


# --------------------------------------------------------------------------- report / samples
def cmd_report(a) -> int:
    from blindspot.report.build import build
    for d in a.dirs:
        if not (Path(d) / "tasks.jsonl").exists():
            raise CLIError(f"{d} is not a task set (no tasks.jsonl)")
    out = build(a.dirs, a.results, a.out, generate_snippet=generate_snippet(), recompute=True)
    say(f"[report] wrote {out}")
    return 0


def cmd_samples(a) -> int:
    from blindspot.generate import write_samples
    if not (Path(a.dir) / "tasks.jsonl").exists():
        raise CLIError(f"{a.dir} is not a task set (no tasks.jsonl)")
    paths = write_samples(a.dir, a.out)
    for p in paths:
        say(f"[samples] {p}")
    return 0


# --------------------------------------------------------------------------- all
def cmd_all(a) -> int:
    from blindspot import generate as gen
    from blindspot.report.build import build

    t0 = time.time()
    out = Path(a.out)
    name = a.name or ("quick" if a.quick else "set")
    set_dir = out / "data" / name
    results = out / "results"
    pairs = a.pairs or (QUICK_PAIRS if a.quick else 80)
    specs = [s.strip() for s in (a.models or ",".join(BASELINE_MODELS)).split(",") if s.strip()]
    check_models(specs + ([a.blind_model] if a.blind_model else []))

    say(f"== 1/5 generate: {pairs} twin pairs, family {a.family}, seed {a.seed} -> {set_dir}")
    with _pair_progress(pairs):
        funnel = gen.build_set(set_dir, family=a.family, n_pairs=pairs, seed=a.seed, log=say)
    if not funnel.get("kept"):
        raise CLIError("no task passed every gate")

    say("== 2/5 validate: re-run gates on disk, G8 determinism on a sample")
    g7 = run_g7(set_dir, a.blind_model, cache_root=results / "cache") if a.blind_model else None
    rep = validate_set(set_dir, g8_fraction=a.g8_fraction)
    print_validation(rep)

    say(f"== 3/5 eval: {', '.join(specs)}")
    res = eval_set(set_dir, specs, results=results, max_calls=a.max_calls, sample=a.sample)

    say("== 4/5 summarise")
    sm = res["summary"]
    print_summary(sm)

    extra_sets, v2 = [], {}
    if not a.no_v2:
        from blindspot import invariance as inv
        inv_dir, sop_dir = out / "data" / f"{name}_invariance", out / "data" / f"{name}_sop"
        n_inv = min(pairs, 12)
        say(f"== 4b invariance probes: {n_inv} source pairs redrawn (restyle, relayout, scan) -> {inv_dir}")
        fi = inv.build_invariance(set_dir, inv_dir, n_pairs=n_inv, seed=a.seed, log=say)
        fi["g8"] = inv.determinism_check(inv_dir, set_dir, n=min(4, fi.get("pairs_kept", 0)), seed=a.seed)
        (inv_dir / "funnel.json").write_text(json.dumps(fi, indent=2, sort_keys=True), encoding="utf-8")
        n_sop = max(6, pairs // 4)
        say(f"== 4c SOP case traces: {n_sop} multi-step twin pairs -> {sop_dir}")
        fs = gen.build_set(sop_dir, family="flowchart", n_pairs=n_sop, seed=a.seed, qtypes=["case_trace"],
                           g8_fraction=0.25, log=say)
        for d in (inv_dir, sop_dir):
            if (d / "tasks.jsonl").exists() and any(True for _ in open(d / "tasks.jsonl", encoding="utf-8")):
                eval_set(d, specs, results=results, max_calls=a.max_calls)
                extra_sets.append(d)
        v2 = {"invariance": {"kept": fi.get("kept"), "kept_pairs": fi.get("kept_pairs"), "g8": fi["g8"]},
              "sop": {"kept": fs.get("kept"), "pairs_kept": fs.get("pairs_kept"), "rejected_by": fs.get("rejected_by")}}

    say("== 5/5 report + samples")
    html = build([set_dir] + extra_sets, results, out / "report.html", generate_snippet=generate_snippet(),
                 recompute=False)
    samples = gen.write_samples(set_dir, out / "samples")
    secs = time.time() - t0
    g9 = sm.get("g9") or {}
    summary = {"set": str(set_dir), "funnel": {k: funnel.get(k) for k in ("generated", "kept", "pairs_kept", "rejected_by")},
               "validate_ok": rep["ok"], "g9_pass": g9.get("pass"), "g7": g7,
               "leaderboard": sm.get("leaderboard"), "report": str(html), "samples": samples, "v2": v2,
               "seconds": round(secs, 1)}
    (out / "run_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    bar = "=" * 64
    say(bar)
    say("Blindspot run complete")
    say(f"  task set : {set_dir}  ({funnel['kept']} tasks, {funnel['pairs_kept']} twin pairs)")
    rb = {k: v for k, v in (funnel.get("rejected_by") or {}).items() if v}
    say(f"  funnel   : {funnel['generated']} generated -> {funnel['kept']} kept; rejected {rb or 'none'}")
    if g7:
        say(f"  G7       : {g7['leaky']} of {g7['checked']} tasks leaky with {g7['model']}")
    say(f"  validate : {'PASS' if rep['ok'] else 'FAIL'} (G8 {rep['g8_sample_pairs'] - rep['g8_failures']}"
        f"/{rep['g8_sample_pairs']} pairs reproduced exactly)")
    say(f"  G9 sanity: {'PASS' if g9.get('pass') else 'FAIL'} (oracle must be 100%, random at chance)")
    if v2:
        say(f"  invariance: {v2['invariance']['kept']} redrawn tasks {v2['invariance']['kept_pairs']}; determinism "
            f"{'pixel-identical' if v2['invariance']['g8']['pixel_identical'] else 'MISMATCH'}")
        say(f"  SOP traces: {v2['sop']['kept']} multi-step tasks ({v2['sop']['pairs_kept']} twin pairs)")
    say(f"  report   : {Path(html).resolve()}")
    say(f"  samples  : {out / 'samples'}")
    say(f"  time     : {secs:.0f}s")
    say(bar)
    inv_ok = (not v2) or v2["invariance"]["g8"]["pixel_identical"]
    return 0 if (rep["ok"] and inv_ok and g9.get("pass", True) is not False) else 1


# --------------------------------------------------------------------------- parser
def build_parser():
    ap = argparse.ArgumentParser(
        prog="blindspot",
        description="Blindspot: a visual task factory. Generates diagram questions whose answers are "
                    "proven by code, validated by gates G1-G8, paired with answer-flipping twins, and "
                    "evaluates vision models on them.",
        epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", metavar="COMMAND")

    g = sub.add_parser("generate", help="build a task set on disk",
                       description="Build a task set: tasks.jsonl, public_tasks.jsonl, rejected.jsonl, funnel.json, img/.")
    g.add_argument("--family", choices=FAMILIES, default="all",
                   help="diagram family; mix = flowchart+routemap, all = all three (default: all)")
    g.add_argument("--pairs", type=int, default=50, help="number of twin pairs to keep (default: 50)")
    g.add_argument("--seed", type=int, default=0, help="master seed; same seed => byte-identical set (default: 0)")
    g.add_argument("--out", required=True, help="output directory for the task set")
    g.add_argument("--sweep", metavar="DIAL",
                   help="build a sweep set instead: vary one dial (e.g. nodes, crossings, lines, grid), hold the rest fixed")
    g.add_argument("--per-level", type=int, default=10, help="pairs per dial level for --sweep (default: 10)")
    g.add_argument("--qtypes", metavar="Q,...",
                   help="only these question types, e.g. case_trace (the multi-hop SOP question; flowchart only)")
    g.set_defaults(func=cmd_generate)

    iv = sub.add_parser("invariance", help="build answer-preserving variants (restyle, relayout, scan) of a set",
                        description="For each sampled pair of a kept set, draw the same diagrams again in another "
                                    "style, with a new layout (flowcharts) and as a simulated phone photo of a "
                                    "printout. Answers must not change. Writes a normal task set whose records carry "
                                    "'variant'. Re-runs the gates on re-rendered images and checks determinism.")
    iv.add_argument("dir", help="source task set directory (e.g. data/release)")
    iv.add_argument("--out", required=True, help="output directory (e.g. data/invariance)")
    iv.add_argument("--pairs", type=int, help="stratified subset of source pairs (default: all)")
    iv.add_argument("--kinds", metavar="K,...", help="variant kinds (default: restyle,relayout,scan); scan0,...,scan4 builds the scan-severity sweep")
    iv.add_argument("--seed", type=int, default=0, help="seed for the pair sample (default: 0)")
    iv.add_argument("--g8-pairs", type=int, default=8, help="variant pairs rebuilt for the determinism check (default: 8)")
    iv.set_defaults(func=cmd_invariance)

    v = sub.add_parser("validate", help="re-run the gates on an existing set (exit 1 if a kept task fails)",
                       description="Re-check every kept task (image hash, G1-G3, stored answer) and regenerate a "
                                   "sample of pairs to confirm determinism (G8). Exits 1 if any kept task fails.")
    v.add_argument("dir", help="task set directory")
    v.add_argument("--g8-fraction", type=float, default=0.10, help="fraction of pairs to regenerate for G8 (default 0.10)")
    v.add_argument("--blind-model", metavar="SPEC",
                   help="also run G7 blind control with this text-only model (e.g. ollama:gemma3:4b); "
                        "writes gates.G7 into tasks.jsonl and 'leaky' into funnel.json")
    v.add_argument("--json", metavar="PATH", help="write the validation report as JSON")
    v.set_defaults(func=cmd_validate)

    e = sub.add_parser("eval", help="ask one or more models every task of a set",
                       description="Evaluate adapters on a set. Writes <results>/<set>/<adapter>/responses.jsonl "
                                   "and <results>/<set>/summary.json. Real model calls are cached.",
                       epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    e.add_argument("dir", help="task set directory")
    e.add_argument("--model", action="append", required=True, metavar="SPEC",
                   help="adapter spec, repeatable or comma separated (oracle, random, ollama:<m>, gemini:<m>, "
                        "openai_compat:<m>, blind:<spec>)")
    e.add_argument("--limit", type=int, help="only the first N tasks (twins kept together)")
    e.add_argument("--max-calls", type=int, help="hard budget of uncached model calls per adapter")
    e.add_argument("--sample", type=int, help="stratified, pair-preserving subset of at most N tasks")
    e.add_argument("--results", default="results", help="results root (default: results)")
    e.add_argument("--ids", metavar="FILE", help="only the task ids listed in FILE (one per line)")
    e.set_defaults(func=cmd_eval)

    ck = sub.add_parser("check", help="one-command PASS/FAIL: integrity, determinism, twins, leakage, harness sanity",
                        description="Re-verify a task set end to end and print one line per check. Exit 1 on any "
                                    "failure. With no DIR it checks data/release, or builds a quick set if absent.")
    ck.add_argument("dir", nargs="?", help="task set directory (default: data/release, else a fresh quick set)")
    ck.add_argument("--out", default="out", help="where check.json is written (default: out)")
    ck.add_argument("--mutation", action="store_true", help="also run the mutation suite (needs a source checkout)")
    ck.add_argument("--g8-fraction", type=float, default=0.10, help="fraction of pairs regenerated for G8 (default 0.10)")
    ck.set_defaults(func=cmd_check)

    rs = sub.add_parser("rescore", help="re-parse stored model replies with the current parser (no new calls)")
    rs.add_argument("dirs", nargs="+", metavar="DIR", help="task set directories")
    rs.add_argument("--results", default="results", help="results root (default: results)")
    rs.add_argument("--json", metavar="PATH", help="write the per-adapter change counts as JSON")
    rs.set_defaults(func=cmd_rescore)

    r = sub.add_parser("report", help="build a static report.html from one or more evaluated sets")
    r.add_argument("dirs", nargs="+", metavar="DIR", help="task set directories (first is the main set)")
    r.add_argument("--out", default="results/report.html", help="output html (default: results/report.html)")
    r.add_argument("--results", default="results", help="results root (default: results)")
    r.set_defaults(func=cmd_report)

    s = sub.add_parser("samples", help="write contact sheets (3x3 per family + twin pairs)")
    s.add_argument("dir", help="task set directory")
    s.add_argument("--out", default="data/samples", help="output directory (default: data/samples)")
    s.set_defaults(func=cmd_samples)

    al = sub.add_parser("all", help="generate -> validate -> eval -> summarise -> report in one go",
                        description="End to end. With --quick: 24 twin pairs over all families, oracle + random "
                                    "baselines, no API key or GPU needed, a few minutes on a laptop.")
    al.add_argument("--quick", action="store_true", help=f"small set ({QUICK_PAIRS} pairs) and baseline models only")
    al.add_argument("--out", default="out", help="output directory (default: out)")
    al.add_argument("--models", metavar="SPEC,...", help="comma-separated adapter specs (default: oracle,random)")
    al.add_argument("--family", choices=FAMILIES, default="all", help="diagram family (default: all)")
    al.add_argument("--pairs", type=int, help=f"twin pairs (default: {QUICK_PAIRS} with --quick, else 80)")
    al.add_argument("--seed", type=int, default=0, help="master seed (default: 0)")
    al.add_argument("--name", help="set name (default: quick / set)")
    al.add_argument("--blind-model", metavar="SPEC", help="run G7 blind control with this text-only model (off by default)")
    al.add_argument("--max-calls", type=int, help="budget of uncached calls per model")
    al.add_argument("--sample", type=int, help="evaluate a stratified subset of at most N tasks")
    al.add_argument("--no-v2", action="store_true", help="skip the invariance probes and SOP case-trace set")
    al.add_argument("--g8-fraction", type=float, default=0.25, help="fraction of pairs regenerated for G8 (default 0.25)")
    al.set_defaults(func=cmd_all)
    return ap


def main(argv=None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    if not getattr(a, "func", None):
        ap.print_help()
        return 0
    try:
        return a.func(a)
    except CLIError as e:
        print(f"blindspot: error: {e}", file=sys.stderr, flush=True)
        return 2
    except KeyboardInterrupt:
        print("\nblindspot: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
