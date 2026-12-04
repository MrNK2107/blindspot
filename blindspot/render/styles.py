"""Render styles. Only the look changes; the answer never does.

Fill colours are distinct from background, edges and text so the pixel gate (G5) can segment
node shapes by colour.
"""

STYLES = {
    "clean": {
        "bg": "#ffffff",
        "fill": {"start": "#c8ecd4", "end": "#c8ecd4", "step": "#dbe8f8", "decision": "#fde7b0"},
        "stroke": {"start": "#2f7d4f", "end": "#2f7d4f", "step": "#3b5f8f", "decision": "#a8781a"},
        "text": "#1d2430",
        "edge": "#47505e",
        "label_text": "#1d2430",
        "label_bg": "#ffffff",
        "lw": 1.6,
        "sketch": None,
        # route maps
        "lines": ["#d6343c", "#1f6fd1", "#1e9a4a", "#f0a30a", "#8e44ad", "#e3618f"],
        "station_fill": "#ffffff",
        "station_edge": "#1d2430",
    },
    "dark": {
        "bg": "#1b1e26",
        "fill": {"start": "#1f5a3a", "end": "#1f5a3a", "step": "#24476e", "decision": "#7a5612"},
        "stroke": {"start": "#7fd6a2", "end": "#7fd6a2", "step": "#8fb5e6", "decision": "#f2c35c"},
        "text": "#eef1f6",
        "edge": "#b8c0cc",
        "label_text": "#eef1f6",
        "label_bg": "#1b1e26",
        "lw": 1.6,
        "sketch": None,
        "lines": ["#ff5c63", "#4ea3ff", "#3ccf75", "#ffc23d", "#c084fc", "#ff8fb8"],
        "station_fill": "#1b1e26",
        "station_edge": "#eef1f6",
    },
    "sketch": {
        "bg": "#fbf8ef",
        "fill": {"start": "#cdebc0", "end": "#cdebc0", "step": "#d5e3f3", "decision": "#f8dca0"},
        "stroke": {"start": "#3d4a3a", "end": "#3d4a3a", "step": "#38414e", "decision": "#4d4330"},
        "text": "#262a33",
        "edge": "#3a3f48",
        "label_text": "#262a33",
        "label_bg": "#fbf8ef",
        "lw": 1.8,
        "sketch": (1.2, 90.0, 6.0),
        "lines": ["#d94a4a", "#3576c9", "#2f9a55", "#e39a1d", "#8d5bb5", "#d9668f"],
        "station_fill": "#fbf8ef",
        "station_edge": "#262a33",
    },
}

STYLE_NAMES = tuple(STYLES)


def hex_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
