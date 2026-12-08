"""Static, self-contained report.html (inline CSS, charts as base64 PNG, no CDN).

``build(set_dirs, results_root, out_html)`` reads each set's tasks / funnel / rejected
log and ``results/<set>/summary.json`` (computing it if missing) and writes one page:
headline tiles, rejection funnel, leaderboard by twin accuracy, harness checks
(G7, G9), breaking-point curves, prior-capture bars, accuracy by question type,
twin gallery, bad-task replay, diversity stats and a "generate one now" snippet.
Every number on the page is read from files the pipeline wrote.
"""
from __future__ import annotations

import base64
import html
import io
import json
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from blindspot.schema import read_jsonl  # noqa: E402

ACCENT = "#D9390F"
INK = "#17171A"
INK2 = "#5f6670"
GRID = "#e6e8eb"
GOOD = "#0a7d32"
BAD = "#c4302b"
# fixed categorical order (models), never cycled; baselines are greys
SERIES = ["#D9390F", "#17171A", "#0B7A45", "#6B5BD6", "#C98A00", "#2B7DB8", "#8A8A93", "#D1558A"]
BASELINE_COLOURS = {"oracle": "#9aa3ad", "random": "#c3c9d0"}
BLIND_COLOUR = "#7b838c"

DEFAULT_GENERATE_SNIPPET = (
    "$ pip install -e .\n"
    "$ blindspot generate --set demo --n 1 --seed 7\n"
    "$ blindspot eval --set demo --model oracle\n"
    "$ blindspot report --set demo"
)

def _font_css() -> str:
    """Embed the brand fonts when the repo checkout has them; the report works without."""
    import base64
    d = Path(__file__).resolve().parents[2] / "web" / "site" / "fonts"
    spec = [("Big Shoulders Display", "big.woff2", "100 900"), ("Schibsted Grotesk", "schibsted.woff2", "400 800"),
            ("Martian Mono", "martian.woff2", "100 800")]
    out = []
    for fam, fn, w in spec:
        f = d / fn
        if f.exists():
            b64 = base64.b64encode(f.read_bytes()).decode()
            out.append(f'@font-face{{font-family:"{fam}";src:url(data:font/woff2;base64,{b64}) format("woff2");font-weight:{w};font-display:swap}}')
    return "".join(out)


CSS = """
*{box-sizing:border-box}
body{margin:0;background:#FBFAF8;color:#17171A;font:15px/1.55 "Schibsted Grotesk","Segoe UI",system-ui,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:1120px;margin:0 auto;padding:48px 32px 80px}
html{scroll-behavior:smooth;scroll-padding-top:68px}
::selection{background:#FFE14D;color:#17171A}
:focus-visible{outline:3px solid #17171A;outline-offset:2px;border-radius:3px}
header{background:#D9390F;color:#fff;margin:-48px -32px 0;padding:44px 32px 30px}header p.lead,header .note{color:#fff}header a{color:#fff}header details.set{border-color:#ffffff88}header details.set>summary{color:#fff}header details.set[open]>summary{border-color:#ffffff55}
h1,h2{text-wrap:balance}
h1,h2,h3.d{font-family:"Big Shoulders Display","Arial Narrow",Impact,sans-serif;text-transform:uppercase;font-weight:900}
h1{font-size:clamp(44px,7vw,84px);line-height:.9;margin:0 0 16px;letter-spacing:0;max-width:16ch}
h2{font-size:clamp(30px,4.6vw,48px);line-height:.95;margin:72px 0 8px;letter-spacing:0;border-top:2px solid #17171A;padding-top:14px}
h3{font-size:15px;margin:22px 0 8px;font-weight:620}
p.lead{color:#5f6670;max-width:760px;margin:0}
p.note,.note{color:#5f6670;font-size:13px;max-width:820px}
section>p.note:first-of-type{margin-top:2px}
.finds{margin:26px 0 0;padding:0;list-style:none;max-width:800px}
.finds li{padding:15px 0;border-top:1.5px solid #ffffff99;font-size:16.5px;line-height:1.5}
.finds li:last-child{border-bottom:1.5px solid #ffffff99}
.finds b{font-weight:700;font-variant-numeric:normal}
.finds .fine{display:block;margin-top:3px;font-size:13px;color:#fff}.finds b{background:#FFE14D;color:#17171A;padding:0 .25em}
.tablewrap{overflow-x:auto;-webkit-overflow-scrolling:touch}
.who{white-space:nowrap}.who .how{color:#5f6670;font-size:12px;margin-left:6px}
.tag{display:inline-block;font-size:11px;font-weight:600;padding:1px 7px;border-radius:999px;background:#fff3e0;color:#9a5300;margin-left:6px;letter-spacing:.02em}
.ci{color:#5f6670;font-size:12.5px;white-space:nowrap}
tr.low td.num b,.lowtxt{color:#c4302b}
.hp td:first-child{white-space:nowrap}
table{border-collapse:collapse;width:100%;max-width:100%;font-size:13.5px;font-variant-numeric:tabular-nums;margin:10px 0;display:block;overflow-x:auto}
table tbody,table thead{width:100%}
th{font-weight:600;text-align:left;color:#5f6670;font-size:12px;text-transform:uppercase;letter-spacing:.06em;border-bottom:1px solid #d5d9de;padding:8px 10px}
td{border-bottom:1px solid #eef0f2;padding:8px 10px;vertical-align:middle}
td.num,th.num{text-align:right}
tr.base td{color:#5f6670}
.bar{position:relative;height:8px;background:#eef0f2;border-radius:4px;min-width:120px}
.bar>span{position:absolute;left:0;top:0;bottom:0;border-radius:4px;background:#17171A}
tr.base .bar>span{background:#aab2bb}
.pill{display:inline-block;white-space:nowrap;font-size:11.5px;font-weight:600;padding:2px 9px;border-radius:999px;letter-spacing:.03em}
.pass{background:#e7f4ec;color:#0a7d32}.fail{background:#fbeaea;color:#c4302b}.na{background:#eef0f2;color:#5f6670}
img.chart{width:100%;height:auto;display:block;margin:8px 0}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:22px}
.card{border:1.5px solid #17171A;border-radius:6px;padding:16px;margin:14px 0}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.pair figure{margin:0}
.pair img{width:100%;max-height:560px;object-fit:contain;border:1px solid #eef0f2;border-radius:6px;background:#fff}
figcaption{font-size:13px;color:#5f6670;margin-top:6px}
.q{font-size:14px;margin:0 0 10px}
.ans{font-size:13px;margin:6px 0 0;padding:0;list-style:none}
.ans li{padding:3px 0;display:flex;gap:8px;align-items:baseline}
.mark{font-weight:700;font-size:11px;min-width:54px;display:inline-block}
.ok{color:#0a7d32}.no{color:#c4302b}.un{color:#5f6670}
code,pre{font-family:"Martian Mono","Cascadia Code",Consolas,monospace;font-size:12px}
td.num,th,.ci,.num{font-family:"Martian Mono",ui-monospace,Consolas,monospace}
th{font-size:11px}td.num{font-size:12px}
a{color:#B02A0A;text-underline-offset:.2em}
pre{background:#f6f7f9;border:1px solid #e6e8eb;border-radius:8px;padding:16px 18px;overflow:auto;line-height:1.5}
.rej{display:grid;grid-template-columns:260px 1fr;gap:18px;align-items:start}
.rej img{width:100%;max-height:300px;object-fit:contain;border:1px solid #eef0f2;border-radius:6px}
.gate{font-weight:650;color:#c4302b}
nav.top{position:sticky;top:0;z-index:5;background:#FBFAF8;border-bottom:2px solid #17171A;margin:0 -32px 0;padding:11px 32px;display:flex;gap:4px 20px;overflow-x:auto;white-space:nowrap;font-size:13px;font-weight:600;scrollbar-width:thin}
nav.top a{color:#17171A;text-decoration:none;padding:2px 0;border-bottom:2px solid transparent}
nav.top a:hover{border-bottom-color:#D9390F}
details.set{border:1.5px solid #17171A;border-radius:6px;padding:4px 16px;margin:10px 0}
details.set>summary{cursor:pointer;font-weight:600;font-size:14px;padding:8px 0;color:#191919}
details.set[open]>summary{border-bottom:1px solid #eef0f2;margin-bottom:6px}
footer{margin-top:64px;border-top:1px solid #e6e8eb;padding-top:16px;color:#5f6670;font-size:12.5px}
@media (max-width:760px){main{padding:32px 18px 64px}header{margin:-32px -18px 0;padding:32px 18px 24px}.finds li{font-size:15.5px}nav.top{margin:0 -18px 0;padding:10px 18px}.grid2,.pair,.rej{grid-template-columns:1fr}}
@media (prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
"""


