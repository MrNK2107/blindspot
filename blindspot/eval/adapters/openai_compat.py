"""Any OpenAI-compatible chat-completions endpoint (base URL + key from the environment).

Env: BLINDSPOT_OPENAI_BASE_URL (or OPENAI_BASE_URL, default https://api.openai.com/v1)
and BLINDSPOT_OPENAI_API_KEY (or OPENAI_API_KEY).
"""
from __future__ import annotations

import os

import requests

from .base import Adapter, AdapterError, read_b64, with_retries


class OpenAICompatAdapter(Adapter):
    def __init__(self, model: str, base_url: str | None = None, api_key: str | None = None,
                 timeout: float = 120.0, retries: int = 4, session=None, sleep=None):
        self.model = model
        self.name = f"openai_compat:{model}"
        self.base_url = (base_url or os.environ.get("BLINDSPOT_OPENAI_BASE_URL")
                         or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self._key = api_key if api_key is not None else (
            os.environ.get("BLINDSPOT_OPENAI_API_KEY") or os.environ.get("OPENAI_API_KEY") or "")
        self.timeout = timeout
        self.retries = retries
        self.session = session or requests.Session()
        self._sleep = sleep

    def payload(self, image_path, prompt):
        content = [{"type": "text", "text": prompt}]
        if image_path is not None:
            content.append({"type": "image_url",
                            "image_url": {"url": "data:image/png;base64," + read_b64(image_path)}})
        return {"model": self.model, "temperature": 0,
                "messages": [{"role": "user", "content": content}]}

    def answer(self, task, image_path, prompt):
        if not self._key:
            raise AdapterError("no API key: set BLINDSPOT_OPENAI_API_KEY or OPENAI_API_KEY")
        body = self.payload(image_path, prompt)
        headers = {"Authorization": f"Bearer {self._key}"}

        def call():
            r = self.session.post(f"{self.base_url}/chat/completions", json=body,
                                  headers=headers, timeout=self.timeout)
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}")
            if r.status_code >= 400:
                raise AdapterError(f"HTTP {r.status_code}: {r.text[:200]}")
            data = r.json()
            return data["choices"][0]["message"].get("content") or ""

        kw = {"sleep": self._sleep} if self._sleep else {}
        return with_retries(call, retries=self.retries, base_delay=4.0,
                            retry_on=(requests.RequestException,), **kw)
