"""Stand-alone entry point until cli.py wires these in.

python -m blindspot.eval run --set data/quick --model ollama:gemma3:4b [--limit N] [--max-calls N]
python -m blindspot.eval summarise --set data/quick
python -m blindspot.eval report --set data/quick [--set data/sweep] --out results/report.html
"""
from __future__ import annotations

import argparse
import json


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m blindspot.eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="ask one adapter every task of a set")
    r.add_argument("--set", required=True)
    r.add_argument("--model", required=True, action="append",
                   help="adapter spec; repeatable (oracle, random, ollama:<m>, blind:<m>, gemini:<m>, openai_compat:<m>)")
    r.add_argument("--limit", type=int)
    r.add_argument("--max-calls", type=int, help="hard budget of uncached model calls per adapter")
    r.add_argument("--sample", type=int, help="stratified, pair-preserving subset of at most N tasks")
    r.add_argument("--out", default="results")
    s = sub.add_parser("summarise", help="compute results/<set>/summary.json")
    s.add_argument("--set", required=True)
    s.add_argument("--out", default="results")
    p = sub.add_parser("report", help="build a static report.html")
    p.add_argument("--set", required=True, action="append")
    p.add_argument("--out", default="results")
    p.add_argument("--html", default=None)
    a = ap.parse_args(argv)

    from pathlib import Path
    if a.cmd == "run":
        from .runner import load_tasks, run, sample_ids
        ids = sample_ids(load_tasks(a.set), a.sample) if a.sample else None
        for spec in a.model:
            stats = run(a.set, spec, limit=a.limit, out_root=a.out, max_calls=a.max_calls, ids=ids)
            print(json.dumps(stats))
    elif a.cmd == "summarise":
        from .metrics import summarise
        sm = summarise(a.set, Path(a.out) / Path(a.set).name)
        print(json.dumps({"leaderboard": sm["leaderboard"], "g9": sm["g9"]}, indent=2))
    else:
        from blindspot.report.build import build
        html = a.html or str(Path(a.out) / "report.html")
        print(build(a.set, a.out, html, recompute=True))


if __name__ == "__main__":
    main()
