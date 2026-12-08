"""Build the GitHub Pages landing page (site/index.html) from the real results.

Usage: python scripts/build_site.py [OUT_DIR]   (default: site)

Every number on the page comes from results/release/summary.json and
results/hardprobe/summary.json; the exam pair comes from web/play/pairs.json.
"""
from __future__ import annotations

import html
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "web" / "site"
REPO = "https://github.com/MrNK2107/blindspot"
EXAM_PAIR = "FC-0260091"          # flowchart: start at "Minor?", answer flips with one edit

NAMES = {
    "oracle": "Oracle", "random": "Random guess",
    "claude-sonnet-5-5 (Claude Code subagents)": "Claude Sonnet 5.5",
    "gemini:gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite",
    "gemini:gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite",
    "ollama:gemma4:e4b": "Gemma 4 E4B", "ollama:gemma3:4b": "Gemma 3 4B",
}
SHORT = {"Claude Sonnet 5.5": "Claude Sonnet 5.5", "Gemma 3 4B": "Gemma 3 4B"}


def e(s) -> str:
    return html.escape(str(s))


def pct(x: float) -> str:
    return f"{x * 100:.1f}".rstrip("0").rstrip(".") + "%"


def load() -> tuple[dict, dict, dict]:
    summ = json.loads((ROOT / "results/release/summary.json").read_text(encoding="utf-8"))
    hard = json.loads((ROOT / "results/hardprobe/summary.json").read_text(encoding="utf-8"))
    pairs = json.loads((ROOT / "web/play/pairs.json").read_text(encoding="utf-8"))
    pair = next(p for p in pairs if p["pair"] == EXAM_PAIR)
    return summ, hard, pair


def rows(summ: dict) -> tuple[str, dict]:
    lb = {r["adapter"]: r for r in summ["leaderboard"] if r["adapter"] in NAMES}
    order = sorted(lb.values(), key=lambda r: (-r["twin_accuracy"]))
    out = []
    best = None
    for r in order:
        name = NAMES[r["adapter"]]
        ref = r["kind"] == "baseline"
        if not ref and best is None:
            best = r
        sample = r["n"] < 480
        sub = (f"{r['pairs']}-pair sample" if sample else f"all {r['pairs']} pairs") + (" · reference" if ref else "")
        meter = "".join(
            f'<i style="--f:{max(0.0, min(1.0, r["twin_accuracy"] * 10 - k)):.3f}"></i>' for k in range(10))
        gap = r["accuracy"] - r["twin_accuracy"]
        out.append(
            f'<div class="rw{" ref" if ref else ""}{" top" if r is best else ""}">'
            f'<div class="nm">{e(name)}<small>{e(sub)}</small></div>'
            f'<div class="m" role="img" aria-label="Twin score {pct(r["twin_accuracy"])}">{meter}</div>'
            f'<div class="v num" data-l="Twin"><b>{pct(r["twin_accuracy"])}</b></div>'
            f'<div class="v num" data-l="Single"><span>{pct(r["accuracy"])}</span></div>'
            f'<div class="v num gap" data-l="Same answer">'
            f'{pct(r["flip_blind_rate"]) if r["kind"] == "model" else "–"}</div></div>')
    head = ('<div class="rw head" aria-hidden="true"><div>Model</div><div>Twin score, 10 bubbles = 100%</div>'
            '<div class="v">Twin</div><div class="v">Single</div><div class="v">Same answer</div></div>')
    return head + "".join(out), lb


