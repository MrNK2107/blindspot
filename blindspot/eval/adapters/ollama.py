"""Local Ollama vision model over the HTTP API (/api/chat)."""
from __future__ import annotations

import os

import requests

from .base import Adapter, AdapterError, read_b64, with_retries


class OllamaAdapter(Adapter):
    def __init__(self, model: str, host: str | None = None, timeout: float = 300.0,
                 retries: int = 2, num_ctx: int = 4096, session=None, sleep=None,
                 temperature: float = 0.0, seed: int = 0):
        self.model = model
        self.name = f"ollama:{model}"
        self.host = (host or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").rstrip("/")
        if not self.host.startswith("http"):
            self.host = "http://" + self.host
        self.timeout = timeout
        self.retries = retries
        self.num_ctx = num_ctx
        self.session = session or requests.Session()
        self._sleep = sleep
        self.temperature = temperature
        self.seed = seed

    def payload(self, image_path: str | None, prompt: str) -> dict:
        msg = {"role": "user", "content": prompt}
        if image_path is not None:
            msg["images"] = [read_b64(image_path)]
        return {
            "model": self.model,
            "messages": [msg],
            "stream": False,
            "keep_alive": "5m",
            "options": {"temperature": self.temperature, "seed": self.seed, "num_ctx": self.num_ctx},
        }

    def answer(self, task, image_path, prompt):
        body = self.payload(image_path, prompt)

        def call():
            r = self.session.post(f"{self.host}/api/chat", json=body, timeout=self.timeout)
            if r.status_code >= 500 or r.status_code == 429:
                raise requests.HTTPError(f"HTTP {r.status_code}: {r.text[:200]}")
            if r.status_code >= 400:
                raise AdapterError(f"HTTP {r.status_code}: {r.text[:200]}")
            data = r.json()
            return (data.get("message") or {}).get("content") or ""

        kw = {"sleep": self._sleep} if self._sleep else {}
        return with_retries(call, retries=self.retries, base_delay=3.0,
                            retry_on=(requests.RequestException,), **kw)
