#!/usr/bin/env python3
"""Score a hard-dial probe of an externally run model (replies keyed by opaque item ids).

usage: score_replay_probe.py MAP.json BATCH_ROOT LABEL OUT_DIR
Writes OUT_DIR/<set>/replies.jsonl per sweep set and OUT_DIR/summary.json with per-dial accuracy
and twin accuracy, scored with the same parser as every other model.
"""
import json, sys, glob, collections
from pathlib import Path

from blindspot.eval.parser import parse, is_correct
from blindspot.schema import read_jsonl

mp = json.load(open(sys.argv[1])); root = Path(sys.argv[2]); label = sys.argv[3]; out = Path(sys.argv[4])
rep = {}
for f in sorted(glob.glob(str(root / "batch*" / "replies.jsonl"))):
    for ln in open(f, encoding="utf-8"):
        if ln.strip():
            r = json.loads(ln); rep[r["item"]] = r["reply"]
by_set = collections.defaultdict(dict)
for item, (name, tid) in mp.items():
    if item in rep: by_set[name][tid] = rep[item]
summary = {"model": label, "levels": {}}
for name, replies in sorted(by_set.items()):
    tasks = {t["id"]: t for t in read_jsonl(Path("data/sweeps") / name / "tasks.jsonl")}
    d = out / name; d.mkdir(parents=True, exist_ok=True)
    (d / "replies.jsonl").write_text("\n".join(json.dumps({"id": i, "reply": r, "model": label}, ensure_ascii=False)
                                               for i, r in replies.items()) + "\n", encoding="utf-8")
    ok = {i: is_correct(parse(r, tasks[i]), tasks[i]) for i, r in replies.items()}
    pairs = collections.defaultdict(list)
    for i, c in ok.items(): pairs[tasks[i]["pair_id"]].append(c)
    full = {p: v for p, v in pairs.items() if len(v) == 2}
    val = next(iter(tasks[i]["sweep"]["value"] for i in replies))
    summary["levels"][name] = {"dial_value": val, "n": len(ok), "correct": sum(ok.values()),
                               "pairs": len(full), "both_correct": sum(all(v) for v in full.values()),
                               "wrong": sorted(i for i, c in ok.items() if not c)}
(out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
tot = sum(v["n"] for v in summary["levels"].values()); cor = sum(v["correct"] for v in summary["levels"].values())
print(f"{label}: {cor}/{tot} correct at the hardest dial value")
for k, v in summary["levels"].items():
    print(f"  {k:<30} value={v['dial_value']:<4} acc {v['correct']}/{v['n']}  twin {v['both_correct']}/{v['pairs']}")
