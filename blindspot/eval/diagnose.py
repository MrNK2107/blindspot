"""Why a model is wrong, computed from the scene graph rather than read off by a human.

Every wrong answer gets one failure mode, checked in this order (the first that fits wins):

  unparseable        no ANSWER line the parser could read
  not_in_diagram     a label that is not drawn anywhere in the image (hallucinated)
  missed_edit        the answer that is correct for the *other* twin: the model did not see the one
                     element that differs (non-yes/no questions only; for yes/no every error is the flip)
  commonsense_prior  adversarial-label task: the answer that usually follows, not the drawn arrow
  ignored_compass    floor-plan direction: the room that would be right if north pointed up
  reversed_arrow     flowchart next step: a step that leads INTO the asked node (arrow read backwards)
  wrong_branch       flowchart next step after a decision: the target of the other branch
  skipped_step       flowchart next step: a step two arrows away (one box skipped)
  wrong_turn         case trace: another offered step, i.e. the case was routed down a wrong branch
  wrong_side         floor-plan direction: the room behind a different wall of the asked room
  not_a_loop_step    flowchart loop member: an offered step that no loop passes through
  near_miss_room     floor-plan adjacency: a room touching only one of the two named rooms
  wrong_interchange  route-map interchange: a station where other lines meet
  on_one_line_only   route-map interchange: a station on just one of the two named lines
  off_by_one         a count that is wrong by exactly one
  miscount           a count wrong by two or more
  partial_set        set answer that overlaps the truth but is not equal
  wrong_yes_no       yes/no question answered the other way
  other              none of the above

Invariance metrics compare a model's answers on the invariance set with its answers on the source
tasks: consistency (same parsed answer), accuracy deltas per variant kind, and robust twin accuracy
(a source pair counts only if the model gets both twins right in the original AND in every variant).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from blindspot.schema import read_jsonl

from .parser import norm_label, same_answer

MODES = ("unparseable", "not_in_diagram", "missed_edit", "commonsense_prior", "ignored_compass",
         "wrong_side", "reversed_arrow", "wrong_branch", "skipped_step", "wrong_turn", "not_a_loop_step",
         "near_miss_room", "wrong_interchange", "on_one_line_only",
         "off_by_one", "miscount", "partial_set", "wrong_yes_no", "other")

MODE_TEXT = {
    "unparseable": "no readable answer",
    "not_in_diagram": "named something that is not in the diagram",
    "missed_edit": "gave the other twin's answer (did not see the changed element)",
    "commonsense_prior": "followed common sense instead of the drawn arrow",
    "ignored_compass": "read directions as if north were up (ignored the compass)",
    "wrong_side": "named the room behind a different wall",
    "not_a_loop_step": "picked a step that is on no loop",
    "wrong_interchange": "named an interchange of other lines",
    "on_one_line_only": "named a station on only one of the two lines",
    "reversed_arrow": "read an arrow backwards",
    "wrong_branch": "took the other branch of a decision",
    "skipped_step": "skipped a box (answered two arrows ahead)",
    "wrong_turn": "routed the case down a wrong branch",
    "near_miss_room": "named a room touching only one of the two rooms",
    "off_by_one": "count off by one",
    "miscount": "count off by two or more",
    "partial_set": "listed some lines but not exactly the right ones",
    "wrong_yes_no": "answered yes/no the wrong way",
    "other": "other",
}


def _objs(sc):
    return sc.get("nodes") or sc.get("stations") or sc.get("rooms") or []


def _lab(sc):
    return {o["id"]: o["label"] for o in _objs(sc)}


def _eq(a, b):
    return a is not None and b is not None and norm_label(str(a)) == norm_label(str(b))


def attribute(task: dict, parsed, scene: dict | None, partner: dict | None) -> str:
    """Failure mode of one wrong answer (see module docstring)."""
    if parsed is None:
        return "unparseable"
    at = task.get("answer_type")
    fam, q = task.get("family"), task.get("qtype")
    p = task.get("params") or {}
    if at == "label" and scene is not None:
        if norm_label(parsed) not in {norm_label(v) for v in _lab(scene).values()}:
            return "not_in_diagram"
    if partner is not None and at != "yesno" and same_answer(parsed, partner["answer"], task):
        return "missed_edit"
    if task.get("prior_answer") and _eq(parsed, task["prior_answer"]):
        return "commonsense_prior"
    if scene is not None:
        lab = _lab(scene)
        if fam == "floorplan" and q == "direction" and p.get("room"):
            from blindspot.scenes.floorplan import image_side
            from blindspot.solve.primary import _fp_across
            north_up = _fp_across(scene, p["room"], image_side(p["dir"], 0))
            if any(_eq(parsed, lab[r]) for r in north_up):
                return "ignored_compass"
        if fam == "floorplan" and q == "direction" and p.get("room"):
            from blindspot.solve.primary import _fp_across
            sides = {r for side in "NSEW" for r in _fp_across(scene, p["room"], side)}
            if any(_eq(parsed, lab[r]) for r in sides):
                return "wrong_side"
        if fam == "routemap" and q == "interchange" and p.get("line_a"):
            on = defaultdict(set)
            for ln in scene["lines"]:
                for st in ln["stops"]:
                    on[st].add(ln["name"])
            hit = [sid for sid in on if _eq(parsed, lab.get(sid))]
            if hit:
                lines = on[hit[0]]
                if len(lines & {p["line_a"], p["line_b"]}) == 1:
                    return "on_one_line_only"
                if len(lines) >= 2:
                    return "wrong_interchange"
        if fam == "flowchart" and q == "loop_member":
            if any(_eq(parsed, lab[o]) for o in p.get("options", [])):
                return "not_a_loop_step"
        if fam == "floorplan" and q == "adjacency" and p.get("a"):
            from blindspot.solve.primary import fp_wall_graph
            g = fp_wall_graph(scene)
            one = (set(g[p["a"]]) ^ set(g[p["b"]])) - {p["a"], p["b"]}
            if any(_eq(parsed, lab[r]) for r in one):
                return "near_miss_room"
        if fam == "flowchart" and q == "next_step" and p.get("node"):
            edges = scene["edges"]
            node = p["node"]
            if any(_eq(parsed, lab[e["src"]]) for e in edges if e["dst"] == node):
                return "reversed_arrow"
            if p.get("branch"):
                other = [e["dst"] for e in edges if e["src"] == node and e["label"] and e["label"] != p["branch"]]
                if any(_eq(parsed, lab[d]) for d in other):
                    return "wrong_branch"
            first = {e["dst"] for e in edges if e["src"] == node}
            second = {e["dst"] for e in edges if e["src"] in first} - first - {node}
            if any(_eq(parsed, lab[d]) for d in second):
                return "skipped_step"
        if fam == "flowchart" and q == "case_trace":
            if any(_eq(parsed, lab[o]) for o in p.get("options", [])):
                return "wrong_turn"
    if at == "int":
        try:
            d = abs(int(parsed) - int(task["answer"]))
        except (TypeError, ValueError):
            return "other"
        return "off_by_one" if d == 1 else "miscount"
    if at == "set":
        a = {norm_label(x) for x in str(parsed).split("|")}
        b = {norm_label(x) for x in str(task["answer"]).split("|")}
        if a & b:
            return "partial_set"
    if at == "yesno":
        return "wrong_yes_no"
    return "other"


def load_scenes(set_dir: Path) -> dict:
    f = Path(set_dir) / "scenes.jsonl"
    return {r["id"]: r["scene"] for r in read_jsonl(f)} if f.exists() else {}


def failure_modes(tasks: dict, resp: dict, scenes: dict) -> dict:
    """Counts of failure modes over wrong, non-errored answers, overall and per family/qtype."""
    total = Counter()
    by_q = defaultdict(Counter)
    examples = defaultdict(list)
    n_wrong = 0
    for tid, t in tasks.items():
        r = resp.get(tid)
        if r is None or r.get("error") or r.get("correct"):
            continue
        n_wrong += 1
        partner_id = t.get("twin") or t.get("twin_of")
        partner = tasks.get(partner_id) if partner_id else None
        mode = attribute(t, r.get("parsed"), scenes.get(tid), partner)
        total[mode] += 1
        by_q[f"{t['family']}/{t['qtype']}"][mode] += 1
        if len(examples[mode]) < 3:
            examples[mode].append({"id": tid, "answer": t["answer"], "parsed": r.get("parsed")})
    share = {m: round(total[m] / n_wrong, 4) for m in MODES if total[m]} if n_wrong else {}
    return {"n_wrong": n_wrong, "counts": {m: total[m] for m in MODES if total[m]}, "share": share,
            "by_qtype": {k: dict(v) for k, v in sorted(by_q.items())},
            "examples": dict(examples)}


# ------------------------------------------------------------------ invariance
def invariance_metrics(tasks: dict, resp: dict, src_tasks: dict, src_resp: dict) -> dict:
    """Compare answers on variants with answers on their source tasks (same model)."""
    per_kind = defaultdict(lambda: {"n": 0, "src_correct": 0, "var_correct": 0, "consistent": 0,
                                    "broke": 0, "fixed": 0})
    for tid, t in tasks.items():
        v = t.get("variant") or {}
        src_id = v.get("of")
        r, s = resp.get(tid), src_resp.get(src_id)
        if not src_id or r is None or s is None or r.get("error") or s.get("error"):
            continue
        k = per_kind[v["kind"]]
        k["n"] += 1
        k["src_correct"] += bool(s["correct"])
        k["var_correct"] += bool(r["correct"])
        k["consistent"] += (r.get("parsed") is not None and s.get("parsed") is not None
                            and same_answer(r["parsed"], s["parsed"], t))
        k["broke"] += bool(s["correct"]) and not r["correct"]
        k["fixed"] += (not s["correct"]) and bool(r["correct"])
    out = {}
    for kind, k in sorted(per_kind.items()):
        n = k["n"]
        out[kind] = dict(k, src_accuracy=round(k["src_correct"] / n, 4) if n else None,
                         var_accuracy=round(k["var_correct"] / n, 4) if n else None,
                         delta=round((k["var_correct"] - k["src_correct"]) / n, 4) if n else None,
                         consistency=round(k["consistent"] / n, 4) if n else None)
    # robust twin accuracy over source pairs whose every variant pair was answered
    var_pairs = defaultdict(list)
    for tid, t in tasks.items():
        v = t.get("variant") or {}
        if v.get("of"):
            var_pairs[src_tasks[v["of"]]["pair_id"]].append(tid)
    both_src = robust = n_pairs = 0
    for spid, vids in var_pairs.items():
        src_ids = [i for i, t in src_tasks.items() if t["pair_id"] == spid]
        if len(src_ids) != 2 or not all(i in src_resp and not src_resp[i].get("error") for i in src_ids):
            continue
        if not all(i in resp and not resp[i].get("error") for i in vids):
            continue
        n_pairs += 1
        ok_src = all(src_resp[i]["correct"] for i in src_ids)
        both_src += ok_src
        robust += ok_src and all(resp[i]["correct"] for i in vids)
    all_n = sum(k["n"] for k in per_kind.values())
    all_c = sum(k["consistent"] for k in per_kind.values())
    return {"by_kind": out, "tasks": all_n,
            "consistency": round(all_c / all_n, 4) if all_n else None,
            "source_pairs": n_pairs, "twin_accuracy_source": round(both_src / n_pairs, 4) if n_pairs else None,
            "robust_twin_accuracy": round(robust / n_pairs, 4) if n_pairs else None,
            "robust_pairs": robust}
