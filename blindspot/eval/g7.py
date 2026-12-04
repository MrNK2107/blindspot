"""G7 blind control as a callable for the gates (core's gates/ may call this).

``blind_control(tasks, adapter_spec)`` asks a text-only model each question with no
image. With ``tries=1`` (tonight's default) one call at temperature 0 per task; a
task the blind model answers correctly is "leaky". With ``tries=3, min_correct=2``
you get PLAN.md's rule (leaky if right in at least 2 of 3 tries); tries after the
first use temperature 0.7 and a different seed so the samples can differ.
Responses are cached (results/cache) exactly like runner calls.
"""
from __future__ import annotations

from pathlib import Path

from blindspot.schema import public_view

from .adapters import make_adapter
from .cache import Cache, cache_key
from .parser import is_correct, parse
from .prompt import build_prompt, prompt_sha


def _adapter_for_try(spec: str, k: int):
    if k == 0:
        return make_adapter(spec)
    inner = spec[len("blind:"):] if spec.startswith("blind:") else spec
    if inner.startswith("ollama:") or ":" not in inner:
        return make_adapter("blind:" + inner, temperature=0.7, seed=k)
    return make_adapter("blind:" + inner)  # other providers: same settings, cache key differs by try


def blind_control(tasks, adapter_spec: str = "blind:ollama:gemma3:4b", tries: int = 1, min_correct: int = 1,
                  cache_root="results/cache", adapters=None) -> dict[str, dict]:
    """Return {task id: {"correct": k, "tries": n, "verdict": "leaky"|"clean", "answers": [...]}}."""
    if not adapter_spec.startswith("blind:"):
        adapter_spec = "blind:" + adapter_spec
    adapters = adapters or [_adapter_for_try(adapter_spec, k) for k in range(tries)]
    cache = Cache(Path(cache_root))
    out = {}
    for task in tasks:
        prompt = build_prompt(task)
        k_right, answers = 0, []
        for k, ad in enumerate(adapters):
            key = cache_key(f"{ad.name}#try{k}" if k else ad.name, task.get("sha256") or task["id"],
                            prompt_sha(prompt))
            hit = cache.get(key) if ad.cacheable else None
            if hit is None:
                reply = ad.answer(public_view(task), None, prompt)
                if ad.cacheable:
                    cache.put(key, {"model": ad.name, "id": task["id"], "reply": reply, "try": k})
            else:
                reply = hit["reply"]
            p = parse(reply, task)
            answers.append(p)
            k_right += int(is_correct(p, task))
        out[task["id"]] = {"correct": k_right, "tries": len(adapters), "answers": answers,
                           "verdict": "leaky" if k_right >= min_correct else "clean"}
    return out
