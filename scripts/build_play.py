"""Build the static playground data: web/play/pairs.json + web/play/img/ from data/release."""
import json, shutil
from pathlib import Path

root = Path(__file__).resolve().parent.parent
src = root / "data" / "release"
out = root / "web" / "play"
(out / "img").mkdir(parents=True, exist_ok=True)
tasks = {t["id"]: t for t in map(json.loads, open(src / "tasks.jsonl", encoding="utf-8"))}
keep = ("id", "family", "qtype", "question", "answer_type", "choices", "answer", "image")
pairs = []
for t in tasks.values():
    if t.get("twin_of") or not t.get("twin"):
        continue
    tw = tasks[t["twin"]]
    pairs.append({"pair": t["pair_id"], "tasks": [{k: x.get(k) for k in keep} for x in (t, tw)]})
    for x in (t, tw):
        shutil.copyfile(src / x["image"], out / "img" / Path(x["image"]).name)
for p in pairs:
    for x in p["tasks"]:
        x["image"] = "img/" + Path(x["image"]).name
json.dump(pairs, open(out / "pairs.json", "w", encoding="utf-8"), separators=(",", ":"))
print(len(pairs), "pairs")