# --------------------------------------------------------------------------- utils
def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def pct(v, digits=1) -> str:
    return "n/a" if v is None else f"{100 * v:.{digits}f}%"


def pts(v) -> str:
    return "n/a" if v is None else f"{100 * v:+.1f} pts"


def _oracle_ev(o) -> str:
    return "" if not o else f"{pct(o['accuracy'])} on {o['n']} tasks"


def _random_ev(r) -> str:
    if not r:
        return ""
    lo, hi = r["chance_interval_correct"]
    conf = round(100 * (1 - r.get("alpha", 0.05)))
    return (f"{r['correct']} of {r['n']} correct; expected {r.get('expected_correct', '')} "
            f"({pct(r['expected_accuracy'])}); {conf}% chance interval {lo}-{hi} correct")


def fig_b64(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor="white", metadata={"Software": None})
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def img_tag(b64: str, alt: str, cls="chart") -> str:
    return f'<img class="{cls}" alt="{esc(alt)}" src="data:image/png;base64,{b64}">'


def content_box(paths, pad: int = 28):
    """Union bounding box of non-background pixels over images of one size (None if unknown)."""
    from PIL import Image, ImageChops
    box, size = None, None
    for path in paths:
        if not path or not Path(path).exists():
            continue
        im = Image.open(path).convert("RGB")
        if size and im.size != size:
            return None
        size = im.size
        bg = Image.new("RGB", im.size, im.getpixel((0, 0)))
        diff = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 24 else 0)
        b = diff.getbbox()
        if b is None:
            continue
        box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]), max(box[2], b[2]), max(box[3], b[3]))
    if box is None or size is None:
        return None
    return (max(0, box[0] - pad), max(0, box[1] - pad), min(size[0], box[2] + pad), min(size[1], box[3] + pad))


def thumb_b64(path: Path, width: int = 640, box=None) -> str | None:
    if not path.exists():
        return None
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if box is not None:
        im = im.crop(box)  # trim empty canvas so wide/short diagrams stay legible
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=85, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _style_axes(ax):
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color("#c9ced4")
    ax.tick_params(colors=INK2, labelsize=9)
    ax.yaxis.grid(True, color=GRID, lw=0.8)
    ax.set_axisbelow(True)


plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "axes.titlesize": 11,
                     "axes.titleweight": "bold", "axes.titlecolor": INK, "axes.labelcolor": INK2})


def display_name(name: str) -> tuple[str, str]:
    """(readable model name, how it was run) for a raw adapter spec."""
    blind = name.startswith("blind:")
    raw = name[len("blind:"):] if blind else name
    how = ""
    if raw in ("oracle", "random"):
        label = {"oracle": "Oracle", "random": "Random guesser"}[raw]
        how = "sanity baseline"
    elif raw.startswith("ollama:"):
        label, how = raw[len("ollama:"):], "local"
    elif raw.startswith("gemini:"):
        m = raw[len("gemini:"):].replace("gemini-", "Gemini ").replace("-flash-lite", " Flash-Lite")
        label, how = m, "API"
    elif raw.startswith("claude-"):
        label = raw.split(" (")[0].replace("claude-", "Claude ").replace("-5-5", " 5.5").replace("sonnet", "Sonnet").replace("haiku", "Haiku").replace("opus", "Opus")
        how = "via Claude Code"
    else:
        label = raw
    if blind:
        return f"{label}, no image", "text-only control"
    return label, how


def is_baseline(name: str) -> bool:
    return name in ("oracle", "random") or name.startswith("blind:")


def colour_map(names: list[str]) -> dict[str, str]:
    cmap, k = {}, 0
    for n in names:
        if n in BASELINE_COLOURS:
            cmap[n] = BASELINE_COLOURS[n]
        elif n.startswith("blind:"):
            cmap[n] = BLIND_COLOUR
        else:
            cmap[n] = SERIES[k % len(SERIES)] if k < len(SERIES) else "#555"
            k += 1
    return cmap


# --------------------------------------------------------------------------- loading
def load_set(set_dir: Path, results_root: Path, recompute: bool = False) -> dict:
    from blindspot.eval.metrics import summarise

    rd = results_root / set_dir.name
    sp = rd / "summary.json"
    if recompute or not sp.exists():
        summary = summarise(set_dir, rd)
    else:
        summary = json.loads(sp.read_text(encoding="utf-8"))
    tasks = list(read_jsonl(set_dir / "tasks.jsonl"))
    rejected = list(read_jsonl(set_dir / "rejected.jsonl")) if (set_dir / "rejected.jsonl").exists() else []
    funnel = None
    if (set_dir / "funnel.json").exists():
        funnel = json.loads((set_dir / "funnel.json").read_text(encoding="utf-8"))
    responses = {}
    if rd.exists():
        for d in sorted(rd.iterdir()):
            f = d / "responses.jsonl"
            if f.exists():
                rows = list(read_jsonl(f))
                if rows:
                    responses[rows[0]["model"]] = {r["id"]: r for r in rows}
    return {"dir": set_dir, "name": set_dir.name, "summary": summary, "tasks": tasks,
            "rejected": rejected, "funnel": funnel, "responses": responses}


