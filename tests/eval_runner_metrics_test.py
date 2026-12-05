import json
from pathlib import Path

import numpy as np
import pytest

from blindspot.eval import metrics, runner
from blindspot.eval.adapters.base import Adapter, AdapterError
from blindspot.schema import read_jsonl

MINI = Path(__file__).parent / "fixtures" / "miniset"
TASKS = {t["id"]: t for t in read_jsonl(MINI / "tasks.jsonl")}


class Scripted(Adapter):
    """Fake model: answers from a table (id -> answer text); counts calls."""

    def __init__(self, name, table, blind=False, fail=()):
        self.name, self.table, self.blind, self.fail = name, table, blind, set(fail)
        self.calls, self.images = 0, []

    def answer(self, task, image_path, prompt):
        self.calls += 1
        self.images.append(image_path)
        assert "answer" not in task  # real adapters only ever see the public view
        if task["id"] in self.fail:
            raise AdapterError("boom")
        return f"thinking...\nANSWER: {self.table.get(task['id'], 'no idea')}"


def model_table():
    # gets the first twin of every pair right, the second wrong with the *same* answer (flip-blind),
    # answers the adversarial task with the prior, and degrades along the nodes sweep
    tab = {"FC-000001": "Pack order", "FC-000001-T": "Pack order",
           "FC-000002": "Cancel order",
           "FC-000003": "yes", "FC-000003-T": "no",
           "RM-000001": "Red, Blue", "RM-000001-T": "Red | Blue"}
    for tid, t in TASKS.items():
        if t.get("sweep"):
            n = t["sweep"]["value"]
            tab[tid] = t["answer"] if n <= 6 else "99"
    return tab


def run_all(tmp_path):
    out = tmp_path / "results"
    m = Scripted("fake:model", model_table())
    s1 = runner.run(MINI, None, adapter=m, out_root=out, log=None)
    runner.run(MINI, "oracle", out_root=out, log=None)
    runner.run(MINI, "random", out_root=out, log=None)
    blind_tab = {"FC-000003": "yes", "FC-000003-T": "yes"}
    runner.run(MINI, None, adapter=Scripted("blind:fake:model", blind_tab, blind=True), out_root=out, log=None)
    return out, m, s1


def test_runner_writes_contract_records(tmp_path):
    out, m, s1 = run_all(tmp_path)
    rows = list(read_jsonl(out / "miniset" / "fake_model" / "responses.jsonl"))
    assert len(rows) == len(TASKS) == s1["n"] == m.calls
    for r in rows:
        assert set(r) >= {"id", "model", "reply", "parsed", "correct", "latency_s", "cached"}
    assert all(img and Path(img).exists() for img in m.images)


def test_rerun_is_free(tmp_path):
    out, m, _ = run_all(tmp_path)
    m2 = Scripted("fake:model", {})
    s = runner.run(MINI, None, adapter=m2, out_root=out, log=None)
    assert m2.calls == 0 and s["cached"] == len(TASKS) and s["calls"] == 0
    rows = list(read_jsonl(out / "miniset" / "fake_model" / "responses.jsonl"))
    assert all(r["cached"] for r in rows)
    assert sum(r["correct"] for r in rows) == s["correct"]


def test_prompt_change_busts_cache(tmp_path, monkeypatch):
    out, _, _ = run_all(tmp_path)
    from blindspot.eval import prompt
    monkeypatch.setattr(runner, "build_prompt", lambda t: prompt.build_prompt(t) + " (v2)")
    m2 = Scripted("fake:model", {})
    runner.run(MINI, None, adapter=m2, out_root=out, log=None, limit=3)
    assert m2.calls == 3