def dials(hard: dict) -> str:
    out = []
    for key, v in sorted(hard["levels"].items(), key=lambda kv: (kv[1]["both_correct"] == kv[1]["pairs"], kv[0])):
        fam, _, dial = key.replace("sweep_", "").partition("_")
        miss = v["both_correct"] < v["pairs"]
        bs = "".join('<i class="y"></i>' for _ in range(v["both_correct"])) + \
             "".join('<i class="n"></i>' for _ in range(v["pairs"] - v["both_correct"]))
        out.append(
            f'<div class="dl{" miss" if miss else ""}"><div class="nm">{e(fam)} · {e(dial)}'
            f'<small class="num">at {e(v["dial_value"])}</small></div>'
            f'<div class="bs" role="img" aria-label="{v["both_correct"]} of {v["pairs"]} pairs fully right">{bs}</div></div>')
    return "".join(out)


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "site")
    out.mkdir(parents=True, exist_ok=True)
    summ, hard, pair = load()
    table, lb = rows(summ)
    f = summ["funnel"]
    rej = f["rejected_by"]
    kept, gen = f["kept"], f["generated"]
    models = [r for r in lb.values() if r["kind"] == "model"]
    best = max(models, key=lambda r: r["twin_accuracy"])
    weak = min(models, key=lambda r: r["twin_accuracy"])
    rnd = lb["random"]
    n_dials = len(hard["levels"])
    missed = [k for k, v in hard["levels"].items() if v["both_correct"] < v["pairs"]]
    n_pairs = sum(v["pairs"] for v in hard["levels"].values())
    n_both = sum(v["both_correct"] for v in hard["levels"].values())

    a, b = pair["tasks"][0], pair["tasks"][1]
    exam = {
        "items": [{"choices": t["choices"], "answer": t["answer"]} for t in (a, b)],
        "stats": {
            "random": {"twin": rnd["twin_accuracy"]},
            "weak": {"name": NAMES[weak["adapter"]], "twin": weak["twin_accuracy"], "flip": weak["flip_blind_rate"]},
            "best": {"name": NAMES[best["adapter"]], "twin": best["twin_accuracy"]},
        },
    }
    question = a["question"].split(" End your reply")[0]
    q_html = e(question).replace("&quot;Minor?&quot;", "<b>&quot;Minor?&quot;</b>")

    def fig(t, k):
        return (f'<div class="item" data-item="{k}"><div class="no">{k + 1}<small>{"original" if k == 0 else "twin: one edit"}</small></div>'
                f'<div class="fig"><img src="play/{e(t["image"])}" alt="Flowchart {"original" if k == 0 else "twin"}: the arrows decide the answer" width="1024" height="330">'
                f'<span class="grade" data-grade="{k}"></span></div><ul class="opts" data-opts="{k}"></ul></div>')

    arrow = ('<svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" '
             'stroke-linejoin="round" aria-hidden="true"><path d="M10 38L38 10M16 10h22v22"/></svg>')
    arrow_r = ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" '
               'stroke-linejoin="round" aria-hidden="true"><path d="M4 12h15M13 6l6 6-6 6"/></svg>')

    page = f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Blindspot: can a vision model follow a diagram?</title>
<meta name="description" content="Twin-pair tests show whether vision models follow diagrams or only describe them. Live results, breaking points and an in-browser playground.">
<meta name="theme-color" content="#D9390F">
<link rel="preload" href="fonts/big.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="site.css">
</head>
<body class="on-ink-top">
<a class="skip" href="#results">Skip to results</a>
<div class="track" aria-hidden="true"></div>
<main>

<header class="ink on-ink">
  <div class="mast">
    <span class="logo">Blindspot</span>
    <div class="f hide-s"><span class="mono">{e(summ["set"])}</span><small>Set</small></div>
    <div class="f"><span class="mono">{summ["n_tasks"]} tasks · {summ["funnel"]["pairs_kept"]} twin pairs</span><small>Form</small></div>
    <div class="f hide-s"><span class="mono">Track 2 · PANGnovates</span><small>Innodata AI Hackathon 2026</small></div>
    <a href="play/">Playground</a><a href="{REPO}">Code</a>
  </div>
  <div class="hero">
    <h1>Describing a diagram is easy. <span class="circ">Following<svg viewBox="0 0 300 100" preserveAspectRatio="none" aria-hidden="true"><path pathLength="1" d="M12 58C6 22 90 6 168 8c92 2 134 22 126 48-8 28-92 40-180 38C52 92 8 78 16 50 22 30 60 18 110 14"/></svg></span> it is the test.</h1>
    <p class="sub">Every task has a <b>twin</b>: the same diagram with one arrow changed so the answer flips. A model scores only if it gets both. Guessing earns nothing.</p>
    <div class="cta"><a class="btn" href="play/">Test your own model {arrow_r}</a><a class="lnk" href="#exam">Or take the two-question exam first</a></div>

    <div class="exam" id="exam">
      <div class="exam-head"><h2>Twin exam · 1 pair</h2><p class="rule">Same question, two diagrams. Mark one bubble per diagram. It grades when both are marked.</p></div>
      <p class="q">{q_html}</p>
      <div class="pair">{fig(a, 0)}{fig(b, 1)}</div>
      <p class="hint">Tip: the arrows decide it, not the labels.</p>
      <div class="verdict" aria-live="polite"><div class="score num"></div><p class="v1"></p><p class="v2 rest"></p><p class="rest"><button type="button" data-reset>Fresh sheet</button> · or <a href="play/">run a real model on {summ["funnel"]["pairs_kept"]} pairs</a></p></div>
    </div>
  </div>
</header>

