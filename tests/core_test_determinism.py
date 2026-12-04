"""G8: same seed + dials -> byte-identical PNGs, also across processes with different hash seeds."""
import json
import os
import subprocess
import sys

SCRIPT = r"""
import json
from blindspot.generate import plan, make_pair
out = []
for fam, seed, req, q, style, sw in plan("mix", 6, 11):
    r = make_pair(fam, seed, req, q, style, "X", sw)
    out.append([t["sha256"] for t in r.tasks] + [t["answer"] for t in r.tasks])
print(json.dumps(out))
"""


def _run(hashseed):
    env = dict(os.environ, PYTHONHASHSEED=str(hashseed))
    cwd = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    res = subprocess.run([sys.executable, "-W", "ignore", "-c", SCRIPT], env=env, cwd=cwd,
                         capture_output=True, text=True, check=True)
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_cross_process_determinism():
    a, b = _run(1), _run(12345)
    assert a == b
    assert sum(1 for x in a if x) >= 3  # most specs produce a pair


def test_build_set_records_g8_and_diversity(tmp_path):
    from blindspot.generate import build_set
    from blindspot.schema import read_jsonl
    f = build_set(tmp_path / "s", "routemap", 5, seed=4, log=lambda *a: None)
    tasks = list(read_jsonl(tmp_path / "s" / "tasks.jsonl"))
    assert f["g8_checked_pairs"] >= 1
    assert any(t["gates"]["G8"] is True for t in tasks)
    div = json.loads((tmp_path / "s" / "diversity.json").read_text())
    assert div["wl_unique_fraction"] == 1.0
    assert div["tasks"] == len(tasks)
