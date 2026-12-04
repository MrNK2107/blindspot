"""Text measurement and wrapping (DejaVu Sans, which ships with matplotlib)."""
from __future__ import annotations

from functools import lru_cache

import matplotlib

matplotlib.use("Agg")
from matplotlib.font_manager import FontProperties  # noqa: E402
from matplotlib.textpath import TextToPath  # noqa: E402

DPI = 100
_T2P = TextToPath()


def px_to_pt(px: float) -> float:
    return px * 72.0 / DPI


@lru_cache(maxsize=20000)
def text_width(s: str, px: float, weight: str = "normal") -> float:
    """Advance width of `s` in pixels at a font size of `px` pixels."""
    prop = FontProperties(family="DejaVu Sans", weight=weight, size=px)
    w, _h, _d = _T2P.get_text_width_height_descent(s, prop, ismath=False)
    return float(w)


def wrap(label: str, px: float, max_w: float, max_lines: int = 3, weight: str = "normal"):
    """Greedy word wrap. Returns list of lines or None if it does not fit."""
    words = label.split()
    lines, cur = [], ""
    for w in words:
        cand = (cur + " " + w).strip()
        if cur and text_width(cand, px, weight) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        lines.append(cur)
    if len(lines) > max_lines or any(text_width(l, px, weight) > max_w for l in lines):
        return None
    return lines


def block_size(lines, px: float, linespacing: float = 1.2, weight: str = "normal"):
    w = max(text_width(l, px, weight) for l in lines)
    h = px * (1 + (len(lines) - 1) * linespacing) * 1.17
    return w, h
