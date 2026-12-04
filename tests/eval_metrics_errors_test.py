"""Errored calls are reported but never scored as wrong answers."""
from blindspot.eval.metrics import adapter_metrics


def test_errors_excluded_from_accuracy():
    tasks = {"A": {"id": "A", "answer": "1", "answer_type": "int", "pair_id": "A"},
             "B": {"id": "B", "answer": "2", "answer_type": "int", "pair_id": "B"}}
    resp = {"A": {"id": "A", "model": "m", "parsed": "1", "correct": True},
            "B": {"id": "B", "model": "m", "parsed": None, "correct": False, "error": "401 bad key"}}
    m = adapter_metrics(tasks, resp, n_boot=10, fit_sweeps=False)
    assert m["n"] == 1 and m["errors"] == 1 and m["accuracy"] == 1.0
