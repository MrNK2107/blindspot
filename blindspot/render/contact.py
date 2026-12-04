"""Contact sheets: a grid of sample images from a task set (for README / deck / visual QA)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from ..schema import read_jsonl


def contact_sheet(set_dir, out_png, family=None, n=9, cols=3, cell=560, twins=False, ids=None):
    set_dir = Path(set_dir)
    tasks = [r for r in read_jsonl(set_dir / "tasks.jsonl") if family is None or r["family"] == family]
    if ids:
        picked = [r for r in tasks if r["id"] in ids]
    elif twins:
        bases = [r for r in tasks if r["twin_of"] is None]
        picked = []
        for b in bases[: n // 2]:
            picked += [b] + [r for r in tasks if r["twin_of"] == b["id"]]
    else:
        bases = [r for r in tasks if r["twin_of"] is None]
        # spread over styles / qtypes
        seen, picked = set(), []
        for r in bases:
            key = (r["dials"].get("style"), r["qtype"])
            if key not in seen:
                seen.add(key)
                picked.append(r)
            if len(picked) >= n:
                break
        for r in bases:
            if len(picked) >= n:
                break
            if r not in picked:
                picked.append(r)
    picked = picked[:n]
    rows = (len(picked) + cols - 1) // cols
    pad, cap = 8, 22
    sheet = Image.new("RGB", (cols * (cell + pad) + pad, rows * (cell + pad + cap) + pad), "#e9ebef")
    dr = ImageDraw.Draw(sheet)
    for k, r in enumerate(picked):
        with Image.open(set_dir / r["image"]) as im:
            im = im.convert("RGB")
            im.thumbnail((cell, cell), Image.LANCZOS)
            x = pad + (k % cols) * (cell + pad)
            y = pad + (k // cols) * (cell + pad + cap)
            sheet.paste(im, (x + (cell - im.width) // 2, y + cap + (cell - im.height) // 2))
            dr.text((x + 2, y + 4), f"{r['id']}  {r['qtype']}  {r['dials'].get('style')}  -> {r['answer']}", fill="#222")
    Path(out_png).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png, optimize=True)
    return out_png
