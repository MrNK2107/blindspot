import io
import random

import numpy as np
import pytest
from PIL import Image

from blindspot import gates as G
from blindspot import twins
from blindspot.questions import routemap as QR
from blindspot.render import routemap as RR
from blindspot.routemap_pipeline import make_rm_pair
from blindspot.scenes import routemap as SR
from blindspot.solve import independent, primary


def _scene(seed=0, L=3, S=8, I=3, shape="straight"):
    for k in range(seed, seed + 40):
        sc = SR.generate(random.Random(k), L, S, I, shape)
        if sc:
            try:
                return sc, RR.build(sc)
            except RR.RMLayoutError:
                continue
    raise AssertionError("no scene")


@pytest.mark.parametrize("L,S,I,shape", [(2, 6, 1, "straight"), (3, 8, 3, "curved"), (4, 7, 4, "straight")])
def test_generator_dials_exact(L, S, I, shape):
    sc, _ = _scene(0, L, S, I, shape)
    assert len(sc["lines"]) == L
    assert all(len(ln["stops"]) == S for ln in sc["lines"])
    on = {}
    for ln in sc["lines"]:
        for s in ln["stops"]:
            on[s] = on.get(s, 0) + 1
    assert sum(1 for v in on.values() if v > 1) == I
    labels = [s["label"] for s in sc["stations"]]
    assert len(set(labels)) == len(labels)


def test_solvers_agree():
    for seed in range(8):
        sc, _ = _scene(seed * 3, 4, 7, 4, "curved" if seed % 2 else "straight")
        ids = [s["id"] for s in sc["stations"]]
        for a in ids[::2]:
            for b in ids[1::3]:
                p = {"src": a, "dst": b}
                assert primary.solve(sc, "min_interchanges", p) == independent.solve(sc, "min_interchanges", p)
            assert primary.solve(sc, "line_membership", {"station": a}) == independent.solve(sc, "line_membership", {"station": a})
        for ln in sc["lines"]:
            p = {"line": ln["name"], "src": ln["stops"][0], "dst": ln["stops"][-1]}
            assert primary.solve(sc, "stops_between", p) == independent.solve(sc, "stops_between", p) == str(len(ln["stops"]) - 1)
        names = [ln["name"] for ln in sc["lines"]]
        for a in names:
            for b in names:
                if a < b:
                    p = {"line_a": a, "line_b": b}
                    assert primary.solve(sc, "interchange", p) == independent.solve(sc, "interchange", p)


def test_min_interchanges_known_case():
    sc = {"family": "routemap", "stations": [{"id": k, "label": k.upper()} for k in "abcde"],
          "lines": [{"name": "Red", "stops": ["a", "b", "c"]}, {"name": "Blue", "stops": ["c", "d"]},
                    {"name": "Green", "stops": ["d", "e"]}]}
    p = {"src": "a", "dst": "e"}
    assert primary.solve(sc, "min_interchanges", p) == independent.solve(sc, "min_interchanges", p) == "2"
    assert primary.solve(sc, "line_membership", {"station": "c"}) == "Blue|Red"


def test_render_deterministic_and_gates_pass():
    sc, lay = _scene(1, 3, 8, 3, "curved")
    for style in ("clean", "dark", "sketch"):
        a = RR.render(sc, lay, style)
        b = RR.render(sc, lay, style)
        assert a[0] == b[0]
        assert G.g4_routemap(sc, a[2])[0]
        ok, why = G.g5_routemap(sc, a[0], style, a[2])
        assert ok, why


def test_g5_detects_missing_station_dot():
    sc, lay = _scene(2, 3, 8, 3)
    png, _sha, rec = RR.render(sc, lay, "clean")
    img = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).copy()
    sid = next(s for ln in sc["lines"] for s in ln["stops"][1:-1]
               if sum(s in l2["stops"] for l2 in sc["lines"]) == 1)
    x0, y0, x1, y1 = [int(v) for v in rec["stations"][sid]]
    col = img[(y0 + y1) // 2, x0 - 6].copy() if x0 > 6 else img[y0 - 6, (x0 + x1) // 2].copy()
    img[y0:y1, x0:x1] = col  # paint the dot over with line colour
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG")
    assert not G.g5_routemap(sc, buf.getvalue(), "clean", rec)[0]


@pytest.mark.parametrize("qtype", QR.QTYPES)
def test_pair_passes_and_flips(qtype):
    req = {"lines": 3, "stations": 8, "interchanges": 3, "shape": "straight"}
    for seed in range(8):
        res = make_rm_pair(seed, req, qtype, "clean", "RM-T")
        if res.tasks:
            break
    assert res.tasks, res.rejected
    base, twin = res.tasks
    assert base["answer"] != twin["answer"] and base["question"] == twin["question"]
    for r in res.tasks:
        assert all(r["gates"][g] is True for g in ("G1", "G2", "G3", "G4", "G5"))
    assert twin["gates"]["G6"] is True


def test_move_station_keeps_question_labels():
    sc, _ = _scene(4)
    ed = {"op": "move_station", "station": sc["stations"][0]["id"], "other": sc["stations"][1]["id"]}
    tw = twins.rm_apply(sc, ed)
    assert sorted(s["label"] for s in tw["stations"]) == sorted(s["label"] for s in sc["stations"])
    p = {"station": sc["stations"][0]["id"]}
    tp = twins.rm_translate(p, sc, tw)
    assert tp["station"] == sc["stations"][1]["id"]

def test_independent_solver_counts_line_changes():
    sc = {"family": "routemap",
          "stations": [{"id": k, "label": k.upper()} for k in "abcd"],
          "lines": [{"name": "Red", "stops": ["a", "b"]},
                    {"name": "Blue", "stops": ["b", "c"]},
                    {"name": "Green", "stops": ["c", "d"]}]}
    q = {"src": "a", "dst": "d"}
    assert primary.solve(sc, "min_interchanges", q) == "2"
    assert independent.solve(sc, "min_interchanges", q) == "2"
    assert independent.solve(sc, "min_interchanges", {"src": "a", "dst": "b"}) == "0"


def test_twin_removing_a_station_needs_a_three_stop_line():
    line3 = {"family": "routemap", "stations": [{"id": k, "label": k.upper()} for k in "abc"],
             "lines": [{"name": "Red", "stops": ["a", "b", "c"]}]}
    # dropping "b" would leave a two-stop line, which is not a route map any more
    assert twins.rm_apply(line3, {"op": "remove_station", "station": "b"}) is None
    line4 = {"family": "routemap", "stations": [{"id": k, "label": k.upper()} for k in "abcd"],
             "lines": [{"name": "Red", "stops": ["a", "b", "c", "d"]}]}
    tw = twins.rm_apply(line4, {"op": "remove_station", "station": "b"})
    assert tw is not None and tw["lines"][0]["stops"] == ["a", "c", "d"]
