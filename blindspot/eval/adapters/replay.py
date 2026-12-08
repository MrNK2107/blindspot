"""Replay stored replies from a JSONL file: for models run outside the harness.

Use this for models reached through a chat interface or an agent (no API key): collect one reply
per task id, save ``{"id": ..., "reply": ..., "model": <label>}`` lines, then score them with the
same parser and metrics as every other adapter::

    blindspot eval data/release --model replay:path/to/replies.jsonl --ids sample_ids.txt

The label of the model (the ``model`` field of the first record) becomes the adapter name in the
leaderboard. A task with no stored reply is recorded as an error and is not scored.
Replies are never cached, since the file is the cache.
"""
from __future__ import annotations

import json

from .base import Adapter, AdapterError


class ReplayAdapter(Adapter):
    cacheable = False

    def __init__(self, path: str):
        self.path = path
        self.replies: dict[str, str] = {}
        label = None
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    self.replies[str(rec["id"])] = rec["reply"]
                    label = label or rec.get("model")
        except OSError as exc:
            raise ValueError(f"cannot read replay file {path!r}: {exc}") from exc
        self.name = label or "replay"

    def answer(self, task, image_path, prompt):
        try:
            return self.replies[str(task["id"])]
        except KeyError:
            raise AdapterError(f"no stored reply for {task['id']}") from None
