import io
import json
import random

import numpy as np
import pytest
from PIL import Image

from blindspot import gates as G
from blindspot import twins
from blindspot.generate import build_set, make_fc_pair
from blindspot.questions import flowchart as QF
from blindspot.render import draw, geom, layout
from blindspot.scenes import flowchart as SF
from blindspot.schema import read_jsonl
from blindspot.solve import independent, primary


def _scene(seed=0, n=12, d=3, l=1, lo="TB", lab="natural", target=None):
    rng = random.Random(seed)
    for _ in range(50):
        sc = SF.generate(rng, n, d, l, lo, lab, max_layers=20)
        if sc:
            return sc, rng
    raise AssertionError("no scene")


def test_generator_respects_dials():
    for seed in range(15):
        sc, _ = _scene(seed, n=14, d=3, l=1)
        assert len(sc["nodes"]) == 14
        assert sum(n["kind"] == "decision" for n in sc["nodes"]) == 3
        assert sum(e["back"] for e in sc["edges"]) == 1
        labels = [n["label"] for n in sc["nodes"]]
        assert len(set(labels)) == len(labels)
        for n in sc["nodes"]:
            if n["kind"] == "decision":
                outs = sorted(e["label"] for e in sc["edges"] if e["src"] == n["id"])
                assert outs == ["No", "Yes"]


def test_solvers_agree_on_random_questions():
    for seed in range(20):
        sc, rng = _scene(seed, n=rng_n(seed), d=seed % 5, l=min(seed % 5, seed % 3))
        ids = [n["id"] for n in sc["nodes"]]
        for a in ids:
            for b in ids[::3]:
                for q in ("reachability", "shortest_path"):
                    p = {"src": a, "dst": b}
                    assert primary.solve(sc, q, p) == independent.solve(sc, q, p)
            assert primary.solve(sc, "in_degree", {"node": a}) == independent.solve(sc, "in_degree", {"node": a})
            for br in ("Yes", "No", None):
                p = {"node": a, "branch": br}
                assert primary.solve(sc, "next_step", p) == independent.solve(sc, "next_step", p)
        p = {"options": ids[1:5]}
        assert primary.solve(sc, "loop_member", p) == independent.solve(sc, "loop_member", p)


def rng_n(seed):
    return [8, 12, 16, 20][seed % 4]


def test_crossing_count_exact():
    polys = {"a": [(0, 0), (10, 10)], "b": [(0, 10), (10, 0)], "c": [(20, 0), (20, 10)]}
    assert geom.count_crossings(polys)[0] == 1
    polys["d"] = [(-5, 5), (30, 5)]
    assert geom.count_crossings(polys)[0] == 4


def _laid(seed0, **kw):
    for seed in range(seed0, seed0 + 30):
        sc, rng = _scene(seed, **kw)
        try:
            return sc, layout.build(sc, rng, target_crossings=kw.get("target"))
        except layout.LayoutError:
            continue
    raise AssertionError("no layout")


def test_layout_crossing_dial_matches_measurement():
    sc, lay = _laid(3, n=16, d=4, l=1)
    assert lay["crossings"] == layout.measure_crossings(lay, sc["edges"])


def test_render_is_byte_identical():
    sc, lay = _laid(5)
    for style in ("clean", "dark", "sketch"):
        a = draw.render_flowchart(sc, lay, style)
        b = draw.render_flowchart(sc, lay, style)
        assert a[0] == b[0] and a[1] == b[1]


@pytest.mark.parametrize("qtype", QF.QTYPES)
def test_pair_passes_all_gates_and_flips(qtype):
    req = {"nodes": 12, "decisions": 3, "loops": 1, "crossings": None, "layout": "TB", "labels": "natural"}
    for seed in range(8):
        res = make_fc_pair(seed, req, qtype, "clean", "FC-T")
        if res.tasks:
            break
    assert res.tasks, res.rejected
    base, twin = res.tasks
    assert base["answer"] != twin["answer"]
    assert base["question"] == twin["question"]
    for r in (base, twin):
        for g in ("G1", "G2", "G3", "G4", "G5"):
            assert r["gates"][g] is True
    assert twin["gates"]["G6"] is True


def test_adversarial_prior_differs_from_answer():
    req = {"nodes": 12, "decisions": 3, "loops": 0, "crossings": None, "layout": "TB", "labels": "adversarial"}
    hits = 0
    for seed in range(10):
        res = make_fc_pair(seed, req, "next_step", "clean", "FC-A")
        if res.tasks and res.tasks[0]["prior_answer"]:
            assert res.tasks[0]["prior_answer"] != res.tasks[0]["answer"]
            hits += 1
    assert hits >= 1


def _rendered(seed=7):
    sc, lay = _laid(seed)
    png, _sha, rec = draw.render_flowchart(sc, lay, "clean")
    return sc, lay, png, rec


