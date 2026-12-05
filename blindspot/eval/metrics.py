"""Metrics over runner output (PLAN.md section 8). ``summarise`` writes results/<set>/summary.json.

Per adapter: accuracy (overall and by family / qtype / difficulty / style / labels),
twin accuracy (headline: both members of a pair correct / pairs), flip-blindness,
prior-capture rate, breaking points per sweep dial. Across adapters: blind gap,
G7 leaky bucket and G9 harness sanity.

G7 protocol tonight: one blind call per task at temperature 0 (``G7_TRIES = 1``), a
task is "leaky" when the blind model answers it correctly. PLAN.md's 3-try version
(leaky when >= 2 of 3 tries are right) is configurable through ``G7_TRIES`` /
``G7_MIN_CORRECT`` once the runner is run with several blind tries.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

from blindspot.schema import read_jsonl

from .adapters.baselines import chance_prob
from .parser import norm_label, same_answer

G7_TRIES = 1
G7_MIN_CORRECT = 1
BOOTSTRAP_N = 1000
BOOTSTRAP_SEED = 20261205
BASELINES = ("oracle", "random")
#: G9 random check: the observed count must lie in the central (1 - G9_ALPHA) Poisson-binomial
#: interval. 0.01 rather than 0.05 because the check is repeated on every set (one unlucky seed
#: in twenty sets would otherwise fail a correct harness).
G9_ALPHA = 0.01


# --------------------------------------------------------------------------- helpers
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def _acc(k, n):
    return round(k / n, 4) if n else None


def _bucket(rows):
    k = sum(1 for r in rows if r["correct"])
    lo, hi = wilson(k, len(rows))
    return {"n": len(rows), "correct": k, "accuracy": _acc(k, len(rows)), "ci95": [round(lo, 4), round(hi, 4)]}


def difficulty_of(task: dict) -> str:
    """Use the task's own 'difficulty' if present, else bucket the size dial."""
    if task.get("difficulty"):
        return str(task["difficulty"])
    # same buckets as blindspot.generate.difficulty (core), kept here so eval has no hard dependency
    d = task.get("dials") or {}
    if task.get("family") == "floorplan" or "grid" in d:
        g = d.get("grid")
        if not g:
            return "n/a"
        return "easy" if g <= 3 else "medium" if g == 4 else "hard"
    if task.get("family") == "routemap" or "stations" in d or "stations_per_line" in d:
        size = (d.get("lines") or 1) * (d.get("stations") or d.get("stations_per_line") or 0)
        cuts = (18, 30)
    else:
        size = d.get("nodes") or 0
        cuts = (10, 18)
    if not size:
        return "n/a"
    return "easy" if size <= cuts[0] else "medium" if size <= cuts[1] else "hard"


def poisson_binomial_interval(ps, alpha=0.05) -> tuple[int, int]:
    """Exact central (1-alpha) interval for the number of successes of independent Bernoulli(p_i)."""
    dist = np.zeros(len(ps) + 1)
    dist[0] = 1.0
    for p in ps:
        dist[1:] = dist[1:] * (1 - p) + dist[:-1] * p
        dist[0] *= (1 - p)
    cdf = np.cumsum(dist)
    lo = int(np.searchsorted(cdf, alpha / 2))
    hi = int(np.searchsorted(cdf, 1 - alpha / 2 - 1e-12))
    return lo, min(hi, len(ps))


# --------------------------------------------------------------------------- logistic fit
def _fit_logistic(x: np.ndarray, y: np.ndarray, l2: float = 1e-3):
    """MLE of P(correct) = sigmoid(b0 + b1 * z), z standardised x. Small ridge keeps it finite."""
    from scipy.optimize import minimize

    mu, sd = float(x.mean()), float(x.std()) or 1.0
    z = (x - mu) / sd

    def f(b):
        eta = b[0] + b[1] * z
        nll = np.sum(np.logaddexp(0, eta) - y * eta) + l2 * (b[0] ** 2 + b[1] ** 2) * len(y)
        p = 1 / (1 + np.exp(-eta))
        g = np.array([np.sum(p - y), np.sum((p - y) * z)]) + 2 * l2 * b * len(y)
        return nll, g

    res = minimize(f, np.zeros(2), jac=True, method="L-BFGS-B")
    b0, b1 = res.x
    # back to original units: logit = a + b * x
    b = b1 / sd
    a = b0 - b1 * mu / sd
    return float(a), float(b)