<section class="pg" id="results">
  <div class="sh"><h2>Single questions flatter. Twins don't.</h2>
    <p>{e(NAMES[weak["adapter"]])} gets {pct(lb[weak["adapter"]]["accuracy"])} of single questions right but only {pct(weak["twin_accuracy"])} of pairs. The twin score is what is left once guessing and priors are removed.</p></div>
  <div class="rows">{table}</div>
  <p class="foot">Twin = both members of a pair right. Single = per-question accuracy. Same answer = on pairs whose truth flipped, how often the model gave both diagrams the same answer. Claude and Gemini rows are samples of the release set, with the pair counts shown; Claude ran through Claude Code subagents, so no temperature control. Intervals and every limit are in the <a href="release/report.html">full report</a>.</p>
</section>

<div class="ink-band on-ink">
  <div class="sh"><h2>Where the best one breaks</h2>
    <p>{e(NAMES[best["adapter"]])} on the hardest level of each of {n_dials} difficulty dials: {n_both} of {n_pairs} pairs fully right. It drops pairs on {len(missed)} dials, and nowhere else.</p></div>
  <div class="dials">{dials(hard)}</div>
  <div class="legend" aria-hidden="true"><span><i class="y"></i>pair fully right</span><span><i class="n"></i>pair missed</span></div>
  <p class="band-note">This is a probe of 4–8 pairs per dial, not the release set, so read it as where to look, not as a ranking. The release set is close to ceiling for a model this strong; the dials are where it separates.</p>
</div>

<section class="pg" id="gates">
  <div class="sh"><h2>Every task is audited before it counts</h2>
    <p>Answers come from two independent solvers. Nine gates reject anything ambiguous, mis-rendered or leaky.</p></div>
  <div class="tape" role="img" aria-label="{gen} generated, {kept} kept, {gen - kept} rejected">
    <div class="k" style="flex:{kept}">{kept} kept</div>
    <div class="x" style="flex:{rej.get('G6', 0)}">G6</div><div class="x" style="flex:{rej.get('G4', 0)}"></div><div class="x" style="flex:{rej.get('PAIR', 0)}"></div>
  </div>
  <div class="tape-key">
    <div><b class="num">{gen} generated</b>Seeded generation across flowcharts, route maps and floor plans.</div>
    <div><b class="num">G6 ×{rej.get("G6", 0)} · G4 ×{rej.get("G4", 0)} · pair ×{rej.get("PAIR", 0)}</b>Twin answer did not differ or the pixel change leaked outside the edit; render audit failures; broken pairs.</div>
    <div><b class="num">{kept} kept</b>{summ["funnel"]["pairs_kept"]} twin pairs. Mutation testing catches 30 of 30 deliberately broken gates.</div>
  </div>
</section>

<section class="pg" id="go">
  <div class="sh"><h2>Check it yourself</h2><p>Nothing here asks for trust. Run a model, open every number, or re-derive the tasks.</p></div>
  <nav class="doors" aria-label="Explore">
    <a class="door" href="play/"><span class="k num">A</span><h3>Playground<span class="tag">your key stays in the tab</span></h3>{arrow}<p>Paste a key, pick Gemini, OpenAI-compatible, Claude or local Ollama, and run 10 to 240 pairs. Calls go from your browser to your provider.</p></a>
    <a class="door" href="release/report.html"><span class="k num">B</span><h3>Release report</h3>{arrow}<p>{summ["n_tasks"]} tasks, breaking-point curves, invariance probes, SOP case traces, scan severity, failure modes and limits.</p></a>
    <a class="door" href="report/report.html"><span class="k num">C</span><h3>Fresh report<span class="tag">rebuilt every push</span></h3>{arrow}<p>The quick run regenerated by CI from scratch with oracle and random baselines: proof the pipeline runs end to end.</p></a>
    <a class="door" href="{REPO}"><span class="k num">D</span><h3>Code and Docker</h3>{arrow}<p>Open source. <span class="mono">blindspot check</span> re-derives twins, leakage, harness and mutants in the standard judge container.</p></a>
  </nav>
</section>

<footer class="sign"><div><b>Team PANGnovates</b>Innodata AI Hackathon 2026 · Track 2 · Visual Task Factory</div><div>Page built from <span class="mono">results/release/summary.json</span>. Fonts: Big Shoulders Display, Schibsted Grotesk, Martian Mono.</div></footer>
</main>
<script id="exam-data" type="application/json">{json.dumps(exam)}</script>
<script src="site.js"></script>
</body></html>
"""
    (out / "index.html").write_text(page, encoding="utf-8")
    shutil.copy(SRC / "site.css", out / "site.css")
    shutil.copy(SRC / "site.js", out / "site.js")
    shutil.copytree(SRC / "fonts", out / "fonts", dirs_exist_ok=True)
    print(f"wrote {out / 'index.html'}")


if __name__ == "__main__":
    main()