def test_g4_catches_overlapping_nodes():
    sc, lay, png, rec = _rendered()
    assert G.g4_flowchart(sc, rec)[0]
    ids = list(rec["nodes"])
    rec["nodes"][ids[1]] = list(rec["nodes"][ids[2]])
    assert not G.g4_flowchart(sc, rec)[0]


def test_g4_catches_small_font():
    sc, lay, png, rec = _rendered()
    rec["font_px"] = 10
    ok, why = G.g4_flowchart(sc, rec)
    assert not ok and "font" in why


def test_g5_counts_shapes_from_pixels():
    sc, lay, png, rec = _rendered()
    assert G.g5_flowchart(sc, png, "clean")[0]
    img = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).copy()
    nid = next(n["id"] for n in sc["nodes"] if n["kind"] == "step")
    x0, y0, x1, y1 = [int(v) for v in rec["nodes"][nid]]
    img[y0 - 1:y1 + 2, x0 - 1:x1 + 2] = 255  # erase one step box
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG")
    assert not G.g5_flowchart(sc, buf.getvalue(), "clean")[0]


def test_g6_rejects_nonlocal_diff_and_same_answer():
    sc, lay, png, rec = _rendered()
    img = np.asarray(Image.open(io.BytesIO(png)).convert("RGB")).copy()
    img[5:10, 5:10] = 0
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, format="PNG")
    assert not G.g6_twin("a", "b", png, buf.getvalue(), (500, 500, 600, 600))[0]
    assert not G.g6_twin("a", "a", png, buf.getvalue(), (0, 0, 20, 20))[0]
    assert G.g6_twin("a", "b", png, buf.getvalue(), (0, 0, 20, 20))[0]


def test_twin_edit_is_minimal():
    sc, rng = _scene(11)
    for ed in twins.fc_edits(sc, rng)[:30]:
        tw = twins.fc_apply(sc, ed)
        if tw is None:
            continue
        a = {e["id"]: e for e in sc["edges"]}
        b = {e["id"]: e for e in tw["edges"]}
        diff = sum(1 for k in a if a[k] != b.get(k))
        assert diff <= 2  # swap touches two edge labels, others exactly one edge
        assert [n["label"] for n in tw["nodes"]] == [n["label"] for n in sc["nodes"]]


def test_build_set_writes_contract_files(tmp_path):
    f = build_set(tmp_path / "s", "flowchart", 4, seed=2, log=lambda *a: None)
    d = tmp_path / "s"
    for name in ("tasks.jsonl", "public_tasks.jsonl", "rejected.jsonl", "funnel.json", "diversity.json"):
        assert (d / name).exists()
    tasks = list(read_jsonl(d / "tasks.jsonl"))
    pub = list(read_jsonl(d / "public_tasks.jsonl"))
    assert f["kept"] == len(tasks) == len(pub) == 2 * f["pairs_kept"]
    assert all("answer" not in r and "gates" not in r for r in pub)
    for r in tasks:
        assert (d / r["image"]).exists()
        assert r["question"].endswith("'ANSWER: <answer>'.")
        assert isinstance(r["answer"], str)
    funnel = json.loads((d / "funnel.json").read_text())
    assert set(funnel) >= {"generated", "rejected_by", "kept"}

def _decision_scene():
    return {"family": "flowchart",
            "nodes": [{"id": "n0", "label": "Start", "kind": "start"},
                      {"id": "n1", "label": "Stock free", "kind": "decision"},
                      {"id": "n2", "label": "Pack order", "kind": "step"},
                      {"id": "n3", "label": "Cancel order", "kind": "end"}],
            "edges": [{"id": "e0", "src": "n0", "dst": "n1", "label": ""},
                      {"id": "e1", "src": "n1", "dst": "n2", "label": "Yes"},
                      {"id": "e2", "src": "n1", "dst": "n3", "label": "No"}]}


def test_twin_swap_branch_labels_actually_swaps_them():
    sc = _decision_scene()
    p = {"node": "n1", "branch": "Yes"}
    assert primary.solve(sc, "next_step", p) == "Pack order"
    tw = twins.fc_apply(sc, {"op": "swap_branch_labels", "node": "n1"})
    assert tw is not None
    assert [e["label"] for e in tw["edges"]] == ["", "No", "Yes"]
    assert primary.solve(tw, "next_step", p) == "Cancel order"
    # a three-way decision has no single editable branch, so the edit is refused
    sc["edges"].append({"id": "e3", "src": "n1", "dst": "n0", "label": "Maybe"})
    assert twins.fc_apply(sc, {"op": "swap_branch_labels", "node": "n1"}) is None


def test_g6_rejects_pixel_identical_twins():
    sc, lay, png, rec = _rendered()
    ok, why = G.g6_twin("a", "b", png, png, (0, 0, 20, 20))
    assert not ok and "identical" in why

def test_g3_rejects_a_branch_with_two_destinations():
    sc = _decision_scene()
    sc["edges"][2]["label"] = "Yes"     # both branches now say Yes: two correct next steps
    ok, why = G.g3_unique(sc, "next_step", {"node": "n1", "branch": "Yes"})
    assert not ok and "2 objects" in why