def test_budget_stops_cleanly(tmp_path):
    m = Scripted("fake:model", model_table())
    s = runner.run(MINI, None, adapter=m, out_root=tmp_path, max_calls=4, log=None)
    assert s["stopped_by_budget"] and s["calls"] == 4 and m.calls == 4 and s["n"] == 4
    # resume: cached 4 free, 3 more allowed
    m2 = Scripted("fake:model", model_table())
    s2 = runner.run(MINI, None, adapter=m2, out_root=tmp_path, max_calls=3, log=None)
    assert s2["cached"] == 4 and s2["calls"] == 3 and s2["n"] == 7


def test_limit_keeps_pairs_together(tmp_path):
    tasks = runner.order_by_pair(runner.load_tasks(MINI))
    pos = {t["id"]: i for i, t in enumerate(tasks)}
    assert pos["FC-000001-T"] == pos["FC-000001"] + 1
    s = runner.run(MINI, "oracle", out_root=tmp_path, limit=2, log=None)
    assert s["n"] == 2 and s["correct"] == 2


def test_errors_recorded_not_cached(tmp_path):
    m = Scripted("fake:model", model_table(), fail={"FC-000002"})
    s = runner.run(MINI, None, adapter=m, out_root=tmp_path, log=None)
    assert s["errors"] == 1
    rows = {r["id"]: r for r in read_jsonl(tmp_path / "miniset" / "fake_model" / "responses.jsonl")}
    assert rows["FC-000002"]["error"] and rows["FC-000002"]["parsed"] is None
    m2 = Scripted("fake:model", model_table())
    runner.run(MINI, None, adapter=m2, out_root=tmp_path, log=None)
    assert m2.calls == 1  # only the failed task is retried


def test_abort_after_consecutive_errors(tmp_path):
    m = Scripted("fake:model", {}, fail=set(TASKS))
    s = runner.run(MINI, None, adapter=m, out_root=tmp_path, log=None, max_consecutive_errors=3)
    assert s["aborted"] and s["n"] == 3


def test_blind_adapter_gets_no_image(tmp_path):
    b = Scripted("blind:fake:model", {}, blind=True)
    runner.run(MINI, None, adapter=b, out_root=tmp_path, log=None, limit=3)
    assert b.images == [None, None, None]


# --- metrics ---------------------------------------------------------------------
@pytest.fixture()
def summary(tmp_path):
    out, _, _ = run_all(tmp_path)
    return metrics.summarise(MINI, out / "miniset", n_boot=200), out


def test_summary_written(summary):
    s, out = summary
    on_disk = json.loads((out / "miniset" / "summary.json").read_text())
    assert on_disk["n_tasks"] == len(TASKS)
    assert set(on_disk["adapters"]) == {"fake:model", "oracle", "random", "blind:fake:model"}


def test_g9_harness_sanity(summary):
    s, _ = summary
    assert s["adapters"]["oracle"]["accuracy"] == 1.0
    assert s["g9"]["oracle"]["pass"] and s["g9"]["random"]["pass"] and s["g9"]["pass"]


def test_twin_and_flip_blind(summary):
    s, _ = summary
    tw = s["adapters"]["fake:model"]["twin"]
    assert tw["pairs"] == 3
    # FC-000001 pair: one right, same answer twice (flip-blind); FC-000003: both right;
    # RM-000001: first right, twin same set answer (flip-blind)
    assert tw["both_correct"] == 1 and tw["twin_accuracy"] == pytest.approx(1 / 3, abs=1e-3)
    assert tw["flip_blind"] == 2 and tw["pairs_with_different_truth"] == 3
    assert s["adapters"]["oracle"]["twin"]["twin_accuracy"] == 1.0
    assert s["leaderboard"][0]["adapter"] == "oracle"


def test_prior_capture(summary):
    s, _ = summary
    pc = s["adapters"]["fake:model"]["prior_capture"]
    assert pc == pc | {"n": 1, "captured": 1, "rate": 1.0, "correct": 0}
    assert s["adapters"]["oracle"]["prior_capture"]["captured"] == 0


