"""v2 features: case_trace (multi-hop SOP), invariance probes, failure-mode attribution."""
import io
import json
import random

import numpy as np
import pytest
from PIL import Image

from blindspot import invariance as inv
from blindspot import twins
from blindspot.eval import diagnose as D
from blindspot.generate import build_set, make_fc_pair
from blindspot.questions import flowchart as QF
from blindspot.render import layout
from blindspot.scenes import flowchart as SF
from blindspot.schema import public_view, read_jsonl
from blindspot.solve import independent, primary


def _toy():
    """Start -> Check -> (Yes: A | No: B) -> Gate -> (Yes: C | No: End2) ; A,B -> Gate ; C -> End."""
    nodes = [("s", "start", "Start"), ("d1", "decision", "Check?"), ("a", "step", "A"), ("b", "step", "B"),
             ("d2", "decision", "Gate?"), ("c", "step", "C"), ("e", "end", "End"), ("x", "end", "Exit")]
    edges = [("s", "d1", None), ("d1", "a", "Yes"), ("d1", "b", "No"), ("a", "d2", None), ("b", "d2", None),
             ("d2", "c", "Yes"), ("d2", "x", "No"), ("c", "e", None)]
    return {"family": "flowchart", "layout": "TB", "labels": "natural", "domain": None, "prior": {},
            "nodes": [{"id": i, "kind": k, "label": lab} for i, k, lab in nodes],
            "edges": [{"id": f"e{k}", "src": s, "dst": d, "label": lab, "back": False}
                      for k, (s, d, lab) in enumerate(edges)]}


# ------------------------------------------------------------------ case_trace
def test_route_follows_the_facts():
    sc = _toy()
    assert primary.fc_route(sc, {"d1": "Yes", "d2": "Yes"}) == ["s", "d1", "a", "d2", "c", "e"]
    assert primary.fc_route(sc, {"d1": "No", "d2": "No"}) == ["s", "d1", "b", "d2", "x"]
    assert primary.fc_route(sc, {"d1": "Yes"}) is None  # missing fact for d2


def test_case_trace_answer_and_independent_solver_agree():
    sc = _toy()
    p = {"facts": {"d1": "No", "d2": "Yes"}, "fact_order": ["d2", "d1"], "options": ["a", "b", "x"]}
    assert primary.solve(sc, "case_trace", p) == "B"
    assert independent.solve(sc, "case_trace", p) == "B"
    p2 = dict(p, options=["a", "b", "c"])  # B and C both on the route: not unique
    assert primary.solve(sc, "case_trace", p2) is None
    assert independent.solve(sc, "case_trace", p2) is None


def test_route_rejects_a_case_that_loops_forever():
    sc = _toy()
    sc["edges"].append({"id": "eb", "src": "c", "dst": "d1", "label": None, "back": True})
    sc["edges"] = [e for e in sc["edges"] if not (e["src"] == "c" and e["dst"] == "e")]
    assert primary.fc_route(sc, {"d1": "Yes", "d2": "Yes"}) is None
    assert independent.solve(sc, "case_trace", {"facts": {"d1": "Yes", "d2": "Yes"}, "options": ["c"]}) is None


def test_trace_candidates_flip_the_route_and_solvers_agree():
    n_checked = 0
    for seed in range(25):
        rng = random.Random(seed)
        sc = SF.generate(rng, 14, 3, 1, "TB", "natural", max_layers=20)
        if sc is None:
            continue
        for p, a0, tw, a1, ed in twins.trace_candidates(sc, rng, limit=3):
            assert a0 != a1
            assert independent.solve(sc, "case_trace", p) == a0
            assert independent.solve(tw, "case_trace", p) == a1
            on0 = [o for o in p["options"] if o in primary.fc_route(sc, p["facts"])]
            on1 = [o for o in p["options"] if o in primary.fc_route(tw, p["facts"])]
            assert len(on0) == 1 and len(on1) == 1
            assert sorted(p["fact_order"]) == sorted(p["facts"])
            n_checked += 1
    assert n_checked >= 10


def test_case_trace_question_lists_every_fact_and_option():
    sc = _toy()
    p = {"facts": {"d1": "No", "d2": "Yes"}, "fact_order": ["d2", "d1"], "options": ["a", "b", "x"]}
    q = QF.text(sc, "case_trace", p)
    assert '"Gate?" = Yes; "Check?" = No' in q
    assert '"A", "B", "Exit"' in q and q.endswith("'ANSWER: <answer>'.")
    assert "case_trace" not in QF.QTYPES  # v1 release set must stay byte-identical


def test_case_trace_pair_is_deterministic():
    req = {"nodes": 12, "decisions": 3, "loops": 0, "crossings": None, "layout": "TB", "labels": "natural"}
    a = make_fc_pair(11, req, "case_trace", "clean", "FC-T1")
    b = make_fc_pair(11, req, "case_trace", "clean", "FC-T1")
    assert len(a.tasks) == 2
    assert [t["sha256"] for t in a.tasks] == [t["sha256"] for t in b.tasks]
    assert a.tasks[0]["answer"] != a.tasks[1]["answer"]
    assert a.tasks[0]["choices"] == a.tasks[1]["choices"] and len(a.tasks[0]["choices"]) >= 3