def _crossing(a, b, lo, hi):
    """Return (status, x50). status: crosses | above_50_throughout | below_50_throughout | flat."""
    pl = 1 / (1 + math.exp(-(a + b * lo)))
    ph = 1 / (1 + math.exp(-(a + b * hi)))
    if abs(b) < 1e-9:
        return ("above_50_throughout" if pl > 0.5 else "below_50_throughout" if pl < 0.5 else "flat"), None
    x50 = -a / b
    if lo <= x50 <= hi:
        return "crosses", x50
    if pl > 0.5 and ph > 0.5:
        return "above_50_throughout", None
    return "below_50_throughout", None


def _halving(a, b, lo, hi):
    """Dial value where the fitted accuracy falls to half its value at the easiest level, or None."""
    p0 = 1 / (1 + math.exp(-(a + b * lo)))
    if b >= 0 or p0 <= 0:
        return None
    target = p0 / 2
    xh = (math.log(target / (1 - target)) - a) / b
    return xh if lo <= xh <= hi else None


def breaking_point(xs, ys, n_boot: int = BOOTSTRAP_N, seed: int = BOOTSTRAP_SEED) -> dict:
    """Logistic fit of correctness vs dial value; 50% crossing with a seeded bootstrap 95% CI.

    "Never crosses" is reported as such (status above/below_50_throughout), with no
    invented crossing point. The CI is taken over the bootstrap resamples that cross
    inside the observed dial range; ``boot_cross_frac`` says how many did.
    """
    x = np.asarray(xs, float)
    y = np.asarray(ys, float)
    lo, hi = float(x.min()), float(x.max())
    levels = sorted(set(x.tolist()))
    per_level = []
    for v in levels:
        m = x == v
        k, n = int(y[m].sum()), int(m.sum())
        cl, ch = wilson(k, n)
        per_level.append({"value": v, "n": n, "correct": k, "accuracy": _acc(k, n),
                          "ci95": [round(cl, 4), round(ch, 4)]})
    out = {"range": [lo, hi], "levels": per_level, "n": int(len(x))}
    if len(levels) < 2:
        out.update(status="insufficient_levels", x50=None, ci95=None)
        return out
    a, b = _fit_logistic(x, y)
    status, x50 = _crossing(a, b, lo, hi)
    xh = _halving(a, b, lo, hi)
    out.update(status=status, intercept=round(a, 5), slope=round(b, 5),
               x50=None if x50 is None else round(x50, 3),
               fit_at_min=round(1 / (1 + math.exp(-(a + b * lo))), 4),
               fit_at_max=round(1 / (1 + math.exp(-(a + b * hi))), 4),
               x_half=None if xh is None else round(xh, 3))
    rng = np.random.default_rng(seed)
    crosses, halves = [], []
    for _ in range(n_boot):
        idx = rng.integers(0, len(x), len(x))
        xb, yb = x[idx], y[idx]
        if len(set(xb.tolist())) < 2:
            continue
        ab, bb = _fit_logistic(xb, yb)
        st, xc = _crossing(ab, bb, lo, hi)
        if st == "crosses":
            crosses.append(xc)
        xhb = _halving(ab, bb, lo, hi)
        if xhb is not None:
            halves.append(xhb)
    out["boot_n"] = n_boot
    out["boot_seed"] = seed
    out["boot_cross_frac"] = round(len(crosses) / n_boot, 4) if n_boot else None
    # a CI is only reported for a point estimate that exists inside the tested range
    out["ci95"] = ([round(float(np.percentile(crosses, 2.5)), 3), round(float(np.percentile(crosses, 97.5)), 3)]
                   if status == "crosses" and len(crosses) >= 20 else None)
    out["boot_half_frac"] = round(len(halves) / n_boot, 4) if n_boot else None
    out["x_half_ci95"] = ([round(float(np.percentile(halves, 2.5)), 3), round(float(np.percentile(halves, 97.5)), 3)]
                          if xh is not None and len(halves) >= 20 else None)
    return out


