"""Model adapters. ``make_adapter(spec)`` builds one from a spec string.

Specs: ``oracle`` | ``random`` | ``ollama:<model>`` | ``gemini:<model>`` |
``openai_compat:<model>`` | ``replay:<replies.jsonl>`` | ``blind:<spec>`` (same model, image withheld; G7).
``blind:<model>`` with no known prefix means ``blind:ollama:<model>``.
"""
from __future__ import annotations

from .base import Adapter, AdapterError, slug
from .baselines import OracleAdapter, RandomAdapter, chance_prob, int_support

PREFIXES = ("ollama", "gemini", "openai_compat")


class BlindAdapter(Adapter):
    """Wraps a real adapter and withholds the image (text-only blind control)."""

    blind = True

    def __init__(self, inner: Adapter):
        self.inner = inner
        self.name = f"blind:{inner.name}"
        self.cacheable = inner.cacheable

    def answer(self, task, image_path, prompt):
        return self.inner.answer(task, None, prompt)


def make_adapter(spec: str, **kw) -> Adapter:
    spec = spec.strip()
    if spec == "oracle":
        return OracleAdapter()
    if spec == "random":
        return RandomAdapter()
    if spec.startswith("blind:"):
        inner = spec[len("blind:"):]
        if inner.split(":", 1)[0] not in PREFIXES + ("oracle", "random"):
            inner = "ollama:" + inner
        return BlindAdapter(make_adapter(inner, **kw))
    prefix, _, model = spec.partition(":")
    if not model:
        raise ValueError(f"adapter spec needs a model: {spec!r}")
    if prefix == "ollama":
        from .ollama import OllamaAdapter
        return OllamaAdapter(model, **kw)
    if prefix == "gemini":
        from .gemini import GeminiAdapter
        return GeminiAdapter(model, **kw)
    if prefix == "openai_compat":
        from .openai_compat import OpenAICompatAdapter
        return OpenAICompatAdapter(model, **kw)
    if prefix == "replay":
        from .replay import ReplayAdapter
        return ReplayAdapter(model)
    raise ValueError(f"unknown adapter spec: {spec!r}")


__all__ = ["Adapter", "AdapterError", "BlindAdapter", "OracleAdapter", "RandomAdapter",
           "chance_prob", "int_support", "make_adapter", "slug"]
