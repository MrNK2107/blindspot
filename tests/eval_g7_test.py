from blindspot.eval.adapters.ollama import OllamaAdapter
from blindspot.eval.g7 import _adapter_for_try, blind_control

from eval_runner_metrics_test import TASKS, Scripted


def test_blind_control_single_try(tmp_path):
    ad = Scripted("blind:fake", {"FC-000003": "yes", "FC-000002": "Cancel order"}, blind=True)
    tasks = [TASKS["FC-000003"], TASKS["FC-000002"]]
    out = blind_control(tasks, "blind:fake", adapters=[ad], cache_root=tmp_path)
    assert out["FC-000003"]["verdict"] == "leaky" and out["FC-000002"]["verdict"] == "clean"
    assert ad.images == [None, None]
    # cached: a second pass makes no calls
    ad2 = Scripted("blind:fake", {}, blind=True)
    out2 = blind_control(tasks, "blind:fake", adapters=[ad2], cache_root=tmp_path)
    assert ad2.calls == 0 and out2 == out


def test_blind_control_three_tries_two_of_three(tmp_path):
    t = [TASKS["FC-000003"]]
    a = [Scripted("blind:fake", {"FC-000003": v}, blind=True) for v in ("yes", "no", "yes")]
    out = blind_control(t, "blind:fake", tries=3, min_correct=2, adapters=a, cache_root=tmp_path)
    assert out["FC-000003"]["correct"] == 2 and out["FC-000003"]["verdict"] == "leaky"
    a = [Scripted("blind:fake2", {"FC-000003": v}, blind=True) for v in ("yes", "no", "no")]
    out = blind_control(t, "blind:fake2", tries=3, min_correct=2, adapters=a, cache_root=tmp_path)
    assert out["FC-000003"]["verdict"] == "clean"


def test_later_tries_sample():
    a0, a1 = _adapter_for_try("blind:ollama:gemma3:4b", 0), _adapter_for_try("blind:ollama:gemma3:4b", 1)
    assert isinstance(a1.inner, OllamaAdapter)
    assert a0.inner.temperature == 0 and a1.inner.temperature > 0 and a1.inner.seed == 1