# --------------------------------------------------------------------------- loading
def load_results(results_dir: Path) -> dict[str, dict[str, dict]]:
    """{adapter name: {task id: response record}} for every adapter dir with responses.jsonl."""
    out = {}
    for d in sorted(Path(results_dir).iterdir()) if Path(results_dir).exists() else []:
        f = d / "responses.jsonl"
        if d.is_dir() and f.exists():
            rows = list(read_jsonl(f))
            if rows:
                out[rows[0]["model"]] = {r["id"]: r for r in rows}
    return out


# --------------------------------------------------------------------------- per adapter
def adapter_metrics(tasks: dict[str, dict], resp: dict[str, dict], n_boot: int = BOOTSTRAP_N,
                    fit_sweeps: bool = True) -> dict:
    # A call that errored (network, quota, bad key) says nothing about the model: it is reported
    # under "errors" and left out of every score. Unparseable replies still count as wrong.
    n_errors = sum(1 for i in tasks if i in resp and resp[i].get("error"))
    ids = [i for i in tasks if i in resp and not resp[i].get("error")]
    rows = [dict(resp[i], _t=tasks[i]) for i in ids]
    m = {"n": len(rows), "correct": sum(r["correct"] for r in rows),
         "unparseable": sum(1 for r in rows if r.get("parsed") is None),
         "errors": n_errors,
         "cached": sum(1 for r in rows if r.get("cached"))}
    m["accuracy"] = _acc(m["correct"], m["n"])
    m["ci95"] = [round(v, 4) for v in wilson(m["correct"], m["n"])]
    lat = [r["latency_s"] for r in rows if r.get("latency_s") is not None and not r.get("cached")]
    m["median_latency_s"] = round(float(np.median(lat)), 3) if lat else None

    def by(keyf):
        g = defaultdict(list)
        for r in rows:
            g[str(keyf(r["_t"]))].append(r)
        return {k: _bucket(v) for k, v in sorted(g.items())}

    m["by_family"] = by(lambda t: t.get("family"))
    m["by_qtype"] = by(lambda t: f'{t.get("family")}/{t.get("qtype")}')
    m["by_difficulty"] = by(difficulty_of)
    m["by_style"] = by(lambda t: (t.get("dials") or {}).get("style", "n/a"))
    m["by_labels"] = by(lambda t: (t.get("dials") or {}).get("labels", "n/a"))

    # twins
    pairs = defaultdict(list)
    for i in ids:
        pairs[tasks[i].get("pair_id") or i].append(i)
    full = {p: v for p, v in pairs.items() if len(v) == 2}
    both = sum(1 for v in full.values() if all(resp[i]["correct"] for i in v))
    flips = differ = 0
    for v in full.values():
        a, b = (tasks[i] for i in v)
        if same_answer(a["answer"], b["answer"], a):
            continue
        differ += 1
        pa, pb = resp[v[0]].get("parsed"), resp[v[1]].get("parsed")
        if pa is not None and pb is not None and same_answer(pa, pb, a):
            flips += 1
    m["twin"] = {"pairs": len(full), "both_correct": both, "twin_accuracy": _acc(both, len(full)),
                 "ci95": [round(v, 4) for v in wilson(both, len(full))],
                 "accuracy_on_paired_tasks": _acc(sum(resp[i]["correct"] for v in full.values() for i in v),
                                                  2 * len(full)),
                 "pairs_with_different_truth": differ, "flip_blind": flips,
                 "flip_blind_rate": _acc(flips, differ)}

    # prior capture (adversarial-label tasks)
    # only tasks where the drawn truth contradicts the prior can capture anything
    # (the generator now nulls prior_answer when it equals the truth; this filter stays as a guard)
    adv_all = [r for r in rows if r["_t"].get("prior_answer")]
    adv = [r for r in adv_all if not same_answer(r["_t"]["prior_answer"], r["_t"]["answer"], r["_t"])]
    cap = sum(1 for r in adv if r.get("parsed") is not None
              and norm_label(r["parsed"]) == norm_label(r["_t"]["prior_answer"]))
    m["prior_capture"] = {"n": len(adv), "captured": cap, "rate": _acc(cap, len(adv)),
                          "correct": sum(r["correct"] for r in adv),
                          "accuracy": _acc(sum(r["correct"] for r in adv), len(adv)),
                          "ci95": [round(v, 4) for v in wilson(cap, len(adv))],
                          "excluded_prior_equals_truth": len(adv_all) - len(adv)}

    # breaking points per sweep dial
    sweeps = defaultdict(lambda: ([], []))
    for r in rows:
        s = r["_t"].get("sweep")
        if s and isinstance(s.get("value"), (int, float)) and not isinstance(s.get("value"), bool):
            sweeps[s["dial"]][0].append(float(s["value"]))
            sweeps[s["dial"]][1].append(1.0 if r["correct"] else 0.0)
    m["breaking_points"] = {}
    for dial, (xs, ys) in sorted(sweeps.items()):
        if fit_sweeps:
            m["breaking_points"][dial] = breaking_point(xs, ys, n_boot=n_boot)
        else:
            bp = breaking_point(xs, ys, n_boot=0)
            bp.update(status="not_fitted", x50=None, ci95=None)
            m["breaking_points"][dial] = bp
    return m


