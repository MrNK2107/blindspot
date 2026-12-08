"""`blindspot check`: structural twin/leak checks, library-drift handling, and an end-to-end PASS."""
import json
from pathlib import Path

from blindspot import cli
from blindspot.check import FORBIDDEN_PUBLIC_KEYS, check_leakage, check_twins, print_check, run_check


def _t(pid, tid, ans, sha, fam="flowchart", q="next_step"):
    return {"pair_id": pid, "id": tid, "answer": ans, "sha256": sha, "family": fam, "qtype": q}


def test_twins_ok():
    r = check_twins([_t("a", "a", "X", "1"), _t("a", "a-T", "Y", "2")])
    assert r["pairs"] == 1 and r["problems"] == []


def test_twins_same_answer_and_same_image_flagged():
    r = check_twins([_t("a", "a", "X", "1"), _t("a", "a-T", "X", "1")])
    assert len(r["problems"]) == 2


def test_twins_wrong_size_and_mixed_qtype_flagged():
    assert check_twins([_t("a", "a", "X", "1")])["problems"]
    assert check_twins([_t("a", "a", "X", "1"), _t("a", "a-T", "Y", "2", q="other")])["problems"]


def test_leakage_detects_every_forbidden_key():
    for k in FORBIDDEN_PUBLIC_KEYS:
        assert check_leakage([{"id": "x", k: 1}])["forbidden_keys_found"] == [k]
    assert check_leakage([{"id": "x", "question": "q"}])["forbidden_keys_found"] == []


def test_env_drift_reports_only_mismatches(tmp_path, monkeypatch):
    from importlib import metadata

    lock = tmp_path / "lock.txt"
    lock.write_text("# c\nmatplotlib==0.0.1\nnumpy==" + metadata.version("numpy") + "\nnetworkx==9.9\n")
    out = cli.render_env_drift(lock)
    assert len(out) == 1 and out[0].startswith("matplotlib ") and "locked 0.0.1" in out[0]
    assert cli.render_env_drift(tmp_path / "missing.txt") == []


def test_check_passes_on_fresh_set_and_writes_report(tmp_path):
    from blindspot import generate as gen

    d = tmp_path / "set"
    gen.build_set(d, family="flowchart", n_pairs=3, seed=0, log=lambda *a, **k: None)
    res = run_check(d, out=tmp_path / "out", g8_fraction=0.5)
    names = [c["name"] for c in res["checks"]]
    assert names[:4] == ["integrity", "determinism", "twins", "leakage"] and res["ok"], res
    saved = json.loads((Path(tmp_path) / "out" / "check.json").read_text())
    assert saved["ok"] is True


def test_check_fails_when_an_answer_is_tampered(tmp_path):
    from blindspot import generate as gen

    d = tmp_path / "set"
    gen.build_set(d, family="flowchart", n_pairs=2, seed=0, log=lambda *a, **k: None)
    lines = (d / "tasks.jsonl").read_text(encoding="utf-8").splitlines()
    rec = json.loads(lines[0])
    rec["answer"] = "TAMPERED"
    lines[0] = json.dumps(rec)
    (d / "tasks.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    res = run_check(d, out=tmp_path / "out")
    assert not res["ok"]
    lines_out = []
    print_check(res, lines_out.append)
    assert lines_out[-1] == "RESULT: FAIL"


def test_cli_check_exit_codes(tmp_path):
    from blindspot import generate as gen

    d = tmp_path / "set"
    gen.build_set(d, family="flowchart", n_pairs=2, seed=0, log=lambda *a, **k: None)
    assert cli.main(["check", str(d), "--out", str(tmp_path / "o1")]) == 0
    assert cli.main(["check", str(tmp_path / "nope"), "--out", str(tmp_path / "o2")]) == 2
