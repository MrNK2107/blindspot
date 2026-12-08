"""Build the static playground data: web/play/pairs.json + web/play/img/ from data/release."""
import json, shutil
from pathlib import Path

root = Path(__file__).resolve().parent.parent
src = root / "data" / "release"
out = root / "web" / "play"
(out / "img").mkdir(parents=True, exist_ok=True)
tasks = {t["id"]: t for t in map(json.loads, open(src / "tasks.jsonl", encoding="utf-8"))}
keep = ("id", "family", "qtype", "question", "answer_type", "choices", "answer", "image")
DIAL_KEYS = ("nodes", "decisions")
pairs = []
for t in tasks.values():
    if t.get("twin_of") or not t.get("twin"):
        continue
    tw = tasks[t["twin"]]
    pairs.append({"pair": t["pair_id"], "dials": {k: (t.get("dials") or {}).get(k) for k in DIAL_KEYS},
                  "tasks": [{k: x.get(k) for k in keep} for x in (t, tw)]})
    for x in (t, tw):
        shutil.copyfile(src / x["image"], out / "img" / Path(x["image"]).name)
for p in pairs:
    for x in p["tasks"]:
        x["image"] = "img/" + Path(x["image"]).name
json.dump(pairs, open(out / "pairs.json", "w", encoding="utf-8"), separators=(",", ":"))
summ = json.load(open(root / "results" / "release" / "summary.json", encoding="utf-8"))
ref = []
for name, a in summ["adapters"].items():
    if name.startswith("blind:"):
        continue
    ref.append({"name": name.replace("ollama:", "").replace("gemini:", ""), "twin": a["twin"]["twin_accuracy"],
                "acc": a["accuracy"], "flip": a["twin"]["flip_blind_rate"], "pairs": a["twin"]["pairs"]})
ref.sort(key=lambda r: r["twin"])
json.dump(ref, open(out / "ref.json", "w", encoding="utf-8"), separators=(",", ":"))
print(len(pairs), "pairs,", len(ref), "reference models")
