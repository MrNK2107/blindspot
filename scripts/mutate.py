#!/usr/bin/env python3
"""Mutation testing: prove the test suite detects deliberately broken code.

Every mutant below is a single, realistic one-line defect in the generator, the
solvers, the twin logic, a gate, the metric code or the answer parser. The harness
copies the source tree to a scratch directory, applies exactly one mutant, runs the
tests that are supposed to cover it, and records whether the suite failed (the
mutant is "killed") or passed (it "survived").

A surviving mutant is a real hole: that bug could ship and every test would still
be green. The submission reports the kill rate rather than only the pass count.

Usage
    python scripts/mutate.py                     # all mutants, 4 workers
    python scripts/mutate.py --jobs 1            # serial, easier to read
    python scripts/mutate.py --only fc_shortest_path
    python scripts/mutate.py --min-kill-rate 1.0 # exit 1 unless every mutant dies
    python scripts/mutate.py --json results/mutation.json --md results/mutation.md

Exit status: 0 when the kill rate clears --min-kill-rate (default 0.9), 1 otherwise.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ["tests/core_test_flowchart.py", "tests/core_test_routemap.py", "tests/core_test_floorplan.py"]
METRICS = ["tests/eval_runner_metrics_test.py", "tests/eval_metrics_errors_test.py", "tests/eval_g7_test.py"]
PARSER = ["tests/eval_parser_test.py", "tests/eval_runner_metrics_test.py"]
V2 = ["tests/core_test_v2.py"]

#: id, file, old text (must occur exactly once), new text, tests, what the defect is
MUTANTS = [
    # ---------------------------------------------------------------- primary solver
    ("fc_reachability_inverted", "blindspot/solve/primary.py",
     'return "yes" if nx.has_path(g, p["src"], p["dst"]) else "no"',
     'return "no" if nx.has_path(g, p["src"], p["dst"]) else "yes"',
     CORE, "reachability answers yes and no the wrong way round"),
    ("rm_stops_between_off_by_one", "blindspot/solve/primary.py",
     'return str(abs(stops.index(p["src"]) - stops.index(p["dst"])))',
     'return str(abs(stops.index(p["src"]) - stops.index(p["dst"])) + 1)',
     CORE, "stops-between counts one stop too many"),
    ("fc_in_degree_wrong_direction", "blindspot/solve/primary.py",
     'return str(g.in_degree(p["node"]))',
     'return str(g.out_degree(p["node"]))',
     CORE, "in-degree question answered with out-degree"),
    ("fp_wall_graph_column_test", "blindspot/solve/primary.py",
     'vert = p["c1"] == q["c0"] and min(p["r1"], q["r1"]) > max(p["r0"], q["r0"])',
     'vert = p["c0"] == q["c0"] and min(p["r1"], q["r1"]) > max(p["r0"], q["r0"])',
     CORE, "wall test compares left edges, so vertical neighbours are missed"),
    ("rm_interchange_free", "blindspot/solve/primary.py",
     'h.add_edge((s, a), (s, b), weight=1)',
     'h.add_edge((s, a), (s, b), weight=0)',
     CORE, "changing line is free, so minimum interchanges is always 0"),
    ("fc_loop_member_every_node", "blindspot/solve/primary.py",
     'if len(comp) > 1:',
     'if len(comp) >= 1:',
     CORE, "every node counts as a loop member"),
    # ---------------------------------------------------------------- independent solver
    ("ind_bfs_step_two", "blindspot/solve/independent.py",
     'dist[v] = dist[u] + 1',
     'dist[v] = dist[u] + 2',
     CORE, "BFS adds 2 per hop, so the two solvers stop agreeing (G2)"),
    ("ind_reachability_inverted", "blindspot/solve/independent.py",
     'return "yes" if p["dst"] in _bfs_dist(adj, p["src"]) else "no"',
     'return "no" if p["dst"] in _bfs_dist(adj, p["src"]) else "yes"',
     CORE, "independent solver inverts reachability"),
    ("ind_interchange_free", "blindspot/solve/independent.py",
     'dist[(s, m)] = d + 1',
     'dist[(s, m)] = d',
     CORE, "0-1 BFS charges nothing for a line change"),
    # ---------------------------------------------------------------- twins
    ("twin_accepts_non_flipping_pair", "blindspot/twins.py",
     '            a1 = primary.solve(tw, qtype, p)\n            if a1 is None or a1 == a0:',
     '            a1 = primary.solve(tw, qtype, p)\n            if a1 is None:',
     CORE, "a twin whose answer does not change is accepted (the core claim)"),
    ("twin_swap_branch_is_noop", "blindspot/twins.py",
     'outs[0]["label"], outs[1]["label"] = outs[1]["label"], outs[0]["label"]',
     'outs[0]["label"], outs[1]["label"] = outs[0]["label"], outs[1]["label"]',
     CORE, "swapping a decision's branch labels does nothing"),
    ("twin_rm_two_stop_line", "blindspot/twins.py",
     'if len(ln["stops"]) < 3:',
     'if len(ln["stops"]) < 2:',
     CORE, "removing a station may leave a two-stop line"),
    ("twin_fp_unreachable_rooms", "blindspot/twins.py",
     'if not nx.is_connected(primary.fp_door_graph(s)):',
     'if False:',
     CORE, "a twin may cut the floor plan into unreachable rooms"),
    # ---------------------------------------------------------------- gates
    ("gate6_ignores_same_answer", "blindspot/gates/__init__.py",
     'if a0 == a1:',
     'if False:',
     CORE, "G6 stops rejecting a twin whose answer did not change"),
    ("gate6_ignores_identical_pixels", "blindspot/gates/__init__.py",
     'if db is None:',
     'if False:',
     CORE, "G6 stops rejecting pixel-identical twins"),
    ("gate3_allows_ambiguous", "blindspot/gates/__init__.py",
     'if scene["family"] == "flowchart" and qtype in ("next_step", "loop_member", "case_trace"):\n        m = primary.matches(scene, qtype, params)\n        if len(m) != 1:',
     'if scene["family"] == "flowchart" and qtype in ("next_step", "loop_member", "case_trace"):\n        m = primary.matches(scene, qtype, params)\n        if len(m) < 1:',
     CORE, "G3 accepts questions with more than one correct answer"),
    ("gate4_small_font", "blindspot/gates/__init__.py",
     'if rec["font_px"] < 12 or rec["label_px"] < 12:',
     'if rec["font_px"] < 6 or rec["label_px"] < 6:',
     CORE, "G4 accepts illegible type"),
    # ---------------------------------------------------------------- metrics
    ("metric_twin_uses_any", "blindspot/eval/metrics.py",
     'both = sum(1 for v in full.values() if all(resp[i]["correct"] for i in v))',
     'both = sum(1 for v in full.values() if any(resp[i]["correct"] for i in v))',
     METRICS, "twin accuracy credits a pair when only one member is right"),
    ("metric_flip_blind_counts_all_pairs", "blindspot/eval/metrics.py",
     'if pa is not None and pb is not None and same_answer(pa, pb, a):',
     'if pa is not None and pb is not None:',
     METRICS, "flip-blindness counts every answered pair, not just identical answers"),
    ("metric_g7_always_above_chance", "blindspot/eval/metrics.py",
     '"above_chance": len(leaky) > hi,',
     '"above_chance": len(leaky) > -1,',
     METRICS, "G7 always claims the blind model beat chance"),
    # ---------------------------------------------------------------- parser
    ("parser_accepts_empty_answer", "blindspot/eval/parser.py",
     '        if value:\n            last = value',
     '        if True:\n            last = value',
     PARSER, "an empty ANSWER: line is accepted as an answer"),
    ("parser_accepts_many_numbers", "blindspot/eval/parser.py",
     'if len(nums) == 1 and not words:',
     'if len(nums) >= 1 and not words:',
     PARSER, "an integer answer is accepted when the reply holds several numbers"),
    # ---------------------------------------------------------------- v2: case trace, invariance, diagnosis
    ("trace_ignores_facts", "blindspot/solve/primary.py",
     'outs = [o for o in outs if o[2]["label"] == facts[u]]',
     'outs = [o for o in outs if o[2]["label"] != facts[u]]',
     V2, "case trace takes the opposite branch at every decision"),
    ("trace_allows_cycles", "blindspot/solve/primary.py",
     "        if u in route:\n            return None\n",
     "        if u in route:\n            break\n",
     V2, "a looping case is cut off at the revisit and treated as a valid route"),
    ("ind_trace_ignores_facts", "blindspot/solve/independent.py",
     'nxt = [v for v, l in adj[u] if kind[u] != "decision" or l == p["facts"].get(u)]',
     'nxt = [v for v, l in adj[u] if kind[u] != "decision" or l != p["facts"].get(u)]',
     V2, "independent solver takes the wrong branch on case traces (G2 must catch it)"),
    ("trace_options_from_base_only", "blindspot/twins.py",
     'B = sorted(u for u in set(r1) - set(r0) if kind[u] == "step")',
     'B = sorted(u for u in set(r0) - set(r1) if kind[u] == "step")',
     V2, "case-trace options miss the twin's route, so the twin has no answer among them"),
    ("mirror_noop", "blindspot/invariance.py",
     'fx = lambda x, y: (round(W - x, 2), y)  # noqa: E731',
     'fx = lambda x, y: (x, y)  # noqa: E731',
     V2, "the 'mirrored' relayout is the original layout"),
    ("scan_unseeded_noise", "blindspot/invariance.py",
     'noise = np.random.default_rng(prm["noise_seed"])',
     'noise = np.random.default_rng()',
     V2, "scan noise is not seeded, so variant images are not reproducible"),
    ("diag_missed_edit_on_truth", "blindspot/eval/diagnose.py",
     'if partner is not None and at != "yesno" and same_answer(parsed, partner["answer"], task):',
     'if partner is not None and at != "yesno" and same_answer(parsed, task["answer"], task):',
     V2, "missed-edit attribution compares with the task's own answer instead of the twin's"),
    ("inv_consistency_vs_truth", "blindspot/eval/diagnose.py",
     'and same_answer(r["parsed"], s["parsed"], t))',
     'and same_answer(r["parsed"], t["answer"], t))',
     V2, "invariance consistency measures correctness instead of answer stability"),
]


def apply_mutant(work: Path, rel: str, old: str, new: str) -> int:
    path = work / rel
    text = path.read_text(encoding="utf-8")
    n = text.count(old)
    if n != 1:
        raise RuntimeError(f"{rel}: expected exactly 1 occurrence of the mutant target, found {n}")
    line = text[: text.index(old)].count("\n") + 1
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return line


def run_tests(work: Path, tests: list[str], timeout: float) -> tuple[bool, int, str, float]:
    env = dict(os.environ)
    env.update(MPLBACKEND="Agg", PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(work))
    env.pop("PYTEST_ADDOPTS", None)
    cmd = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *tests]
    t0 = time.perf_counter()
    try:
        cp = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
        out = (cp.stdout + cp.stderr).strip().splitlines()
        return cp.returncode != 0, cp.returncode, "\n".join(out[-4:]), time.perf_counter() - t0
    except subprocess.TimeoutExpired:
        return False, -9, f"timeout after {timeout:.0f}s", time.perf_counter() - t0


def base_copy(dest: Path) -> None:
    for name in ("blindspot", "tests", "docs"):
        shutil.copytree(ROOT / name, dest / name,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in ("pyproject.toml", "README.md"):
        shutil.copy2(ROOT / name, dest / name)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--only", action="append", default=None, help="mutant id (repeatable)")
    ap.add_argument("--min-kill-rate", type=float, default=0.9)
    ap.add_argument("--json", type=Path, default=ROOT / "results" / "mutation.json")
    ap.add_argument("--md", type=Path, default=None, help="also write a markdown table")
    args = ap.parse_args()

    chosen = [m for m in MUTANTS if not args.only or m[0] in args.only]
    if args.only:
        missing = set(args.only) - {m[0] for m in chosen}
        if missing:
            ap.error(f"unknown mutant id(s): {', '.join(sorted(missing))}")

    tmp_root = Path(tempfile.mkdtemp(prefix="blindspot-mutate-"))
    base = tmp_root / "base"
    base_copy(base)

    def one(mutant) -> dict:
        mid, rel, old, new, tests, note = mutant
        work = tmp_root / mid
        shutil.copytree(base, work)
        t0 = time.perf_counter()
        try:
            line = apply_mutant(work, rel, old, new)
        except Exception as exc:  # noqa: BLE001 - report, do not abort the run
            return {"id": mid, "file": rel, "line": None, "tests": tests, "note": note,
                    "outcome": "error", "detail": str(exc), "seconds": 0.0}
        killed, code, tail, secs = run_tests(work, tests, args.timeout)
        return {"id": mid, "file": rel, "line": line, "tests": tests, "note": note,
                "outcome": "killed" if killed else "survived",
                "exit_code": code, "detail": tail, "seconds": round(secs, 1)}

    t_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        results = list(pool.map(one, chosen))
    wall = time.perf_counter() - t_start
    shutil.rmtree(tmp_root, ignore_errors=True)

    order = {m[0]: i for i, m in enumerate(MUTANTS)}
    results.sort(key=lambda r: order[r["id"]])
    killed = sum(1 for r in results if r["outcome"] == "killed")
    total = len(results)
    rate = killed / total if total else 0.0
    ok = rate >= args.min_kill_rate

    print(f"{'mutant':36} {'line':>5}  {'outcome':9}  {'tests':>5}  {'secs':>5}  defect")
    for r in results:
        print(f"{r['id']:36} {str(r['line'] or '-'):>5}  {r['outcome']:9}  "
              f"{sum(1 for _ in r['tests']):>5}  {r['seconds']:>5.1f}  {r['note']}")
    survivors = [r for r in results if r["outcome"] != "killed"]
    for r in survivors:
        print(f"\n!! {r['outcome']}: {r['id']}  ({r['file']}:{r['line']})\n   {r['detail']}")

    print(f"\n{killed}/{total} mutants killed  (kill rate {rate:.1%}, minimum {args.min_kill_rate:.0%})"
          f"  in {wall:.0f}s with {args.jobs} worker(s)")
    print("PASS - every seeded defect is caught by the suite" if ok and total and not survivors
          else ("PASS - kill rate above the minimum" if ok else "FAIL - too many mutants survived"))

    payload = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "jobs": args.jobs,
        "wall_seconds": round(wall, 1),
        "total": total,
        "killed": killed,
        "survived": len(survivors),
        "kill_rate": round(rate, 4),
        "min_kill_rate": args.min_kill_rate,
        "median_seconds_per_mutant": round(statistics.median([r["seconds"] for r in results]), 1) if results else None,
        "mutants": results,
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.json}")
    if args.md:
        lines = ["| Mutant | File:line | Defect | Result |", "|---|---|---|---|"]
        for r in results:
            lines.append(f"| `{r['id']}` | `{r['file']}:{r['line']}` | {r['note']} | {'killed' if r['outcome'] == 'killed' else r['outcome']} |")
        lines.append("")
        lines.append(f"**{killed}/{total} killed ({rate:.1%})** in {wall:.0f}s on {args.jobs} workers.")
        args.md.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {args.md}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
