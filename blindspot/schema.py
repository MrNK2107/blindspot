"""Task record schema and JSONL helpers (see docs/CONTRACT.md)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Iterator

# Fields a model under test must never see. "spec"/"params" hold the generator seed and scene
# parameters (enough to regenerate the answer), "prior_answer" is the known commonsense answer,
# "edit" names the twin's changed element.
PRIVATE_FIELDS = ("answer", "gates", "answer_alts", "spec", "params", "prior_answer", "edit")
ANSWER_TYPES = ("label", "int", "yesno", "set")


def read_jsonl(path: str | Path) -> Iterator[dict]:
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def write_jsonl(path: str | Path, rows: Iterable[dict]) -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
            n += 1
    return n


def public_view(task: dict) -> dict:
    return {k: v for k, v in task.items() if k not in PRIVATE_FIELDS}


def set_answer(values: Iterable[str]) -> str:
    """Canonical string for a set answer."""
    return "|".join(sorted({v.strip() for v in values}, key=str.lower))
