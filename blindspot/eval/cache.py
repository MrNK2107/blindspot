"""On-disk response cache: results/cache/<key>.json, key = sha256(model + task sha256 + prompt sha)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path


def cache_key(model: str, task_sha: str, prompt_sha: str) -> str:
    return hashlib.sha256(f"{model}\n{task_sha}\n{prompt_sha}".encode("utf-8")).hexdigest()


class Cache:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def get(self, key: str) -> dict | None:
        p = self.path(key)
        if not p.exists():
            return None
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None

    def put(self, key: str, record: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        p = self.path(key)
        tmp = p.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False)
        os.replace(tmp, p)  # atomic: a killed run never leaves a half-written entry