# ------------------------------------------------------------------ invariance
def test_mirror_layout_is_an_involution():
    rng = random.Random(3)
    sc = SF.generate(rng, 10, 2, 0, "TB", "natural", max_layers=20)
    while sc is None:
        sc = SF.generate(rng, 10, 2, 0, "TB", "natural", max_layers=20)
    lay = layout.build(sc, rng)
    m = inv.mirror_layout(lay)
    assert m["nodes"] != lay["nodes"]
    mm = inv.mirror_layout(m)
    for k, n in lay["nodes"].items():
        assert abs(mm["nodes"][k]["cx"] - n["cx"]) < 0.02 and abs(mm["nodes"][k]["cy"] - n["cy"]) < 0.02


def test_scan_degrade_is_deterministic_and_changes_pixels():
    im = Image.new("RGB", (200, 160), "white")
    for x in range(40, 160):
        im.putpixel((x, 80), (0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    prm = inv.scan_params(1234)
    a, b = inv.scan_degrade(buf.getvalue(), prm), inv.scan_degrade(buf.getvalue(), prm)
    assert a == b
    out = np.asarray(Image.open(io.BytesIO(a)).convert("RGB"))
    assert out.shape[:2] != (160, 200)  # margin + downscale
    assert inv.scan_params(1234) == prm and inv.scan_params(1235) != prm


@pytest.fixture(scope="module")
def small_release(tmp_path_factory):
    d = tmp_path_factory.mktemp("rel")
    build_set(d, "all", 8, seed=5, g8_fraction=0.0, log=lambda *_: None)
    return d


def test_invariance_set_keeps_answers_and_twins(small_release, tmp_path):
    out = tmp_path / "inv"
    f = inv.build_invariance(small_release, out, n_pairs=6, log=lambda *_: None)
    src = {r["id"]: r for r in read_jsonl(small_release / "tasks.jsonl")}
    kept = list(read_jsonl(out / "tasks.jsonl"))
    assert kept and f["kept"] == len(kept)
    kinds = {r["variant"]["kind"] for r in kept}
    assert {"restyle", "scan"} <= kinds
    pairs = {}
    for r in kept:
        s = src[r["variant"]["of"]]
        assert r["answer"] == s["answer"] and r["question"] == s["question"]
        assert r["id"].endswith("-T") == bool(s.get("twin_of"))
        assert (out / r["image"]).exists()
        pairs.setdefault(r["pair_id"], []).append(r)
    assert all(len(v) == 2 for v in pairs.values())
    pub = [json.loads(line) for line in open(out / "public_tasks.jsonl", encoding="utf-8")]
    assert all("of" not in (r.get("variant") or {}) and "answer" not in r for r in pub)
    assert inv.determinism_check(out, small_release, n=3)["pixel_identical"]


# ------------------------------------------------------------------ failure modes
def _fc_task(qtype, answer, params, at="label", prior=None):
    return {"id": "t", "family": "flowchart", "qtype": qtype, "answer": answer, "answer_type": at,
            "params": params, "prior_answer": prior, "choices": None}


def test_attribution_modes_on_a_known_scene():
    sc = _toy()
    t = _fc_task("next_step", "A", {"node": "d1", "branch": "Yes"})
    partner = dict(t, answer="C")
    assert D.attribute(t, None, sc, partner) == "unparseable"
    assert D.attribute(t, "Refund", sc, partner) == "not_in_diagram"
    assert D.attribute(t, "C", sc, partner) == "missed_edit"
    assert D.attribute(t, "B", sc, partner) == "wrong_branch"
    assert D.attribute(t, "Start", sc, partner) == "reversed_arrow"
    assert D.attribute(t, "Gate?", sc, partner) == "skipped_step"
    t2 = _fc_task("next_step", "A", {"node": "d1", "branch": "Yes"}, prior="B")
    assert D.attribute(t2, "B", sc, None) == "commonsense_prior"
    t3 = _fc_task("shortest_path", "3", {"src": "s", "dst": "c"}, at="int")
    assert D.attribute(t3, "4", sc, dict(t3, answer="2")) == "off_by_one"
    assert D.attribute(t3, "2", sc, dict(t3, answer="2")) == "missed_edit"
    assert D.attribute(t3, "7", sc, None) == "miscount"
    t4 = _fc_task("reachability", "yes", {"src": "s", "dst": "x"}, at="yesno")
    assert D.attribute(t4, "no", sc, dict(t4, answer="no")) == "wrong_yes_no"
    t5 = _fc_task("case_trace", "A", {"facts": {"d1": "Yes", "d2": "Yes"}, "options": ["a", "b", "x"]})
    assert D.attribute(t5, "Exit", sc, None) == "wrong_turn"


def test_attribution_ignored_compass():
    # 2x2 plan, north arrow points left (north=270 means up on the page is east)
    sc = {"family": "floorplan", "north": 90, "doors": [],
          "rooms": [{"id": "r0", "label": "Lab", "r0": 0, "r1": 1, "c0": 0, "c1": 1},
                    {"id": "r1", "label": "Shop", "r0": 0, "r1": 1, "c0": 1, "c1": 2},
                    {"id": "r2", "label": "Cafe", "r0": 1, "r1": 2, "c0": 0, "c1": 1},
                    {"id": "r3", "label": "Den", "r0": 1, "r1": 2, "c0": 1, "c1": 2}]}
    from blindspot.solve.primary import _fp_across
    from blindspot.scenes.floorplan import image_side
    truth = _fp_across(sc, "r2", image_side("N", sc["north"]))
    north_up = _fp_across(sc, "r2", image_side("N", 0))
    assert truth != north_up and north_up == ["r0"]
    t = {"family": "floorplan", "qtype": "direction", "answer_type": "label", "params": {"room": "r2", "dir": "N"},
         "answer": "x", "prior_answer": None}
    assert D.attribute(t, "Lab", sc, None) == "ignored_compass"


def test_failure_modes_and_invariance_metrics():
    src = {"P": {"id": "P", "pair_id": "P", "twin": "P-T", "family": "flowchart", "qtype": "x",
                 "answer": "A", "answer_type": "label"},
           "P-T": {"id": "P-T", "pair_id": "P", "twin_of": "P", "family": "flowchart", "qtype": "x",
                   "answer": "B", "answer_type": "label"}}
    var = {"P~scan": dict(src["P"], id="P~scan", pair_id="P~scan", twin="P~scan-T", variant={"kind": "scan", "of": "P"}),
           "P~scan-T": dict(src["P-T"], id="P~scan-T", pair_id="P~scan", twin_of="P~scan",
                            variant={"kind": "scan", "of": "P-T"})}
    src_resp = {"P": {"parsed": "A", "correct": True}, "P-T": {"parsed": "B", "correct": True}}
    var_resp = {"P~scan": {"parsed": "A", "correct": True}, "P~scan-T": {"parsed": "A", "correct": False}}
    m = D.invariance_metrics(var, var_resp, src, src_resp)
    assert m["by_kind"]["scan"]["consistency"] == 0.5 and m["by_kind"]["scan"]["broke"] == 1
    assert m["twin_accuracy_source"] == 1.0 and m["robust_twin_accuracy"] == 0.0
    # consistently wrong is still consistent: stability is not correctness
    wrong_src = {"P": {"parsed": "C", "correct": False}, "P-T": {"parsed": "C", "correct": False}}
    wrong_var = {"P~scan": {"parsed": "C", "correct": False}, "P~scan-T": {"parsed": "C", "correct": False}}
    m2 = D.invariance_metrics(var, wrong_var, src, wrong_src)
    assert m2["consistency"] == 1.0 and m2["by_kind"]["scan"]["var_accuracy"] == 0.0
    fm = D.failure_modes(var, var_resp, {})
    assert fm["n_wrong"] == 1 and fm["counts"] == {"missed_edit": 1}


def test_rescore_reparses_stored_replies_without_new_calls(tmp_path):
    from blindspot.eval.runner import rescore
    sd = tmp_path / "setx"
    sd.mkdir()
    task = {"id": "RM-1", "pair_id": "RM-1", "family": "routemap", "qtype": "line_membership", "answer": "Blue|Green",
            "answer_type": "set", "choices": ["Blue", "Green", "Red"], "image": "img/RM-1.png", "question": "q"}
    (sd / "tasks.jsonl").write_text(json.dumps(task) + "\n", encoding="utf-8")
    rd = tmp_path / "res" / "setx" / "m"
    rd.mkdir(parents=True)
    row = {"id": "RM-1", "model": "m", "reply": "ANSWER: blue line | green line", "parsed": "blue line|green line",
           "correct": False}
    (rd / "responses.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    out = rescore(sd, tmp_path / "res", log=None)
    assert out["m"] == {"to_correct": 1, "to_wrong": 0, "parsed_changed": 1}
    new = json.loads((rd / "responses.jsonl").read_text(encoding="utf-8"))
    assert new["correct"] is True and new["parsed"] == "Blue|Green" and new["reply"] == row["reply"]


def test_scan_severity_levels_get_harsher_and_are_valid_kinds():
    ps = [inv.scan_params(99, lvl) for lvl in inv.SCAN_LEVELS]
    assert ps[0]["angle"] == 0 and ps[0]["noise"] == 0 and ps[0]["scale"] == 1.0
    for a, b in zip(ps, ps[1:]):
        assert abs(b["angle"]) > abs(a["angle"]) and b["noise"] > a["noise"]
        assert b["scale"] < a["scale"] and b["jpeg"] < a["jpeg"] and b["blur"] > a["blur"]
    assert inv.valid_kind("scan4") and inv.valid_kind("relayout")
    assert not inv.valid_kind("scan9") and not inv.valid_kind("blur")
