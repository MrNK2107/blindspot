"""`blindspot check`: one command a judge can run and read as PASS / FAIL.

It re-verifies a task set end to end and prints one line per check, then an overall
verdict. Exit status 0 means every check passed, 1 means at least one failed.

Checks
  1. integrity   every kept task: image hash, G1-G3 re-run, stored answer == solver (validate)
  2. determinism a sample of pairs regenerated from spec is byte/pixel identical (G8)
  3. twins       every pair is exactly two tasks, same family/question type, different
                 stored answers and different images
  4. leakage     the public view (what a model sees) carries no answer, scene or gate data
  5. harness     oracle scores 100% and random lands inside its chance interval (G9)
  6. mutation    (optional, --mutation) every seeded defect is killed by the test suite
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

#: keys that must never appear in the record a model is shown
FORBIDDEN_PUBLIC_KEYS = ("answer", "scene", "params", "gates", "edit", "prior_answer", "spec", "truth")


def check_twins(tasks: list[dict]) -> dict:
    """Structural twin integrity: pairs of two, same family/qtype, answers and images differ."""
    pairs: dict[str, list[dict]] = {}
    for t in tasks:
        pairs.setdefault(t["pair_id"], []).append(t)
    problems = []
    for pid, recs in sorted(pairs.items()):
        if len(recs) != 2:
            problems.append(f"{pid}: {len(recs)} tasks in pair")
            continue
        a, b = recs
        if (a["family"], a["qtype"]) != (b["family"], b["qtype"]):
            problems.append(f"{pid}: twins differ in family/question type")
        if str(a["answer"]) == str(b["answer"]):
            problems.append(f"{pid}: twins have the same answer")
        if a.get("sha256") and a.get("sha256") == b.get("sha256"):
            problems.append(f"{pid}: twins have identical images")
    return {"pairs": len(pairs), "problems": problems}


def check_leakage(public: list[dict]) -> dict:
    bad = sorted({k for r in public for k in FORBIDDEN_PUBLIC_KEYS if k in r})
    return {"records": len(public), "forbidden_keys_found": bad}


def check_harness(set_dir, results, log) -> dict:
    """G9: oracle == 100%, random inside its chance interval."""
    from blindspot.cli import eval_set

    res = eval_set(set_dir, ["oracle", "random"], results=results, log=log)
    g9 = res["summary"].get("g9") or {}
    return {"pass": bool(g9.get("pass")), "g9": g9}


def run_mutation(root: Path, log) -> dict:
    script = root / "scripts" / "mutate.py"
    if not script.exists():
        return {"ran": False, "reason": "scripts/mutate.py not found (run from a source checkout)"}
    out = root / "out" / "check_mutation.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    p = subprocess.run([sys.executable, str(script), "--min-kill-rate", "1.0", "--json", str(out)],
                       cwd=str(root), capture_output=True, text=True)
    data = {}
    if out.exists():
        data = json.loads(out.read_text(encoding="utf-8"))
    return {"ran": True, "ok": p.returncode == 0, "seconds": round(time.time() - t0, 1),
            "killed": data.get("killed"), "total": data.get("total") or data.get("mutants")}


def run_check(set_dir, out="out", mutation=False, g8_fraction=0.10, log=print) -> dict:
    from blindspot.cli import CLIError, validate_set
    from blindspot.schema import read_jsonl

    d = Path(set_dir)
    if not (d / "tasks.jsonl").exists():
        raise CLIError(f"{d} is not a task set (no tasks.jsonl)")
    results = Path(out) / "check_results"
    rows: list[tuple[str, bool, str]] = []

    rep = validate_set(d, g8_fraction=g8_fraction, log=lambda *_a, **_k: None)
    c = rep["checked"]
    non_g8 = [f for f in rep["failures"] if f["check"] != "G8"]
    rows.append(("integrity", not non_g8 and bool(rep["tasks"]),
                 f"{rep['tasks']} tasks: {c['image_sha']} image hashes, {c['G1-G3']} x G1-G3, "
                 f"{c['answer']} stored answers re-solved"))
    det_ok = rep["g8_failures"] == 0 and rep["g8_sample_pairs"] > 0
    det = (f"{rep['g8_sample_pairs']} pairs regenerated: {rep['g8_byte_identical']} byte-identical, "
           f"{rep['g8_pixel_identical_only']} pixel-identical, {rep['g8_failures']} failed")
    if rep.get("g8_env_drift"):
        det += (f"; {rep['g8_env_drift']} not pixel-comparable because of library drift "
                f"({'; '.join(rep['env_drift'])}). Use requirements-lock.txt or Docker for pixel-exact")
        rows.append(("determinism", "WARN" if det_ok else False, det))
    else:
        rows.append(("determinism", det_ok, det))

    tasks = list(read_jsonl(d / "tasks.jsonl"))
    tw = check_twins(tasks)
    rows.append(("twins", not tw["problems"] and tw["pairs"] > 0,
                 f"{tw['pairs']} pairs, each two tasks with different answers and images"
                 + (f"; {len(tw['problems'])} problem(s), first: {tw['problems'][0]}" if tw["problems"] else "")))

    pub_path = d / "public_tasks.jsonl"
    if pub_path.exists():
        lk = check_leakage(list(read_jsonl(pub_path)))
        rows.append(("leakage", not lk["forbidden_keys_found"],
                     f"{lk['records']} public records"
                     + (f"; leaked keys: {', '.join(lk['forbidden_keys_found'])}" if lk["forbidden_keys_found"]
                        else ", no answer/scene/gate fields visible to a model")))
    else:
        rows.append(("leakage", True, "no public_tasks.jsonl in this set (skipped)"))

    h = check_harness(d, results, log=lambda *_a, **_k: None)
    g9 = h["g9"]
    parts = []
    if "oracle" in g9:
        parts.append(f"oracle {100 * (g9['oracle']['accuracy'] or 0):.1f}%")
    if "random" in g9:
        r = g9["random"]
        lo, hi = r["chance_interval_correct"]
        parts.append(f"random {r['correct']}/{r['n']} in chance interval [{lo}, {hi}]")
    rows.append(("harness (G9)", h["pass"], "; ".join(parts) or "no baseline results"))

    mut = None
    if mutation:
        mut = run_mutation(Path(__file__).resolve().parents[1], log)
        if mut.get("ran"):
            kt = f"{mut['killed']}/{mut['total']} killed" if mut.get("total") else "see out/check_mutation.json"
            rows.append(("mutation", bool(mut["ok"]), f"{kt} in {mut['seconds']}s"))
        else:
            rows.append(("mutation", False, mut["reason"]))

    def status(p):
        return p if isinstance(p, str) else ("PASS" if p else "FAIL")

    ok = all(status(r[1]) != "FAIL" for r in rows)
    result = {"set": str(d), "ok": ok,
              "checks": [{"name": n, "status": status(p), "pass": status(p) != "FAIL", "detail": t}
                         for n, p, t in rows],
              "failures": rep["failures"][:50]}
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / "check.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def print_check(result, say=print):
    say(f"blindspot check: {result['set']}")
    w = max(len(c["name"]) for c in result["checks"])
    for c in result["checks"]:
        say(f"  [{c['status']}] {c['name']:<{w}}  {c['detail']}")
    for f in result["failures"][:10]:
        say(f"      {f['id']}: {f['check']}: {f['reason']}")
    say(f"RESULT: {'PASS' if result['ok'] else 'FAIL'}")