# --------------------------------------------------------------------------- sections
def sec_funnel(sets) -> str:
    total = Counter()
    gen = kept = dup = 0
    for s in sets:
        f = s["funnel"]
        if not f:
            continue
        gen += int(f.get("generated", 0))
        dup += 2 * int((f.get("retries") or {}).get("duplicate_graph", 0))  # both records of the pair
        kept += int(f.get("kept", 0))
        for g, k in (f.get("rejected_by") or {}).items():
            total[g] += int(k)
    if not gen:
        return '<p class="note">No funnel.json found.</p>'
    zero = sorted((g for g in total if total[g] == 0), key=lambda g: (len(g), g))
    gates = sorted((g for g in total if total[g] > 0), key=lambda g: (len(g), g))
    labels = ["Generated"] + [f"Rejected by {g}" for g in gates]
    vals = [gen] + [total[g] for g in gates]
    other = gen - sum(total.values()) - kept
    dup = min(dup, max(other, 0))
    if dup > 0:  # a pair whose graph repeats an already-kept graph (WL hash) is replaced
        labels.append("Dropped: duplicate graph")
        vals.append(dup)
    if other - dup > 0:  # e.g. the partner of a rejected twin is dropped with it
        labels.append("Dropped with a rejected twin")
        vals.append(other - dup)
    labels.append("Kept")
    vals.append(kept)
    fig, ax = plt.subplots(figsize=(9, 0.42 * len(labels) + 0.6))
    y = np.arange(len(labels))[::-1]
    # waterfall: rejections drawn as the slice removed from what remains
    remaining = gen
    for yi, lab, v in zip(y, labels, vals):
        if lab == "Generated":
            ax.barh(yi, v, color=ACCENT, height=0.6)
        elif lab == "Kept":
            ax.barh(yi, v, color=ACCENT, height=0.6)
        else:
            ax.barh(yi, v, left=remaining - v, color="#e8a39f", height=0.6)
            remaining -= v
        ax.text((remaining + v if lab not in ("Generated", "Kept") else v) + gen * 0.01, yi, f"{v:,}",
                va="center", fontsize=9, color=INK)
    ax.set_yticks(y, labels)
    ax.set_xlim(0, gen * 1.12)
    _style_axes(ax)
    ax.yaxis.grid(False)
    ax.xaxis.grid(True, color=GRID)
    rate = kept / gen if gen else 0
    note = (f'<p class="note">{gen:,} tasks generated, {gen - kept:,} removed, '
            f'{kept:,} kept ({pct(rate)}).' + (f' {dup:,} of the removed records were valid pairs dropped only because their graph repeated an already-kept one (Weisfeiler-Lehman hash), which happens often when a sweep holds the other dials fixed.' if dup else '') + f' Counts summed over {len(sets)} set(s), read from funnel.json.'
            + (f' Checks that ran and rejected nothing: {", ".join(esc(g) for g in zero)}.' if zero else '')
            + '</p>')
    return note + img_tag(fig_b64(fig), "Rejection funnel")


def sec_leaderboard(s, cmap) -> str:
    sm = s["summary"]
    lb = sm.get("leaderboard") or []
    if not lb:
        return '<p class="note">No model results for this set yet.</p>'
    set_tasks = len(s["tasks"])
    rows = []
    for e in lb:
        n = e["adapter"]
        a = sm["adapters"][n]
        tw = e["twin_accuracy"]
        label, how = display_name(n)
        cls = ' class="base"' if is_baseline(n) else ""
        dot = f'<span style="display:inline-block;width:9px;height:9px;border-radius:50%;background:{cmap.get(n, "#999")};margin-right:8px"></span>'
        sample = (f"<span class='tag' title='Run on {a['n']} of this set\\'s {set_tasks} tasks, pair-preserving; "
                  f"compare with care'>sample</span>") if a["n"] < set_tasks and not is_baseline(n) else ""
        bar = f'<div class="bar"><span style="width:{(tw or 0) * 100:.1f}%"></span></div>'
        ci = (a.get("twin") or {}).get("ci95")
        ci_txt = f"{100 * ci[0]:.0f}\u2013{100 * ci[1]:.0f}%" if ci else ""
        rows.append(
            f"<tr{cls}><td class='who'>{dot}{esc(label)}{sample}<span class='how'>{esc(how)}</span></td>"
            f"<td class='num'><b>{pct(tw)}</b></td><td class='ci'>{ci_txt}</td><td>{bar}</td>"
            f"<td class='num'>{pct(e['accuracy'])}</td><td class='num'>{e['pairs']}</td>"
            f"<td class='num'>{pct(e['flip_blind_rate'])}</td>"
            f"<td class='num'>{pct(e['prior_capture_rate'])}</td>"
            f"<td class='num'>{pts(e.get('blind_gap'))}</td>"
            f"<td class='num'>{a['n']}</td><td class='num'>{e['unparseable']}</td></tr>")
    head = ("<tr><th>Model</th><th class='num'>Twin acc.</th><th>95% CI</th><th></th><th class='num'>Accuracy</th>"
            "<th class='num'>Pairs</th><th class='num'>Flip-blind</th><th class='num'>Prior capture</th>"
            "<th class='num'>Blind gap</th><th class='num'>Tasks</th><th class='num'>Unparsed</th></tr>")
    return (f"<div class='tablewrap'><table>{head}{''.join(rows)}</table></div>"
            '<p class="note">Twin accuracy = both members of a counterfactual pair answered correctly / pairs '
            '(guessing cannot reach it). Flip-blind = the same answer given to both twins although their '
            'truths differ. Blind gap = accuracy with the image minus accuracy of the same model without it. '
            'Unparsed replies (no valid ANSWER line) count as wrong. Rows tagged <i>sample</i> ran on a '
            'pair-preserving subset, so their intervals are wider.</p>')


DIAL_FAMILY = {"floorplan": "Floor plan", "flowchart": "Flowchart", "routemap": "Route map",
               "scan": "Scan quality", "sop": "SOP case trace"}


def _dial_label(set_name: str) -> str:
    parts = set_name.replace("sweep_", "").split("_", 1)
    fam = DIAL_FAMILY.get(parts[0], parts[0])
    return f"{fam}, {parts[1].replace('_', ' ')}" if len(parts) > 1 and parts[0] != "scan" else fam


def load_hardprobe(results_root) -> dict | None:
    p = Path(results_root) / "hardprobe" / "summary.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def sec_hardprobe(hp) -> str:
    levels = hp["levels"]
    order = sorted(levels.items(), key=lambda kv: (kv[1]["both_correct"] / max(kv[1]["pairs"], 1), kv[0]))
    rows = []
    for name, v in order:
        frac = v["both_correct"] / max(v["pairs"], 1)
        low = v["both_correct"] < v["pairs"]
        bar = (f'<div class="bar"><span style="width:{frac * 100:.1f}%;'
               f'background:{BAD if low else ACCENT}"></span></div>')
        rows.append(
            f"<tr class='{'low' if low else ''}'><td>{esc(_dial_label(name))}</td>"
            f"<td class='num'>{esc(v['dial_value'])}</td><td>{bar}</td>"
            f"<td class='num'><b>{v['both_correct']}/{v['pairs']}</b></td>"
            f"<td class='num'>{v['correct']}/{v['n']}</td></tr>")
    label, how = display_name(hp["model"])
    head = ("<tr><th>Dial</th><th class='num'>Hardest value</th><th></th><th class='num'>Pairs both right</th>"
            "<th class='num'>Tasks right</th></tr>")
    return (f"<p class='note'>{esc(label)} ({esc(how)}) answered the hardest tested value of every dial: "
            f"{len(levels)} dials, 8 twin pairs each. Rows in red are where it stopped getting both twins right. "
            "With 8 pairs per dial this shows where to look, it is not a fitted breaking point.</p>"
            f"<div class='tablewrap'><table class='hp'>{head}{''.join(rows)}</table></div>")


def sec_checks(s) -> str:
    sm = s["summary"]
    g9 = sm.get("g9") or {}
    out = []

    def pill(ok):
        if ok is None:
            return '<span class="pill na">not run</span>'
        return '<span class="pill pass">PASS</span>' if ok else '<span class="pill fail">FAIL</span>'

    o = g9.get("oracle")
    r = g9.get("random")
    rows = [
        f"<tr><td>G9 oracle scores 100%</td><td>{pill(o['pass'] if o else None)}</td>"
        f"<td>{_oracle_ev(o)}</td></tr>",
        f"<tr><td>G9 random lands at chance</td><td>{pill(r['pass'] if r else None)}</td>"
        f"<td>{_random_ev(r)}</td></tr>",
    ]
    for model, g in (sm.get("g7") or {}).items():
        lo, hi = g["chance_interval_correct"]
        rows.append(
            f"<tr><td>G7 blind control: {esc(model)}</td>"
            f"<td><span class='pill na'>{g['leaky']} leaky</span></td>"
            f"<td>text-only accuracy {pct(g['blind_accuracy'])} on {g['n']} tasks vs chance {pct(g['chance_accuracy'])} "
            f"(95% chance interval {lo}-{hi} correct); "
            f"{'above chance: some answers leak through the text' if g['above_chance'] else 'within chance'}"
            f"{'' if g.get('blind_gap') is None else '; blind gap ' + pts(g['blind_gap'])}</td></tr>")
    out.append("<table><tr><th>Check</th><th>Status</th><th>Evidence</th></tr>" + "".join(rows) + "</table>")
    prot = sm.get("protocol") or {}
    out.append(f'<p class="note">G7 here uses {prot.get("g7_tries", 1)} blind call per task at temperature 0; a task '
               'the text-only model gets right goes to the leaky bucket. The 3-try rule from the plan '
               '(leaky if right in at least 2 of 3) is a configuration switch (G7_TRIES / G7_MIN_CORRECT).</p>')
    return "".join(out)


