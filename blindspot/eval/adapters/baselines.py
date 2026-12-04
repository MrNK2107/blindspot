"""Harness-sanity baselines (G9): oracle and random."""
from __future__ import annotations

import hashlib
import random as _random

from .base import Adapter

_SIZE_DIALS = ("nodes", "stations_per_line", "stations", "rooms", "lines", "interchanges")


def _task_rng(task: dict, salt: str) -> _random.Random:
    h = hashlib.sha256(f"{salt}:{task.get('id')}:{task.get('sha256', '')}".encode()).hexdigest()
    return _random.Random(int(h[:16], 16))


def int_support(task: dict) -> range:
    """Plausible integer range used by the random baseline: 0..max(size dial), default 0..10."""
    if task.get("int_range"):
        lo, hi = task["int_range"]
        return range(int(lo), int(hi) + 1)
    sizes = []
    for k in _SIZE_DIALS:
        v = (task.get("dials") or {}).get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            sizes.append(int(v))
    hi = max(sizes) if sizes else 10
    hi = max(5, min(30, hi))
    return range(0, hi + 1)


def chance_prob(task: dict) -> float:
    """Probability that the uniform random baseline answers this task correctly."""
    t = task.get("answer_type", "label")
    ans = str(task.get("answer", ""))
    if t == "yesno":
        return 0.5
    if t == "int":
        sup = int_support(task)
        try:
            return 1.0 / len(sup) if int(ans) in sup else 0.0
        except ValueError:
            return 0.0
    choices = task.get("choices") or []
    if not choices:
        return 0.0
    if t == "set":
        k = len(set(choices))
        return 1.0 / (2 ** k - 1) if k else 0.0
    return 1.0 / len(set(choices))


class OracleAdapter(Adapter):
    """Returns the truth wrapped in chatty text, with surface variation the parser must undo."""

    name = "oracle"
    cacheable = False

    def answer(self, task, image_path, prompt):
        rng = _task_rng(task, "oracle")
        t = task.get("answer_type", "label")
        ans = str(task["answer"])
        if t == "yesno":
            ans = rng.choice([ans.capitalize(), ans.upper(), "true" if ans == "yes" else "false"])
        elif t == "set":
            parts = [p for p in ans.split("|") if p]
            rng.shuffle(parts)
            ans = rng.choice([", ", " | ", "; "]).join(parts) if parts else "none"
        elif t == "label":
            ans = rng.choice([ans, ans.upper(), f"  {ans.lower()} ", f"**{ans}**", f'"{ans}".'])
        opener = rng.choice([
            "Let me trace the diagram carefully.",
            "Looking at the arrows one by one, here is what I see.",
            "I will follow the connections step by step.",
        ])
        return f"{opener}\nAfter checking every element, I am confident.\n\nANSWER: {ans}"


class RandomAdapter(Adapter):
    """Uniform guess over choices / a plausible integer range / yes-no. Seeded per task."""

    name = "random"
    cacheable = False

    def answer(self, task, image_path, prompt):
        rng = _task_rng(task, "random")
        t = task.get("answer_type", "label")
        choices = sorted(set(task.get("choices") or []))
        if t == "yesno":
            a = rng.choice(["yes", "no"])
        elif t == "int":
            a = str(rng.choice(list(int_support(task))))
        elif t == "set":
            if not choices:
                a = "unknown"
            else:
                pick = []
                while not pick:
                    pick = [c for c in choices if rng.random() < 0.5]
                a = " | ".join(pick)
        else:
            a = rng.choice(choices) if choices else "unknown"
        return f"Guessing.\nANSWER: {a}"
