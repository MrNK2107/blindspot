"""Adapter interface (docs/CONTRACT.md) and shared helpers."""
from __future__ import annotations

import base64
import re
import time


class AdapterError(RuntimeError):
    """A model call failed after all retries."""


class Adapter:
    name: str = "adapter"
    #: real model calls are cached and count against --max-calls; local baselines are not
    cacheable: bool = True
    #: True for adapters that never see the image (blind control)
    blind: bool = False

    def answer(self, task: dict, image_path: str | None, prompt: str) -> str:  # pragma: no cover
        raise NotImplementedError


def slug(name: str) -> str:
    """Filesystem-safe directory name for an adapter, e.g. 'ollama:gemma3:4b' -> 'ollama_gemma3_4b'."""
    return re.sub(r"[^A-Za-z0-9.-]+", "_", name).strip("_")


def read_b64(path: str) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("ascii")


def with_retries(fn, *, retries: int = 3, base_delay: float = 2.0, retry_on=(Exception,),
                 delay_for=None, sleep=time.sleep):
    """Call fn(); on a retryable exception wait (exponential backoff or delay_for(exc)) and retry."""
    last = None
    for attempt in range(retries + 1):
        try:
            return fn()
        except retry_on as exc:  # noqa: PERF203
            last = exc
            if attempt == retries:
                break
            wait = delay_for(exc, attempt) if delay_for else None
            sleep(wait if wait is not None else base_delay * (2 ** attempt))
    raise AdapterError(f"failed after {retries + 1} attempts: {last!r}") from last