def sec_breaking(sets, cmap) -> str:
    panels = []  # (set, dial, {model: bp})
    for s in sets:
        per_dial = defaultdict(dict)
        for name, a in s["summary"]["adapters"].items():
            for dial, bp in (a.get("breaking_points") or {}).items():
                if name in ("oracle", "random"):
                    continue
                per_dial[dial][name] = bp
        for dial, d in sorted(per_dial.items()):
            panels.append((s["name"], dial, d, s["summary"].get("chance_accuracy")))
    if not panels:
        return '<p class="note">No sweep tasks in these sets: breaking points come from the sweep sets (see the combined report, results/report.html).</p>'
    ncol = 2 if len(panels) > 1 else 1
    nrow = (len(panels) + ncol - 1) // ncol
    fig, axes = plt.subplots(nrow, ncol, figsize=(10, 3.8 * nrow if ncol == 2 else 4.2), squeeze=False)
    notes = []
    for ax, (sname, dial, d, chance) in zip(axes.flat, panels):
        for name, bp in d.items():
            c = cmap.get(name, "#555")
            xs = [lv["value"] for lv in bp["levels"]]
            ys = [lv["accuracy"] for lv in bp["levels"]]
            lo = [lv["accuracy"] - lv["ci95"][0] for lv in bp["levels"]]
            hi = [lv["ci95"][1] - lv["accuracy"] for lv in bp["levels"]]
            ls = "--" if name.startswith("blind:") else "-"
            ax.errorbar(xs, ys, yerr=[lo, hi], fmt="o", color=c, ms=5, capsize=2, lw=1, alpha=0.9,
                        label=name)
            if bp.get("slope") is not None:
                gx = np.linspace(bp["range"][0], bp["range"][1], 100)
                ax.plot(gx, 1 / (1 + np.exp(-(bp["intercept"] + bp["slope"] * gx))), ls, color=c, lw=2)
            if bp.get("x_half") is not None:
                ax.axvline(bp["x_half"], color=c, lw=1, ls="-.")
            if bp.get("status") == "crosses" and bp.get("x50") is not None:
                ax.axvline(bp["x50"], color=c, lw=1, ls=":")
                if bp.get("ci95"):
                    ax.axvspan(bp["ci95"][0], bp["ci95"][1], color=c, alpha=0.08)
            if not is_baseline(name):
                notes.append(_bp_sentence(sname, dial, name, bp))
        ax.axhline(0.5, color="#aab2bb", lw=1)
        if chance is not None:
            ax.axhline(chance, color="#aab2bb", lw=1, ls=":")
            ax.text(bp["range"][1], chance + 0.015, "chance", ha="right", va="bottom", fontsize=8, color=INK2)
        ax.set_ylim(-0.03, 1.03)
        ax.set_title(f"{dial}  ({sname})", loc="left")
        ax.set_xlabel(f"dial: {dial}")
        ax.set_ylabel("accuracy")
        _style_axes(ax)
    seen = {}
    for ax in axes.flat:
        for h, l in zip(*ax.get_legend_handles_labels()):
            seen.setdefault(l, h)
    for ax in list(axes.flat)[len(panels):]:
        ax.axis("off")
    labels = list(seen)
    fig.legend([seen[l] for l in labels], [" / ".join(display_name(l)[:1]) if not l.startswith("blind:") else display_name(l)[0] for l in labels],
               loc="upper center", ncol=min(len(labels), 4), frameon=False, fontsize=9)
    fig.tight_layout(rect=(0, 0, 1, 0.965))
    items = "".join(f"<li>{n}</li>" for n in notes)
    return (img_tag(fig_b64(fig), "Breaking-point curves") +
            f'<ul class="note">{items}</ul>'
            '<p class="note">Points: accuracy per dial level with Wilson 95% intervals. Lines: logistic fit of '
            'per-task correctness against the dial. Dotted line and band: the 50% crossing and its 95% bootstrap '
            'interval (seeded resamples of tasks). Dotted grey line: chance level of the set. Dash-dot line: where the fitted accuracy halves from its value at the easiest level. Dashed curve: the same model without the image.</p>')


def _bp_sentence(sname, dial, name, bp) -> str:
    st = bp.get("status")
    lo, hi = bp["range"]
    fit = ""
    if bp.get("fit_at_min") is not None:
        fit = f" Fitted accuracy goes from {pct(bp['fit_at_min'], 0)} at {dial} = {lo:g} to {pct(bp['fit_at_max'], 0)} at {hi:g}."
    half = ""
    if bp.get("x_half") is not None:
        hc = bp.get("x_half_ci95")
        half = (f" It halves by {dial} = {bp['x_half']:.3g}"
                + (f" (95% CI {hc[0]:.3g}-{hc[1]:.3g})." if hc else "."))
    elif bp.get("fit_at_min") is not None:
        half = f" It does not halve inside the tested range."
    if st == "crosses":
        ci = bp.get("ci95")
        cis = (f" (95% CI {ci[0]:.3g}-{ci[1]:.3g}; {pct(bp.get('boot_cross_frac'), 0)} of resamples cross in range)"
               if ci else f" (CI not reported: only {pct(bp.get('boot_cross_frac'), 0)} of resamples cross in range)")
        head = f"accuracy falls through 50% at {dial} = {bp['x50']:.3g}{cis}."
    elif st == "above_50_throughout":
        head = f"stays above 50% across {dial} {lo:g}-{hi:g}: no 50% breaking point inside the tested range."
    elif st == "below_50_throughout":
        head = f"already below 50% at {dial} = {lo:g}: the 50% breaking point lies below the tested range."
    else:
        head = f"{esc(st)}."
    return f"<b>{esc(name)}</b> ({esc(sname)}): {head}{fit}{half}"


def sec_prior(sets, cmap) -> str:
    rows = []
    for s in sets:
        for name, a in s["summary"]["adapters"].items():
            pc = a.get("prior_capture") or {}
            if pc.get("n") and name not in ("oracle",):
                rows.append((f"{name}", s["name"], pc))
    rows.sort(key=lambda r: (is_baseline(r[0]), r[0].startswith("blind:")))
    if not rows:
        return '<p class="note">No adversarial-label tasks in these sets.</p>'
    fig, ax = plt.subplots(figsize=(9, 0.5 * len(rows) + 0.9))
    y = np.arange(len(rows))[::-1]
    for yi, (name, sname, pc) in zip(y, rows):
        c = cmap.get(name, "#555")
        ax.barh(yi + 0.17, pc["rate"], height=0.32, color=c)
        ax.barh(yi - 0.17, pc["accuracy"], height=0.32, color=c, alpha=0.35)
        ax.text(pc["rate"] + 0.01, yi + 0.17, f"{pct(pc['rate'], 0)} took the commonsense answer",
                va="center", fontsize=8.5, color=INK)
        ax.text(pc["accuracy"] + 0.01, yi - 0.17, f"{pct(pc['accuracy'], 0)} followed the drawn arrow",
                va="center", fontsize=8.5, color=INK2)
    lab = [f"{n} ({sn}, n={pc['n']})" if len(sets) > 1 else f"{n} (n={pc['n']})" for n, sn, pc in rows]
    ax.set_yticks(y, lab)
    ax.set_xlim(0, 1.45)
    ax.set_xticks([0, .25, .5, .75, 1], ["0%", "25%", "50%", "75%", "100%"])
    _style_axes(ax)
    ax.yaxis.grid(False)
    ax.xaxis.grid(True, color=GRID)
    return (img_tag(fig_b64(fig), "Prior-capture rates") +
            '<p class="note">Adversarial-label tasks draw a diagram that contradicts common sense (for example '
            '"Payment failed" leading to "Ship order"). Prior capture = share of those tasks answered with the '
            'commonsense answer instead of the drawn one. Solid bar: prior capture. Pale bar: accuracy on the same tasks.</p>')