def test_blind_gap_and_leaky_bucket(summary):
    s, _ = summary
    g = s["g7"]["fake:model"]
    assert g["leaky_ids"] == ["FC-000003"] and g["leaky"] == 1 and g["tries"] == 1
    acc_m = s["adapters"]["fake:model"]["accuracy"]
    acc_b = s["adapters"]["blind:fake:model"]["accuracy"]
    assert s["adapters"]["fake:model"]["blind_gap"] == pytest.approx(acc_m - acc_b, abs=1e-3)


def test_breakdowns(summary):
    s, _ = summary
    a = s["adapters"]["fake:model"]
    assert sum(v["n"] for v in a["by_family"].values()) == len(TASKS)
    assert "flowchart/next_step" in a["by_qtype"]
    assert set(a["by_style"]) == {"clean", "dark"}
    assert set(a["by_difficulty"]) <= {"easy", "medium", "hard", "n/a"}


def test_breaking_point_in_summary(summary):
    s, _ = summary
    bp = s["adapters"]["fake:model"]["breaking_points"]["nodes"]
    assert bp["status"] == "crosses" and 6 <= bp["x50"] <= 8
    assert [lv["accuracy"] for lv in bp["levels"]] == [1.0, 1.0, 0.0, 0.0]
    assert s["adapters"]["oracle"]["breaking_points"]["nodes"]["status"] == "not_fitted"


def test_breaking_point_synthetic_crossing_and_ci():
    rng = np.random.default_rng(0)
    xs = np.repeat([5, 10, 15, 20, 25, 30], 40)
    p = 1 / (1 + np.exp(0.3 * (xs - 17)))
    ys = (rng.random(len(xs)) < p).astype(float)
    bp = metrics.breaking_point(xs, ys, n_boot=300, seed=1)
    assert bp["status"] == "crosses" and abs(bp["x50"] - 17) < 3
    lo, hi = bp["ci95"]
    assert lo < bp["x50"] < hi and hi - lo < 8
    assert bp == metrics.breaking_point(xs, ys, n_boot=300, seed=1)  # seeded => reproducible


def test_breaking_point_never_crosses():
    xs = np.repeat([5, 10, 15], 20)
    ys = np.ones(len(xs))
    ys[::10] = 0  # 90% everywhere
    bp = metrics.breaking_point(xs, ys, n_boot=100)
    assert bp["status"] == "above_50_throughout" and bp["x50"] is None
    bp2 = metrics.breaking_point(xs, 1 - ys, n_boot=100)
    assert bp2["status"] == "below_50_throughout" and bp2["x50"] is None


def test_breaking_point_single_level():
    bp = metrics.breaking_point([5, 5, 5], [1, 0, 1])
    assert bp["status"] == "insufficient_levels"


def test_poisson_binomial_interval():
    lo, hi = metrics.poisson_binomial_interval([0.5] * 100)
    assert 38 <= lo <= 41 and 59 <= hi <= 62
    assert metrics.poisson_binomial_interval([1.0] * 5) == (5, 5)
    assert metrics.poisson_binomial_interval([0.0] * 5) == (0, 0)


def test_random_fails_g9_when_it_is_too_good(tmp_path):
    out, _, _ = run_all(tmp_path)
    # overwrite random with oracle answers: way above chance -> G9 must fail
    src = out / "miniset" / "oracle" / "responses.jsonl"
    dst = out / "miniset" / "random" / "responses.jsonl"
    rows = [dict(r, model="random") for r in read_jsonl(src)]
    dst.write_text("".join(json.dumps(r) + "\n" for r in rows))
    s = metrics.summarise(MINI, out / "miniset", n_boot=50)
    assert not s["g9"]["random"]["pass"] and not s["g9"]["pass"]


