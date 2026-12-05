"""Resumable, cached, budgeted evaluation runner.

``run(set_dir, adapter_spec)`` asks one adapter every task of a set and writes
``results/<set>/<adapter-slug>/responses.jsonl`` (docs/CONTRACT.md). Real model
calls are cached under ``results/cache/`` so a rerun is free; ``max_calls`` is a
hard budget on *uncached* calls and the run stops cleanly when it is reached.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from blindspot.schema import public_view, read_jsonl

from .adapters import Adapter, AdapterError, make_adapter, slug
from .cache import Cache, cache_key
from .parser import is_correct, parse
from .prompt import PROMPT_VERSION, build_prompt, prompt_sha


def load_tasks(set_dir: str | Path) -> list[dict]:
    return list(read_jsonl(Path(set_dir) / "tasks.jsonl"))


def order_by_pair(tasks: list[dict]) -> list[dict]:
    """Keep twins adjacent (first-seen pair order) so --limit never splits a pair."""
    groups: dict[str, list[dict]] = {}
    for t in tasks:
        groups.setdefault(t.get("pair_id") or t["id"], []).append(t)
    return [t for g in groups.values() for t in g]


def sample_ids(tasks: list[dict], max_tasks: int, seed: int = 0) -> list[str]:
    """Deterministic subset of at most ``max_tasks`` ids for a budgeted run.

    Whole twin pairs are kept together, and the budget is split evenly over strata
    (sweep dial level, else family/qtype) so every breakdown and every sweep level
    keeps some tasks.
    """
    import random

    groups: dict[str, list[dict]] = {}
    for t in order_by_pair(tasks):
        groups.setdefault(t.get("pair_id") or t["id"], []).append(t)
    strata: dict[str, list[list[dict]]] = {}
    for g in groups.values():
        t = g[0]
        s = t.get("sweep")
        key = f"sweep:{s['dial']}={s['value']}" if s else f"{t.get('family')}/{t.get('qtype')}"
        strata.setdefault(key, []).append(g)
    rng = random.Random(seed)
    for k in sorted(strata):
        rng.shuffle(strata[k])
    chosen, n = [], 0
    keys = sorted(strata)
    while n < max_tasks and any(strata[k] for k in keys):
        for k in keys:
            if strata[k] and n + len(strata[k][0]) <= max_tasks:
                g = strata[k].pop()
                chosen.extend(t["id"] for t in g)
                n += len(g)
            elif strata[k] and n + len(strata[k][0]) > max_tasks:
                strata[k] = []
    return chosen


def _task_sha(task: dict, set_dir: Path) -> str:
    if task.get("sha256"):
        return task["sha256"]
    img = set_dir / task["image"]
    return hashlib.sha256(img.read_bytes()).hexdigest() if img.exists() else task["id"]


def run(set_dir, adapter_spec, limit: int | None = None, out_root="results", max_calls: int | None = None,
        ids=None, adapter: Adapter | None = None, log=print, max_consecutive_errors: int = 5) -> dict:
    set_dir = Path(set_dir)
    adapter = adapter or make_adapter(adapter_spec)
    tasks = order_by_pair(load_tasks(set_dir))
    if ids is not None:
        wanted = set(ids)
        tasks = [t for t in tasks if t["id"] in wanted]
    if limit is not None:
        tasks = tasks[:limit]

    out_dir = Path(out_root) / set_dir.name / slug(adapter.name)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache = Cache(Path(out_root) / "cache")
    stats = {"adapter": adapter.name, "set": set_dir.name, "prompt_version": PROMPT_VERSION,
             "n": 0, "calls": 0, "cached": 0, "errors": 0, "correct": 0, "unparseable": 0,
             "stopped_by_budget": False, "aborted": False, "call_seconds": 0.0}
    t0 = time.monotonic()
    consecutive_errors = 0
    with open(out_dir / "responses.jsonl", "w", encoding="utf-8", newline="\n") as out, \
            open(out_dir / "run.log", "a", encoding="utf-8") as runlog:

        def say(msg):
            runlog.write(time.strftime("%H:%M:%S ") + msg + "\n")
            runlog.flush()
            if log:
                log(msg)

        say(f"run {adapter.name} on {set_dir.name}: {len(tasks)} tasks, max_calls={max_calls}")
        for i, task in enumerate(tasks, 1):
            prompt = build_prompt(task)
            image_path = None if adapter.blind else str(set_dir / task["image"])
            key = cache_key(adapter.name, _task_sha(task, set_dir), prompt_sha(prompt))
            hit = cache.get(key) if adapter.cacheable else None
            error = None
            if hit is not None:
                reply, latency, cached = hit["reply"], hit.get("latency_s"), True
                stats["cached"] += 1
            else:
                if adapter.cacheable and max_calls is not None and stats["calls"] >= max_calls:
                    stats["stopped_by_budget"] = True
                    say(f"budget of {max_calls} calls reached after {i - 1} tasks; stopping cleanly")
                    break
                view = task if adapter.name == "oracle" else public_view(task)
                start = time.monotonic()
                try:
                    reply = adapter.answer(view, image_path, prompt)
                except AdapterError as exc:
                    reply, error = None, str(exc)[:300]
                latency = round(time.monotonic() - start, 3)
                cached = False
                if adapter.cacheable:
                    stats["calls"] += 1
                    stats["call_seconds"] += latency
                    if error is None:
                        cache.put(key, {"model": adapter.name, "id": task["id"], "reply": reply,
                                        "latency_s": latency, "prompt_version": PROMPT_VERSION})
            parsed = parse(reply, task) if error is None else None
            correct = is_correct(parsed, task)
            rec = {"id": task["id"], "model": adapter.name, "reply": reply, "parsed": parsed,
                   "correct": correct, "latency_s": latency, "cached": cached, "prompt_version": PROMPT_VERSION}
            if error:
                rec["error"] = error
                stats["errors"] += 1
                consecutive_errors += 1
            else:
                consecutive_errors = 0
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            stats["n"] += 1
            stats["correct"] += int(correct)
            stats["unparseable"] += int(parsed is None and error is None)
            if i % 10 == 0 or i == len(tasks):
                per = stats["call_seconds"] / stats["calls"] if stats["calls"] else 0.0
                say(f"[{i}/{len(tasks)}] correct={stats['correct']} calls={stats['calls']} "
                    f"cached={stats['cached']} errors={stats['errors']} "
                    f"avg={per:.1f}s/call eta~{per * (len(tasks) - i) / 60:.1f}min")
            if consecutive_errors >= max_consecutive_errors:
                stats["aborted"] = True
                say(f"aborting: {consecutive_errors} consecutive errors, last: {error}")
                break
    stats["elapsed_s"] = round(time.monotonic() - t0, 2)
    stats["call_seconds"] = round(stats["call_seconds"], 2)
    stats["accuracy"] = round(stats["correct"] / stats["n"], 4) if stats["n"] else None
    with open(out_dir / "run.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2)
    return stats


def rescore(set_dir, out_root="results", log=print) -> dict:
    """Re-parse every stored reply of every adapter on a set with the current parser.
    Model replies are never re-requested; only "parsed" and "correct" can change. Returns per-adapter
    counts of changed verdicts, so a parser fix is visible rather than silent."""
    set_dir = Path(set_dir)
    tasks = {t["id"]: t for t in load_tasks(set_dir)}
    out = {}
    root = Path(out_root) / set_dir.name
    for d in sorted(root.iterdir()) if root.exists() else []:
        f = d / "responses.jsonl"
        if not f.exists():
            continue
        rows = [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
        changed = {"to_correct": 0, "to_wrong": 0, "parsed_changed": 0}
        for r in rows:
            t = tasks.get(r["id"])
            if t is None or r.get("error"):
                continue
            parsed = parse(r.get("reply"), t)
            correct = is_correct(parsed, t)
            if parsed != r.get("parsed"):
                changed["parsed_changed"] += 1
            if correct and not r.get("correct"):
                changed["to_correct"] += 1
            if r.get("correct") and not correct:
                changed["to_wrong"] += 1
            r["parsed"], r["correct"] = parsed, correct
        with open(f, "w", encoding="utf-8", newline="\n") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        name = rows[0]["model"] if rows else d.name
        out[name] = changed
        if log and any(changed.values()):
            log(f"[rescore] {set_dir.name} / {name}: {changed}")
    return out