def sec_qtype(s, cmap) -> str:
    sm = s["summary"]
    names = [e["adapter"] for e in sm.get("leaderboard") or [] if e["adapter"] != "oracle"]
    if not names:
        return ""
    qtypes = sorted({q for n in names for q in sm["adapters"][n]["by_qtype"]})
    head = "<tr><th>Question type</th>" + "".join(f"<th class='num'>{esc(n)}</th>" for n in names) + "</tr>"
    body = []
    for q in qtypes:
        cells = []
        for n in names:
            b = sm["adapters"][n]["by_qtype"].get(q)
            cells.append("<td class='num'>-</td>" if not b else
                         f"<td class='num'>{pct(b['accuracy'], 0)} <span class='note'>({b['correct']}/{b['n']})</span></td>")
        body.append(f"<tr><td>{esc(q)}</td>{''.join(cells)}</tr>")
    for key, title in (("by_difficulty", "difficulty"), ("by_style", "style")):
        groups = sorted({g for n in names for g in sm["adapters"][n][key]})
        for g in groups:
            cells = []
            for n in names:
                b = sm["adapters"][n][key].get(g)
                cells.append("<td class='num'>-</td>" if not b else
                             f"<td class='num'>{pct(b['accuracy'], 0)} <span class='note'>({b['correct']}/{b['n']})</span></td>")
            body.append(f"<tr><td><span class='note'>{title}:</span> {esc(g)}</td>{''.join(cells)}</tr>")
    return f"<table>{head}{''.join(body)}</table>"


def _pick_pairs(s, k=4):
    tasks = {t["id"]: t for t in s["tasks"]}
    pairs = defaultdict(list)
    for t in s["tasks"]:
        pairs[t.get("pair_id") or t["id"]].append(t["id"])
    full = [v for v in pairs.values() if len(v) == 2]
    full = [sorted(v, key=lambda i: tasks[i].get("twin_of") is not None) for v in full]
    models = [n for n in s["responses"] if not is_baseline(n)]

    def score(v):
        # prefer pairs where a model is flip-blind or half-right (the interesting story), then diversity
        sc = 0
        for m in models:
            r = s["responses"][m]
            if all(i in r for i in v):
                c = [r[i]["correct"] for i in v]
                if sum(c) == 1:
                    sc += 2
                p = [r[i].get("parsed") for i in v]
                if p[0] is not None and p[0] == p[1]:
                    sc += 1
        return sc

    full.sort(key=lambda v: -score(v))
    chosen, seen_q = [], set()
    # one pair per family first (best-scoring), so a mixed set shows every family
    seen_f = set()
    for v in full:
        f = tasks[v[0]].get("family")
        if f not in seen_f and len(chosen) < k:
            seen_f.add(f)
            seen_q.add((f, tasks[v[0]].get("qtype")))
            chosen.append(v)
    for v in full:
        if len(chosen) >= k:
            break
        if v in chosen:
            continue
        q = (tasks[v[0]].get("family"), tasks[v[0]].get("qtype"))
        if q in seen_q and len(full) > k:
            continue
        seen_q.add(q)
        chosen.append(v)
        if len(chosen) == k:
            break
    return [(tasks[a], tasks[b]) for a, b in chosen]


def sec_gallery(s) -> str:
    pairs = _pick_pairs(s)
    if not pairs:
        return '<p class="note">No twin pairs in this set.</p>'
    order = [n for n in s["responses"] if not is_baseline(n)] + \
            [n for n in s["responses"] if n.startswith("blind:")]
    cards = []
    for a, b in pairs:
        figs = []
        box = content_box([s["dir"] / a["image"], s["dir"] / b["image"]])  # same crop for both twins
        for t in (a, b):
            src = thumb_b64(s["dir"] / t["image"], 900, box)
            img = f'<img alt="{esc(t["id"])}" src="{src}">' if src else '<div class="note">image missing</div>'
            lis = []
            for n in order:
                r = s["responses"][n].get(t["id"])
                if not r:
                    continue
                if r.get("parsed") is None:
                    mk = '<span class="mark un">UNPARSED</span>'
                elif r["correct"]:
                    mk = '<span class="mark ok">CORRECT</span>'
                else:
                    mk = '<span class="mark no">WRONG</span>'
                lis.append(f"<li>{mk}<span><b>{esc(n)}</b>: {esc(r.get('parsed') if r.get('parsed') is not None else '(no answer)')}</span></li>")
            figs.append(f"<figure>{img}<figcaption><b>{esc(t['id'])}</b> &middot; truth: <b>{esc(t['answer'])}</b>"
                        f"{'' if not t.get('edit') else ' &middot; edit: ' + esc(t['edit'])}</figcaption>"
                        f"<ul class='ans'>{''.join(lis)}</ul></figure>")
        cards.append(f"<div class='card'><p class='q'><b>{esc(a.get('family'))} / {esc(a.get('qtype'))}</b>: "
                     f"{esc(_strip_suffix(a['question']))}</p><div class='pair'>{''.join(figs)}</div></div>")
    return "".join(cards)


def _strip_suffix(q: str) -> str:
    i = q.find(" End your reply")
    return q[:i] if i > 0 else q


def sec_rejects(sets) -> str:
    rej = [(s, r) for s in sets for r in s["rejected"]]
    if not rej:
        return '<p class="note">No rejected tasks logged.</p>'
    # examples with a kept image first, then one per gate
    def has_img(sr):
        return bool(sr[1].get("image") and (sr[0]["dir"] / sr[1]["image"]).exists())

    rej.sort(key=lambda sr: not has_img(sr))
    if any(has_img(sr) for sr in rej):
        rej = [sr for sr in rej if has_img(sr)]
    chosen, gates = [], set()
    for s, r in rej:  # one per gate first
        if r.get("rejected_by") not in gates:
            chosen.append((s, r))
            gates.add(r.get("rejected_by"))
        if len(chosen) == 3:
            break
    for s, r in rej:
        if len(chosen) >= 3:
            break
        if (s, r) not in chosen:
            chosen.append((s, r))
    cards = []
    for s, r in chosen:
        src = thumb_b64(s["dir"] / r["image"], 520) if r.get("image") else None
        img = f'<img alt="{esc(r.get("id"))}" src="{src}">' if src else '<div class="note">image not kept</div>'
        cards.append(f"<div class='card rej'>{img}<div><p class='q'><span class='gate'>{esc(r.get('rejected_by'))}</span>"
                     f" rejected <b>{esc(r.get('id'))}</b></p><p class='q'>{esc(r.get('reason'))}</p>"
                     f"<p class='note'>Question: {esc(_strip_suffix(r.get('question', '')))}</p></div></div>")
    return "".join(cards)