# --------------------------------------------------------------------------- whole set
def summarise(set_dir, results_dir=None, n_boot: int = BOOTSTRAP_N, write: bool = True) -> dict:
    set_dir = Path(set_dir)
    results_dir = Path(results_dir) if results_dir else Path("results") / set_dir.name
    tasks = {t["id"]: t for t in read_jsonl(set_dir / "tasks.jsonl")}
    results = load_results(results_dir)
    funnel = None
    if (set_dir / "funnel.json").exists():
        funnel = json.loads((set_dir / "funnel.json").read_text(encoding="utf-8"))

    summary = {"set": set_dir.name, "n_tasks": len(tasks), "funnel": funnel,
               "protocol": {"temperature": 0, "calls_per_task": 1, "g7_tries": G7_TRIES,
                            "g7_min_correct": G7_MIN_CORRECT, "bootstrap_n": n_boot,
                            "bootstrap_seed": BOOTSTRAP_SEED},
               "adapters": {}}
    for name, resp in results.items():
        fit = name not in BASELINES
        summary["adapters"][name] = adapter_metrics(tasks, resp, n_boot=n_boot, fit_sweeps=fit)
        from .prompt import PROMPT_VERSION
        rv = {r.get("prompt_version") for r in resp.values() if r.get("prompt_version")}
        summary["adapters"][name]["prompt_version"] = rv.pop() if len(rv) == 1 else PROMPT_VERSION

    # failure modes (scene-graph attribution of every wrong answer) and invariance vs the source set
    from .diagnose import failure_modes, invariance_metrics, load_scenes
    scenes = load_scenes(set_dir)
    src = (funnel or {}).get("source")
    src_tasks = src_results = None
    if src and Path(src, "tasks.jsonl").exists():
        src_tasks = {t["id"]: t for t in read_jsonl(Path(src) / "tasks.jsonl")}
        src_results = load_results(results_dir.parent / Path(src).name)
    for name, resp in results.items():
        if name in BASELINES or name.startswith("blind:"):
            continue
        if scenes:
            summary["adapters"][name]["failure_modes"] = failure_modes(tasks, resp, scenes)
        if src_tasks is not None and name in (src_results or {}):
            summary["adapters"][name]["invariance"] = invariance_metrics(tasks, resp, src_tasks, src_results[name])

    # chance level of the whole set (what a uniform guesser expects)
    ps = [chance_prob(t) for t in tasks.values()]
    summary["chance_accuracy"] = round(float(np.mean(ps)), 4) if ps else None

    # blind gap + G7 leaky bucket
    g7 = {}
    for name, resp in results.items():
        if not name.startswith("blind:"):
            continue
        inner = name[len("blind:"):]
        ids = [i for i in tasks if i in resp]
        leaky = sorted(i for i in ids if resp[i]["correct"])
        cps = [chance_prob(tasks[i]) for i in ids]
        lo, hi = poisson_binomial_interval(cps) if cps else (0, 0)
        entry = {"n": len(ids), "leaky": len(leaky), "leaky_rate": _acc(len(leaky), len(ids)),
                 "leaky_ids": leaky, "blind_accuracy": _acc(len(leaky), len(ids)),
                 "chance_accuracy": round(float(np.mean(cps)), 4) if cps else None,
                 "chance_interval_correct": [lo, hi],
                 "above_chance": len(leaky) > hi, "tries": G7_TRIES}
        if inner in results:
            common = [i for i in ids if i in results[inner]]
            sa = sum(results[inner][i]["correct"] for i in common)
            sb = sum(resp[i]["correct"] for i in common)
            entry["blind_gap"] = _acc(sa - sb, len(common)) if common else None
            entry["blind_gap_n"] = len(common)
            summary["adapters"][inner]["blind_gap"] = entry["blind_gap"]
        g7[inner] = entry
    summary["g7"] = g7

    # G9 harness sanity
    g9 = {}
    if "oracle" in results:
        o = summary["adapters"]["oracle"]
        g9["oracle"] = {"accuracy": o["accuracy"], "n": o["n"], "pass": o["n"] > 0 and o["correct"] == o["n"]}
    if "random" in results:
        r = summary["adapters"]["random"]
        ids = [i for i in tasks if i in results["random"]]
        cps = [chance_prob(tasks[i]) for i in ids]
        lo, hi = poisson_binomial_interval(cps, alpha=G9_ALPHA)
        g9["random"] = {"accuracy": r["accuracy"], "n": r["n"], "correct": r["correct"],
                        "expected_accuracy": round(float(np.mean(cps)), 4) if cps else None,
                        "expected_correct": round(float(np.sum(cps)), 2),
                        "chance_interval_correct": [lo, hi], "alpha": G9_ALPHA,
                        "pass": lo <= r["correct"] <= hi}
    g9["pass"] = bool(g9) and all(v["pass"] for v in g9.values() if isinstance(v, dict))
    summary["g9"] = g9

    # leaderboard by twin accuracy (ties: plain accuracy)
    def key(n):
        a = summary["adapters"][n]
        return (a["twin"]["twin_accuracy"] or 0, a["accuracy"] or 0)
    summary["leaderboard"] = [
        {"adapter": n, "kind": ("baseline" if n in BASELINES or n.startswith("blind:") else "model"),
         "twin_accuracy": summary["adapters"][n]["twin"]["twin_accuracy"],
         "accuracy": summary["adapters"][n]["accuracy"], "n": summary["adapters"][n]["n"],
         "pairs": summary["adapters"][n]["twin"]["pairs"],
         "flip_blind_rate": summary["adapters"][n]["twin"]["flip_blind_rate"],
         "prior_capture_rate": summary["adapters"][n]["prior_capture"]["rate"],
         "unparseable": summary["adapters"][n]["unparseable"],
         "blind_gap": summary["adapters"][n].get("blind_gap")}
        for n in sorted(summary["adapters"], key=key, reverse=True)]

    if write:
        results_dir.mkdir(parents=True, exist_ok=True)
        with open(results_dir / "summary.json", "w", encoding="utf-8", newline="\n") as f:
            json.dump(summary, f, indent=2, sort_keys=False)
    return summary