def test_sample_ids_keeps_pairs_and_strata():
    tasks = runner.load_tasks(MINI)
    ids = runner.sample_ids(tasks, 10, seed=3)
    assert len(ids) <= 10 and len(set(ids)) == len(ids)
    for a, b in (("FC-000001", "FC-000001-T"), ("FC-000003", "FC-000003-T"), ("RM-000001", "RM-000001-T")):
        assert (a in ids) == (b in ids)
    levels = {TASKS[i]["sweep"]["value"] for i in ids if TASKS[i].get("sweep")}
    assert levels == {4, 6, 8, 10}
    assert ids == runner.sample_ids(tasks, 10, seed=3)
    assert sorted(runner.sample_ids(tasks, 100)) == sorted(TASKS)


def test_prior_capture_ignores_tasks_where_prior_is_the_truth():
    t = {"x": dict(TASKS["FC-000002"], id="x", answer="Cancel order"),
         "y": dict(TASKS["FC-000002"], id="y")}
    resp = {"x": {"id": "x", "parsed": "Cancel order", "correct": True},
            "y": {"id": "y", "parsed": "Cancel order", "correct": False}}
    pc = metrics.adapter_metrics(t, resp, fit_sweeps=False)["prior_capture"]
    assert pc["n"] == 1 and pc["captured"] == 1 and pc["excluded_prior_equals_truth"] == 1


def test_breaking_point_halving_when_never_crossing_50():
    rng = np.random.default_rng(1)
    xs = np.repeat([6, 10, 14, 18, 22, 26, 30], 60)
    p = 0.45 / (1 + np.exp(0.25 * (xs - 18)))  # 0.43 -> 0.02, always below 50%
    ys = (rng.random(len(xs)) < p).astype(float)
    bp = metrics.breaking_point(xs, ys, n_boot=200, seed=2)
    assert bp["status"] == "below_50_throughout" and bp["x50"] is None and bp["ci95"] is None
    assert bp["x_half"] is not None and 12 < bp["x_half"] < 24
    lo, hi = bp["x_half_ci95"]
    assert lo <= bp["x_half"] <= hi


def test_breaking_point_no_halving_when_flat():
    xs = np.repeat([1, 2, 3], 30)
    ys = np.tile([1, 0, 1], 30).astype(float)
    bp = metrics.breaking_point(xs, ys, n_boot=50)
    assert bp["x_half"] is None and bp["x_half_ci95"] is None

def test_flip_blind_counts_only_identical_answers():
    tasks = {"A": {"id": "A", "answer": "1", "answer_type": "int", "pair_id": "P"},
             "B": {"id": "B", "answer": "2", "answer_type": "int", "pair_id": "P"},
             "C": {"id": "C", "answer": "3", "answer_type": "int", "pair_id": "Q"},
             "D": {"id": "D", "answer": "4", "answer_type": "int", "pair_id": "Q"}}
    resp = {"A": {"id": "A", "model": "m", "parsed": "1", "correct": True},
            "B": {"id": "B", "model": "m", "parsed": "1", "correct": False},   # same answer, truth differs
            "C": {"id": "C", "model": "m", "parsed": "3", "correct": True},
            "D": {"id": "D", "model": "m", "parsed": "4", "correct": True}}    # answered the flip
    m = metrics.adapter_metrics(tasks, resp, n_boot=10, fit_sweeps=False)
    assert m["twin"]["pairs"] == 2 and m["twin"]["both_correct"] == 1
    assert m["twin"]["pairs_with_different_truth"] == 2 and m["twin"]["flip_blind"] == 1


def test_g7_above_chance_is_false_when_the_blind_model_scores_nothing(tmp_path):
    out = tmp_path / "results"
    blind = Scripted("blind:fake:model", {}, blind=True)   # "no idea" on every task
    runner.run(MINI, None, adapter=blind, out_root=out, log=None)
    s = metrics.summarise(MINI, out / "miniset", n_boot=10)
    entry = s["g7"]["fake:model"]
    assert entry["leaky"] == 0 and entry["above_chance"] is False
