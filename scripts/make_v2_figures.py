#!/usr/bin/env python3
"""README figures for the v2 probes, drawn from the shipped sets (no model calls).

    python scripts/make_v2_figures.py            # writes data/samples/{sop_twins,invariance_strip,scan_severity}.png
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data" / "samples"
BG = "#e9ebef"


def _font(size=20):
    import matplotlib
    path = Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"
    return ImageFont.truetype(str(path), size)


def _tasks(set_dir):
    return [json.loads(line) for line in (set_dir / "tasks.jsonl").read_text(encoding="utf-8").splitlines() if line]


def _crop(im, pad=24):
    """Trim the empty canvas around a clean render (keeps scans whole)."""
    from PIL import ImageChops
    rgb = im.convert("RGB")
    bg = Image.new("RGB", rgb.size, rgb.getpixel((2, 2)))
    box = ImageChops.difference(rgb, bg).getbbox()
    if not box:
        return rgb
    x0, y0, x1, y1 = box
    return rgb.crop((max(0, x0 - pad), max(0, y0 - pad), min(rgb.width, x1 + pad), min(rgb.height, y1 + pad)))


def strip(images, captions, out, h=640, title=None):
    ims = [im.resize((max(1, round(im.width * h / im.height)), h), Image.LANCZOS) for im in images]
    pad, cap, top = 12, 34, (40 if title else 0)
    W = sum(i.width for i in ims) + pad * (len(ims) + 1)
    sheet = Image.new("RGB", (W, h + 2 * pad + cap + top), BG)
    dr = ImageDraw.Draw(sheet)
    if title:
        dr.text((pad, 10), title, fill="#191919", font=_font(22))
    x = pad
    for im, c in zip(ims, captions):
        sheet.paste(im, (x, top + pad))
        dr.text((x, top + pad + h + 6), c, fill="#191919", font=_font(18))
        x += im.width + pad
    sheet.save(out, optimize=True)
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # 1. SOP case trace twin pair: a natural-label chart where a branch swap moves the case
    sop = ROOT / "data" / "sop"
    t = _tasks(sop)
    by = {r["id"]: r for r in t}
    base = next(r for r in t if not r["twin_of"] and r["dials"]["labels"] == "natural"
                and r["edit"].startswith("swap_branch_labels") and r["dials"]["nodes"] <= 16)
    twin = by[base["twin"]]
    strip([_crop(Image.open(sop / base["image"])), _crop(Image.open(sop / twin["image"]))],
          [f"answer: {base['answer']}", f"twin: {twin['answer']}"],
          OUT / "sop_twins.png", h=720)
    (OUT / "sop_twins.txt").write_text(base["question"] + "\n", encoding="utf-8")

    # 2. invariance strip: original + restyle + relayout + scan of one source task
    inv = ROOT / "data" / "invariance"
    src = ROOT / "data" / "release"
    vt = _tasks(inv)
    groups = {}
    for r in vt:
        if not r["twin_of"]:
            groups.setdefault(r["variant"]["of"], {})[r["variant"]["kind"]] = r
    full = [k for k, v in sorted(groups.items()) if len(v) == 3]
    full.sort(key=lambda k: (groups[k]["scan"]["dials"].get("labels") != "natural",
                             abs((groups[k]["scan"]["dials"].get("nodes") or 0) - 12)))
    sid = full[0]
    g = groups[sid]
    strip([_crop(Image.open(src / "img" / f"{sid}.png"))] +
          [(_crop if k != "scan" else (lambda x: x.convert("RGB")))(Image.open(inv / g[k]["image"]))
           for k in ("restyle", "relayout", "scan")],
          ["original", g["restyle"]["variant"]["detail"], g["relayout"]["variant"]["detail"], "phone photo of a printout"],
          OUT / "invariance_strip.png", h=620,
          title=f"Same graph, four drawings. Answer in all four: {g['scan']['answer']}")

    # 3. scan severity levels 0-4 of one flowchart
    sw = ROOT / "data" / "sweeps" / "sweep_scan_severity"
    st = _tasks(sw)
    pid = next(r["variant"]["of"] for r in st if r["family"] == "flowchart" and not r["twin_of"]
               and r["dials"].get("labels") == "natural")
    lv = sorted((r for r in st if r["variant"]["of"] == pid), key=lambda r: r["sweep"]["value"])
    strip([Image.open(sw / r["image"]).convert("RGB") for r in lv], [f"scan level {r['sweep']['value']}" for r in lv],
          OUT / "scan_severity.png", h=520)
    for f in ("sop_twins.png", "invariance_strip.png", "scan_severity.png"):
        print(OUT / f)


if __name__ == "__main__":
    main()
