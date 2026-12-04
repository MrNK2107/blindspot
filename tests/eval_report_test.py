import json
import re

from blindspot.eval import metrics, runner
from blindspot.report.build import build

from eval_runner_metrics_test import MINI, Scripted, model_table  # noqa: E402  (tests dir is on sys.path)


def test_report_is_self_contained(tmp_path):
    out = tmp_path / "results"
    runner.run(MINI, None, adapter=Scripted("fake:model", model_table()), out_root=out, log=None)
    runner.run(MINI, "oracle", out_root=out, log=None)
    runner.run(MINI, "random", out_root=out, log=None)
    runner.run(MINI, None, adapter=Scripted("blind:fake:model", {"FC-000003": "yes"}, blind=True),
               out_root=out, log=None)
    metrics.summarise(MINI, out / "miniset", n_boot=50)
    page = build([MINI], out, tmp_path / "report.html").read_text(encoding="utf-8")
    for heading in ("Rejection funnel", "Leaderboard", "Harness checks", "Breaking points", "Prior capture",
                    "Twin gallery", "Bad-task replay", "Diversity", "Generate one now"):
        assert heading in page
    # no external resources (CDN, fonts, scripts)
    assert not re.search(r"""(src|href)=["']https?://""", page)
    assert "<script" not in page
    assert page.count("data:image/png;base64,") >= 3  # funnel, breaking points, prior capture
    assert page.count("data:image/jpeg;base64,") >= 6  # twin gallery (3 pairs) + rejects
    # numbers come from summary.json
    s = json.loads((out / "miniset" / "summary.json").read_text())
    tw = s["adapters"]["fake:model"]["twin"]["twin_accuracy"]
    assert f"{100 * tw:.1f}%" in page
    assert "G3" in page and "two nodes share the label" in page
    assert "PASS" in page


def test_report_computes_missing_summary(tmp_path):
    out = tmp_path / "results"
    runner.run(MINI, "oracle", out_root=out, log=None)
    p = build(MINI, out, tmp_path / "r.html")
    assert p.exists() and (out / "miniset" / "summary.json").exists()


def test_report_multiple_sets(tmp_path):
    import shutil
    a, b = tmp_path / "setA", tmp_path / "setB"
    shutil.copytree(MINI, a)
    shutil.copytree(MINI, b)
    out = tmp_path / "results"
    for d in (a, b):
        runner.run(d, None, adapter=Scripted("fake:model", model_table()), out_root=out, log=None)
        runner.run(d, "oracle", out_root=out, log=None)
        metrics.summarise(d, out / d.name, n_boot=30)
    page = build([a, b], out, tmp_path / "r.html").read_text(encoding="utf-8")
    assert "Set: setA" in page and "Set: setB" in page
    assert "44 tasks generated" in page  # funnel summed over both sets (22 + 22)