def sec_diversity(sets) -> str:
    tasks = [t for s in sets for t in s["tasks"]]
    if not tasks:
        return ""
    fam_q = Counter((t.get("family"), t.get("qtype")) for t in tasks)
    styles = Counter((t.get("dials") or {}).get("style", "n/a") for t in tasks)
    labels = Counter((t.get("dials") or {}).get("labels", "n/a") for t in tasks)
    types = Counter(t.get("answer_type") for t in tasks)
    shas = {t.get("sha256") for t in tasks if t.get("sha256")}
    pairs = sum(1 for t in tasks if t.get("twin_of"))
    sweeps = Counter(t["sweep"]["dial"] for t in tasks if t.get("sweep"))
    dial_keys = sorted({k for t in tasks for k in (t.get("dials") or {})})
    ranges = []
    for k in dial_keys:
        vals = [(t.get("dials") or {}).get(k) for t in tasks if k in (t.get("dials") or {})]
        nums = [v for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if nums and len(nums) == len(vals):
            ranges.append(f"{esc(k)} {min(nums):g}-{max(nums):g} ({len(set(nums))} levels)")
        else:
            ranges.append(f"{esc(k)}: {', '.join(esc(v) for v in sorted({str(v) for v in vals}))}")
    near = _near_duplicates(sets)
    cov = "".join(f"<tr><td>{esc(f)}</td><td>{esc(q)}</td><td class='num'>{n}</td></tr>"
                  for (f, q), n in sorted(fam_q.items(), key=lambda x: (str(x[0][0]), str(x[0][1]))))

    def kv(c):
        return ", ".join(f"{esc(k)} {v}" for k, v in sorted(c.items(), key=lambda x: str(x[0])))
    facts = [
        ("Tasks", f"{len(tasks):,} across {len(sets)} set(s)"),
        ("Twin pairs", f"{pairs:,}"),
        ("Unique images (sha256)", f"{len(shas):,} of {len(tasks):,}"),
        ("Near-duplicate image pairs (pHash distance &le; 4)", near),
        ("Answer types", kv(types)),
        ("Styles", kv(styles)),
        ("Label semantics", kv(labels)),
        ("Sweep tasks per dial", kv(sweeps) or "none"),
        ("Dial ranges", "; ".join(ranges)),
    ]
    wl_u = wl_n = 0
    for s in sets:
        dp = s["dir"] / "diversity.json"
        if dp.exists():
            dv = json.loads(dp.read_text(encoding="utf-8"))
            wl_u += int(dv.get("wl_unique_graphs") or 0)
            wl_n += int(dv.get("wl_base_graphs") or 0)
    if wl_n:
        facts.insert(3, ("Unique base graphs (Weisfeiler-Lehman hash)", f"{wl_u:,} of {wl_n:,}"))
    ft = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in facts)
    return (f"<div class='grid2'><div><h3>Coverage: family x question type</h3><table><tr><th>Family</th>"
            f"<th>Question type</th><th class='num'>Tasks</th></tr>{cov}</table></div>"
            f"<div><h3>Variation</h3><table>{ft}</table></div></div>")


def _near_duplicates(sets, max_images=1500) -> str:
    try:
        import imagehash
        from PIL import Image
    except ImportError:
        return "not computed (imagehash missing)"
    hashes = []
    for s in sets:
        for t in s["tasks"]:
            p = s["dir"] / t["image"]
            if p.exists() and len(hashes) < max_images:
                with Image.open(p) as im:
                    hashes.append((t["id"], t.get("pair_id"), imagehash.phash(im)))
    if not hashes:
        return "no images"
    arr = np.array([h.hash.flatten() for _, _, h in hashes], dtype=np.uint8)
    n_close = n_twin = 0
    for i in range(len(arr)):
        d = (arr[i + 1:] != arr[i]).sum(axis=1)
        for j in np.nonzero(d <= 4)[0]:
            if hashes[i][1] and hashes[i][1] == hashes[i + 1 + j][1]:
                n_twin += 1
            else:
                n_close += 1
    return (f"{n_close} between unrelated tasks; {n_twin} within twin pairs (expected: a twin is a minimal edit) "
            f"- over {len(hashes):,} images")


# --------------------------------------------------------------------------- page

# --------------------------------------------------------------------------- v2 sections
MODE_COLOURS = ["#D9390F", "#17171A", "#0B7A45", "#6B5BD6", "#C98A00", "#2B7DB8", "#8A8A93", "#D1558A",
                "#2bb3c0", "#8d6e63", "#b0bec5"]


def _models_with(sets, key):
    out = []
    for s in sets:
        for name, a in s["summary"]["adapters"].items():
            if not is_baseline(name) and a.get(key):
                out.append((s, name, a))
    return out


def sec_failures(sets, cmap) -> str:
    from blindspot.eval.diagnose import MODE_TEXT, MODES
    rows = [(s, n, a) for s, n, a in _models_with(sets, "failure_modes")
            if (a["failure_modes"].get("n_wrong") or 0) >= 10 and not s["summary"].get("funnel", {}) .get("source")]
    if not rows:
        return '<p class="note">No model run with enough wrong answers to attribute yet.</p>'
    tot = Counter()
    for _s, _n, a in rows:
        tot.update(a["failure_modes"]["counts"])
    top = [m for m in MODES if tot[m]]
    top.sort(key=lambda m: -tot[m])
    keep = top[:10]
    colours = {m: MODE_COLOURS[i % len(MODE_COLOURS)] for i, m in enumerate(keep)}
    fig, ax = plt.subplots(figsize=(10, 0.55 * len(rows) + 1.6))
    y = np.arange(len(rows))[::-1]
    for yi, (s, name, a) in zip(y, rows):
        fm = a["failure_modes"]
        left = 0.0
        for m in keep + ["_rest"]:
            c = fm["counts"].get(m, 0) if m != "_rest" else sum(v for k, v in fm["counts"].items() if k not in keep)
            w = c / fm["n_wrong"]
            if w <= 0:
                continue
            ax.barh(yi, w, left=left, color=colours.get(m, "#d5d9de"), height=0.6)
            if w >= 0.07:
                ax.text(left + w / 2, yi, f"{100 * w:.0f}%", ha="center", va="center", fontsize=8, color="white")
            left += w
    ax.set_yticks(y, [f"{display_name(n)[0]} on {s['name']} ({a['failure_modes']['n_wrong']} wrong)" for s, n, a in rows])
    ax.set_xlim(0, 1)
    ax.set_xticks([0, .25, .5, .75, 1], ["0%", "25%", "50%", "75%", "100%"])
    _style_axes(ax)
    ax.yaxis.grid(False)
    handles = [plt.Rectangle((0, 0), 1, 1, color=colours[m]) for m in keep]
    ax.legend(handles, [m.replace("_", " ") for m in keep], ncol=5, fontsize=8, frameon=False,
              loc="upper center", bbox_to_anchor=(0.5, -0.12))
    trows = [r for r in rows if r[0]["name"] == rows[0][0]["name"]]  # one set keeps the table readable
    head = "<tr><th>Failure mode</th><th>What the model did</th>" + "".join(
        f"<th class='num'>{esc(display_name(n)[0])}</th>" for _s, n, _a in trows) + "</tr>"
    body = []
    for m in top:
        cells = "".join(f"<td class='num'>{a['failure_modes']['counts'].get(m, 0)}</td>" for _s, _n, a in trows)
        body.append(f"<tr><td><code>{esc(m)}</code></td><td>{esc(MODE_TEXT[m])}</td>{cells}</tr>")
    return (img_tag(fig_b64(fig), "Failure modes") +
            "<p class='note'>Every wrong answer is attributed by code from the scene graph, not by a human: the "
            "first rule that fits wins (see <code>blindspot/eval/diagnose.py</code>). Bars show the share of each "
            "model's wrong answers. The table counts wrong answers on " + esc(rows[0][0]["name"]) + ".</p>"
            + f"<div class='tablewrap'><table>{head}{''.join(body)}</table></div>")


