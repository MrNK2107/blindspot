"""Google Gemini via the google-genai SDK.

Key: env GEMINI_API_KEY, else the first non-empty line of the file named in env
BLINDSPOT_GEMINI_KEY_FILE. The key is never logged.
Rate limiting: a minimum interval between calls (env BLINDSPOT_GEMINI_RPM, default 10
requests per minute) plus exponential backoff on 429 / RESOURCE_EXHAUSTED and 5xx,
honouring a server-suggested retry delay when one is given.
"""
from __future__ import annotations

import os
import re
import time

from .base import Adapter, AdapterError, with_retries


def load_key() -> str:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if key:
        return key
    path = os.environ.get("BLINDSPOT_GEMINI_KEY_FILE")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    return line.strip()
    raise AdapterError("no Gemini key: set GEMINI_API_KEY or BLINDSPOT_GEMINI_KEY_FILE")


class _Retryable(Exception):
    def __init__(self, msg, delay=None):
        super().__init__(msg)
        self.delay = delay


def _status_code(exc) -> int | None:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    m = re.search(r"\b(429|5\d\d)\b", str(exc))
    return int(m.group(1)) if m else None


def _retry_delay(exc) -> float | None:
    m = re.search(r"retry(?:Delay|_delay)?['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", str(exc), re.IGNORECASE)
    return float(m.group(1)) if m else None


class GeminiAdapter(Adapter):
    def __init__(self, model: str, client=None, rpm: float | None = None, retries: int = 5,
                 sleep=time.sleep, clock=time.monotonic):
        self.model = model
        self.name = f"gemini:{model}"
        self._client = client
        self.rpm = float(rpm if rpm is not None else os.environ.get("BLINDSPOT_GEMINI_RPM", 10))
        self.retries = retries
        self._sleep = sleep
        self._clock = clock
        self._last_call = None

    @property
    def client(self):
        if self._client is None:
            from google import genai
            self._client = genai.Client(api_key=load_key())
        return self._client

    def _throttle(self):
        if self.rpm <= 0:
            return
        gap = 60.0 / self.rpm
        now = self._clock()
        if self._last_call is not None and now - self._last_call < gap:
            self._sleep(gap - (now - self._last_call))
        self._last_call = self._clock()

    def answer(self, task, image_path, prompt):
        from google.genai import types

        contents = []
        if image_path is not None:
            with open(image_path, "rb") as f:
                contents.append(types.Part.from_bytes(data=f.read(), mime_type="image/png"))
        contents.append(prompt)
        config = types.GenerateContentConfig(temperature=0)

        def call():
            self._throttle()
            try:
                resp = self.client.models.generate_content(model=self.model, contents=contents, config=config)
            except Exception as exc:  # SDK raises google.genai.errors.APIError subclasses
                code = _status_code(exc)
                if code == 429 or (code is not None and code >= 500) or "RESOURCE_EXHAUSTED" in str(exc):
                    raise _Retryable(str(exc)[:300], _retry_delay(exc)) from exc
                raise AdapterError(f"gemini error: {str(exc)[:300]}") from exc
            return getattr(resp, "text", None) or ""

        return with_retries(call, retries=self.retries, base_delay=5.0, retry_on=(_Retryable,),
                            delay_for=lambda e, a: e.delay if e.delay else 5.0 * (2 ** a),
                            sleep=self._sleep)
