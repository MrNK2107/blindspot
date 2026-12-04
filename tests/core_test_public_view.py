"""public_tasks.jsonl must never carry anything that reveals or regenerates the answer."""
from pathlib import Path

from blindspot.schema import PRIVATE_FIELDS, public_view, read_jsonl

ROOT = Path(__file__).resolve().parents[1]


def test_public_view_strips_private_fields():
    task = {"id": "X", "question": "q", "answer": "a", "gates": {}, "spec": {"seed": 1},
            "params": {}, "prior_answer": "b", "edit": "reverse_edge(e1)", "answer_type": "label"}
    view = public_view(task)
    assert set(view) == {"id", "question", "answer_type"}


def test_released_public_files_have_no_private_fields():
    files = list((ROOT / "data").glob("**/public_tasks.jsonl"))
    for f in files:
        for row in read_jsonl(f):
            assert not (set(row) & set(PRIVATE_FIELDS)), f