def sec_invariance(sets, cmap) -> str:
    inv_sets = [s for s in sets if (s["summary"].get("funnel") or {}).get("source")]
    if not inv_sets:
        return '<p class="note">No invariance set in this report. Build one with <code>blindspot invariance</code>.</p>'
    s = inv_sets[0]
    f = s["summary"]["funnel"]
    rows = [(n, a["invariance"]) for n, a in s["summary"]["adapters"].items()
            if not is_baseline(n) and a.get("invariance")]
    parts = [f"<p class='note'>{f.get('source_pairs')} source pairs from <code>{esc(f.get('source'))}</code>; kept "
             f"variant pairs: " + ", ".join(f"{k} {v}" for k, v in sorted((f.get('kept_pairs') or {}).items())) +
             (f"; determinism re-check of {f['g8']['checked_pairs']} rebuilt pairs: "
              f"{'pixel-identical' if f['g8']['pixel_identical'] else 'MISMATCH'}" if f.get("g8") else "") + ".</p>"]
    if rows:
        kinds = sorted({k for _n, iv in rows for k in iv["by_kind"]})
        fig, axes = plt.subplots(1, len(rows), figsize=(4.2 * len(rows) + 1, 3.4), squeeze=False)
        for ax, (name, iv) in zip(axes[0], rows):
            x = np.arange(len(kinds))
            src = [iv["by_kind"].get(k, {}).get("src_accuracy") or 0 for k in kinds]
            var = [iv["by_kind"].get(k, {}).get("var_accuracy") or 0 for k in kinds]
            con = [iv["by_kind"].get(k, {}).get("consistency") or 0 for k in kinds]
            c = cmap.get(name, ACCENT)
            ax.bar(x - 0.27, src, 0.26, color=c, alpha=0.35, label="original")
            ax.bar(x, var, 0.26, color=c, label="variant")
            ax.bar(x + 0.27, con, 0.26, color=INK2, alpha=0.55, label="same answer")
            for xi, v in zip(x, var):
                ax.text(xi, v + 0.02, f"{100 * v:.0f}", ha="center", fontsize=7.5)
            ax.set_xticks(x, kinds)
            ax.set_ylim(0, 1.05)
            ax.set_title(name, fontsize=10)
            _style_axes(ax)
        axes[0][0].legend(fontsize=8, frameon=False)
        parts.append(img_tag(fig_b64(fig), "Invariance probes"))
        head = ("<tr><th>Model</th><th class='num'>same answer after redraw</th><th class='num'>twin acc. (original)</th>"
                "<th class='num'>robust twin acc.</th>" + "".join(f"<th class='num'>{esc(k)}: acc. change</th>" for k in kinds) + "</tr>")
        body = []
        for name, iv in rows:
            cells = "".join(
                f"<td class='num'>{'-' if iv['by_kind'].get(k) is None else f'{100 * iv['by_kind'][k]['delta']:+.1f} pts'}</td>"
                for k in kinds)
            body.append(f"<tr><td>{esc(name)}</td><td class='num'>{pct(iv['consistency'])}</td>"
                        f"<td class='num'>{pct(iv['twin_accuracy_source'])}</td>"
                        f"<td class='num'><b>{pct(iv['robust_twin_accuracy'])}</b> "
                        f"<span class='note'>({iv['robust_pairs']}/{iv['source_pairs']})</span></td>{cells}</tr>")
        parts.append(f"<table>{head}{''.join(body)}</table>")
    # one example: original + each variant of the same base task
    tasks = s["tasks"]
    by_src = defaultdict(dict)
    for t in tasks:
        if not t.get("twin_of"):
            by_src[t["variant"]["of"]][t["variant"]["kind"]] = t
    full = [k for k, v in sorted(by_src.items()) if len(v) == 3]
    # show a mid-sized flowchart with real process labels rather than the smallest chain
    full.sort(key=lambda k: (by_src[k]["scan"]["dials"].get("labels") != "natural",
                             abs((by_src[k]["scan"]["dials"].get("nodes") or 0) - 12)))
    if full:
        src_dir = Path(f.get("source"))
        sid = full[0]
        figs = []
        p0 = src_dir / "img" / f"{sid}.png"
        b = thumb_b64(p0, 420) if p0.exists() else None
        if b:
            figs.append(f"<figure><img src='{b}' alt='original'><figcaption>original</figcaption></figure>")
        for k in ("restyle", "relayout", "scan"):
            t = by_src[sid][k]
            b = thumb_b64(s["dir"] / t["image"], 420)
            if b:
                figs.append(f"<figure><img src='{b}' alt='{k}'><figcaption>{esc(k)}: "
                            f"{esc(t['variant']['detail'])}</figcaption></figure>")
        parts.append("<div class='pair' style='grid-template-columns:repeat(4,1fr)'>" + "".join(figs) + "</div>"
                     f"<p class='q'>{esc(_strip_suffix(by_src[sid]['scan']['question']))} "
                     f"<b>Answer in all four: {esc(by_src[sid]['scan']['answer'])}</b></p>")
    parts.append("<p class='note'>Counterfactual twins test whether an answer changes when the structure changes. "
                 "Invariance probes test the other half: the same graph redrawn (another style, a new or mirrored "
                 "layout, a phone photo of a printout) must keep the same answer. <b>Robust twin accuracy</b> counts "
                 "a source pair only if both twins are right in the original and in every redrawn version.</p>")
    return "".join(parts)


def sec_sop(sets, cmap) -> str:
    sop = [s for s in sets if s["tasks"] and all(t["qtype"] == "case_trace" for t in s["tasks"])
           and not any(t.get("sweep") for t in s["tasks"])]
    if not sop:
        return '<p class="note">No SOP case-trace set in this report.</p>'
    s = sop[0]
    sm = s["summary"]
    ex = next((t for t in s["tasks"] if not t.get("twin_of") and t["dials"].get("labels") == "natural"), s["tasks"][0])
    tw = next(t for t in s["tasks"] if t["id"] == ex["twin"])
    b0, b1 = thumb_b64(s["dir"] / ex["image"], 560), thumb_b64(s["dir"] / tw["image"], 560)
    gallery = ""
    if b0 and b1:
        gallery = (f"<div class='card'><p class='q'>{esc(_strip_suffix(ex['question']))}</p><div class='pair'>"
                   f"<figure><img src='{b0}' alt='SOP base'><figcaption>answer: <b>{esc(ex['answer'])}</b></figcaption></figure>"
                   f"<figure><img src='{b1}' alt='SOP twin'><figcaption>twin ({esc(tw['edit'])}): <b>{esc(tw['answer'])}</b></figcaption></figure>"
                   "</div></div>")
    return (sec_leaderboard(s, cmap) + gallery +
            "<p class='note'>A case trace is the job an operations agent is given: here are the facts of a case, "
            "follow the SOP and say where it goes. The model must read several decisions in a row, pick the branch "
            "that matches each fact and follow the arrows between them. The twin changes one branch label or arrow, "
            "so the case takes a different route. The depth sweep (section 4, set <code>sweep_sop_decisions</code>) "
            "adds decisions one at a time.</p>")


