"""End-to-end tests of the `blindspot` CLI (no API key, no Ollama)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from blindspot.cli import main
from blindspot.schema import read_jsonl


@pytest.fixture(scope="module")
def quick(tmp_path_factory):
    # in-process on purpose: a subprocess would double the peak memory of the test run
    out = tmp_path_factory.mktemp("quick")
    rc = main(["all", "--quick", "--out", str(out)])
    return out, rc


def test_all_quick_end_to_end(quick, capsys):
    out, rc = quick
    assert rc == 0
    assert (out / "report.html").exists()
    html = (out / "report.html").read_text(encoding="utf-8")
    assert "blindspot generate" in html  # the real "generate one now" snippet
    summ = json.loads((out / "results" / "quick" / "summary.json").read_text(encoding="utf-8"))
    assert summ["adapters"]["oracle"]["accuracy"] == 1.0
    assert summ["g9"]["pass"] is True
    run = json.loads((out / "run_summary.json").read_text(encoding="utf-8"))
    assert run["validate_ok"] and run["g9_pass"]
    funnel = json.loads((out / "data" / "quick" / "funnel.json").read_text(encoding="utf-8"))
    assert funnel["pairs_kept"] == 24
    assert {r["family"] for r in read_jsonl(out / "data" / "quick" / "tasks.jsonl")} == {
        "flowchart", "routemap", "floorplan"}
    assert list((out / "samples").glob("*.png"))


def test_validate_flags_tampered_image(quick, tmp_path):
    out, _ = quick
    d = tmp_path / "set"
    shutil.copytree(out / "data" / "quick", d)
    assert main(["validate", str(d)]) == 0
    t = next(read_jsonl(d / "tasks.jsonl"))
    (d / t["image"]).write_bytes((d / t["image"]).read_bytes() + b"x")
    assert main(["validate", str(d)]) == 1


def test_validate_accepts_same_pixels_from_another_png_encoder(quick, tmp_path):
    """G8 across OSes: a different PNG encoder gives different bytes but identical pixels."""
    import hashlib

    from PIL import Image

    from blindspot.schema import write_jsonl

    out, _ = quick
    d = tmp_path / "set"
    shutil.copytree(out / "data" / "quick", d)
    tasks = list(read_jsonl(d / "tasks.jsonl"))
    for t in tasks:  # re-encode every image at another compression level, keep the record honest
        p = d / t["image"]
        before = p.read_bytes()
        Image.open(p).save(p, format="PNG", compress_level=1)
        assert p.read_bytes() != before
        t["sha256"] = hashlib.sha256(p.read_bytes()).hexdigest()
    write_jsonl(d / "tasks.jsonl", tasks)
    assert main(["validate", str(d), "--g8-fraction", "1"]) == 0


def test_g7_wiring_marks_tasks_and_funnel(quick, tmp_path, monkeypatch):
    out, _ = quick
    d = tmp_path / "set"
    shutil.copytree(out / "data" / "quick", d)
    monkeypatch.setenv("BLINDSPOT_CACHE", str(tmp_path / "cache"))
    assert main(["validate", str(d), "--blind-model", "blind:random", "--g8-fraction", "0"]) == 0
    tasks = list(read_jsonl(d / "tasks.jsonl"))
    verdicts = [t["gates"]["G7"] for t in tasks]
    assert set(verdicts) <= {"clean", "leaky"} and len(verdicts) == len(tasks)
    funnel = json.loads((d / "funnel.json").read_text(encoding="utf-8"))
    assert funnel["leaky"] == verdicts.count("leaky")
    assert funnel["g7"]["checked"] == len(tasks)


def test_eval_ollama_unreachable_is_a_clear_error(quick, monkeypatch, capsys):
    out, _ = quick
    monkeypatch.setenv("OLLAMA_HOST", "http://127.0.0.1:9")
    rc = main(["eval", str(out / "data" / "quick"), "--model", "ollama:gemma3:4b",
               "--results", str(out / "r2")])
    assert rc == 2
    err = capsys.readouterr().err
    assert "Ollama is not reachable" in err and "oracle" in err


def test_bad_inputs(tmp_path, capsys):
    assert main(["validate", str(tmp_path / "nope")]) == 2
    assert main(["generate", "--family", "flowchart", "--sweep", "grid", "--out", str(tmp_path / "x")]) == 2
    assert main(["eval", str(tmp_path), "--model", "oracle"]) == 2
    assert main([]) == 0


def test_module_entry_point_help():
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    p = subprocess.run([sys.executable, "-m", "blindspot", "--help"], env=env, capture_output=True, text=True,
                       timeout=120)
    assert p.returncode == 0
    for cmd in ("generate", "validate", "eval", "report", "samples", "all"):
        assert cmd in p.stdout