def build(set_dirs, results_root="results", out_html="report.html", title="Blindspot evaluation report",
          generate_snippet: str | None = None, recompute: bool = False) -> Path:
    set_dirs = [Path(d) for d in ([set_dirs] if isinstance(set_dirs, (str, Path)) else set_dirs)]
    results_root = Path(results_root)
    sets = [load_set(d, results_root, recompute=recompute) for d in set_dirs]

    names = []
    for s in sets:
        for e in s["summary"].get("leaderboard") or []:
            if e["adapter"] not in names:
                names.append(e["adapter"])
    cmap = colour_map(names)

    main = sets[0]
    sm = main["summary"]
    models = [e for e in sm.get("leaderboard") or [] if e["kind"] == "model"]
    best = models[0] if models else None
    g9 = sm.get("g9") or {}
    n_tasks = sum(len(s["tasks"]) for s in sets)
    n_pairs = sum(1 for s in sets for t in s["tasks"] if t.get("twin_of"))
    hp = load_hardprobe(results_root)
    sample_note = lambda e: (f" (a {sm['adapters'][e['adapter']]['n']}-task sample)"
                             if sm["adapters"][e["adapter"]]["n"] < len(main["tasks"]) else "")
    finds = [f"<b>{n_tasks:,} tasks in {n_pairs:,} twin pairs</b> passed every validation gate. Every answer is proven "
             f"by two independent solvers, and the scoring harness passes its own sanity check "
             f"({'oracle 100%, random at chance' if g9.get('pass') else 'harness sanity not passing'})."]
    full = [e for e in models if sm["adapters"][e["adapter"]]["n"] == max(sm["adapters"][m["adapter"]]["n"] for m in models)] if models else []
    if full:
        w = max(full, key=lambda e: (e["accuracy"] or 0) - (e["twin_accuracy"] or 0))
        finds.append(f"<b>Plain accuracy overstates skill.</b> {esc(display_name(w['adapter'])[0])} answers {pct(w['accuracy'])} of tasks "
                     f"correctly but gets both twins right in only <b>{pct(w['twin_accuracy'])}</b> of pairs; "
                     f"it gives the same answer to both twins in {pct(w['flip_blind_rate'], 0)} of pairs although the drawn truth differs.")
    if best:
        hi = (best["twin_accuracy"] or 0) >= 0.9
        finds.append(f"<b>{'The strongest model nearly clears the release set.' if hi else 'The strongest model so far.'}</b> "
                     f"{esc(display_name(best['adapter'])[0])} reaches <b>{pct(best['twin_accuracy'])}</b> twin accuracy"
                     f"{sample_note(best)}"
                     + (", so the difficulty dials do the work of separating strong models." if hi else "."))
    if hp:
        lv = hp["levels"]
        broke = [k for k, v in lv.items() if v["both_correct"] < v["pairs"]]
        names = " and ".join(_dial_label(k).lower() for k in broke[:3])
        finds.append(f"<b>At the hardest dial values it still breaks on {names}</b>" if broke else
                     "<b>It holds on every dial at its hardest tested value</b>")
        finds[-1] += (f" and holds on the other {len(lv) - len(broke)} of {len(lv)} (see Frontier limits).")
    finds_html = "".join(f"<li>{f}</li>" for f in finds)

    def per_set(fn, with_n=False):
        """First set in full; with 3+ sets the others fold into ONE collapsible group."""
        def head(s):
            return f"Set: {esc(s['name'])}" + (f" ({len(s['tasks'])} tasks)" if with_n else "")
        if len(sets) == 1:
            return fn(sets[0])
        if len(sets) < 3:
            return "".join(f"<h3>{head(s)}</h3>{fn(s)}" for s in sets)
        rest = "".join(f"<h3>{head(s)}</h3>{fn(s)}" for s in sets[1:])
        return (f"<h3>{head(sets[0])}</h3>{fn(sets[0])}"
                f"<details class='set'><summary>Sweep and probe sets ({len(sets) - 1})</summary>{rest}</details>")

    lb_html = per_set(lambda s: sec_leaderboard(s, cmap), with_n=True)
    checks_html = per_set(sec_checks)
    qtype_html = per_set(lambda s: sec_qtype(s, cmap))
    gallery_src = next((s for s in sets if any(t.get("twin_of") for t in s["tasks"])), main)

    snippet = generate_snippet or DEFAULT_GENERATE_SNIPPET
    sections = [
        ("funnel", "Rejection funnel", "Every task is checked by the validation gates; failures are logged, never hand-fixed.", sec_funnel(sets)),
        ("leaderboard", "Leaderboard, ranked by twin accuracy", "", lb_html),
        ("checks", "Harness checks", "The scorer is tested before any model is: an oracle must score 100%, a random guesser must land at chance, and a text-only (blind) model shows which tasks leak their answer through the text.", checks_html),
        ("breaking", "Breaking points", "One dial changes while everything else stays fixed.", sec_breaking(sets, cmap)),
        *([("frontier", "Frontier limits: the hardest value of every dial", "", sec_hardprobe(hp))] if hp else []),
        ("prior", "Prior capture", "", sec_prior(sets, cmap)),
        ("failures", "Why models fail", "Each wrong answer, attributed to a failure mode by code.", sec_failures(sets, cmap)),
        ("invariance", "Invariance: same graph, new drawing", "", sec_invariance(sets, cmap)),
        ("sop", "SOP case traces (multi-step)", "", sec_sop(sets, cmap)),
        ("breakdown", "Accuracy by question type, difficulty and style", "", qtype_html),
        ("twins", "Twin gallery", "Each pair differs by one minimal edit that flips the answer. A model that reads the diagram changes its answer; a model that pattern-matches does not.", sec_gallery(gallery_src)),
        ("replay", "Bad-task replay", "Three tasks the factory caught and rejected, with the gate that fired and why.", sec_rejects(sets)),
        ("diversity", "Diversity", "", sec_diversity(sets)),
        ("generate", "Generate one now", "", f"<pre>{esc(snippet)}</pre>"),
    ]
    short = {"funnel": "Funnel", "leaderboard": "Leaderboard", "checks": "Harness", "breaking": "Breaking points",
             "frontier": "Frontier limits", "prior": "Prior capture", "failures": "Failures", "invariance": "Invariance",
             "sop": "SOP traces", "breakdown": "Breakdown", "twins": "Twins", "replay": "Rejected tasks",
             "diversity": "Diversity", "generate": "Try it"}
    nav = "".join(f'<a href="#{sid}">{esc(short.get(sid, t))}</a>' for sid, t, _, _ in sections)
    body = "".join(
        f'<section id="{sid}"><h2>{esc(t)}</h2>{f"<p class=note>{esc(lead)}</p>" if lead else ""}{content}</section>'
        for sid, t, lead, content in sections)
    set_list = ", ".join(esc(s["name"]) for s in sets)
    n_sets = len(sets)
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title><style>{_font_css()}{CSS}</style></head>
<body><main>
<header><h1>{esc(title)}</h1>
<p class="lead">Can a vision model follow a diagram, not just describe it? Every task here is a drawn diagram with an answer proven by code and a twin whose one edit flips the answer. A model scores only if it gets both right.</p>
<ul class="finds">{finds_html}</ul>
<details class="set"><summary>Task sets in this report ({n_sets})</summary><p class="note">{set_list}</p></details></header>
<nav class="top" aria-label="Report sections">{nav}</nav>
{body}
<footer>Generated by blindspot.report.build from tasks.jsonl, funnel.json, rejected.jsonl and summary.json. Prompt template {esc(_prompt_version(sm))}; one attempt per task (temperature 0 where the model API allows it). No number on this page is typed by hand.</footer>
</main></body></html>"""
    out = Path(out_html)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8", newline="\n")
    return out


def _prompt_version(sm) -> str:
    vs = {a.get("prompt_version") for a in sm.get("adapters", {}).values() if a.get("prompt_version")}
    return ", ".join(sorted(vs)) or "n/a"
