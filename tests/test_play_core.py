"""Playground logic: JS unit tests + parity of the JS parser with the real Python parser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from blindspot.eval import parser as pyparser

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node not installed")


def test_js_unit_tests():
    r = subprocess.run([NODE, "--test", str(ROOT / "tests" / "play" / "core.test.js")], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-1500:]


def _variants(task):
    ans = str(task["answer"]).replace("|", " | ")
    other = "Nowhere" if task["answer_type"] != "int" else "99"
    return [f"ANSWER: {ans}", f"**ANSWER:** {ans}", f"Let me think.\nThe answer: {ans}.", f"answer : `{ans}`",
            f"ANSWER: {ans.upper()}", f"ANSWER: {other}", "I cannot tell.", "ANSWER:", "ANSWER: 3 and 4", "ANSWER: seven",
            "ANSWER: yes, definitely", "ANSWER: No.", "ANSWER: A | B", f"first ANSWER: {other}\nfinal ANSWER: {ans}",
            f"ANSWER: {ans} line", f"> Answer: {ans}"]


def test_js_parser_matches_python_on_release_corpus():
    tasks = [json.loads(l) for l in open(ROOT / "data" / "release" / "tasks.jsonl", encoding="utf-8")]
    cases = []
    for t in tasks:
        slim = {k: t.get(k) for k in ("answer_type", "choices", "answer", "answer_alts")}
        for reply in _variants(t):
            parsed = pyparser.parse(reply, slim)
            cases.append({"reply": reply, "task": slim, "parsed": parsed, "correct": pyparser.is_correct(parsed, slim)})
    assert len(cases) > 7000
    script = (
        "const BS=require(process.argv[1]);const cases=JSON.parse(require('fs').readFileSync(0,'utf8'));let bad=[];"
        "for(const c of cases){const p=BS.parseReply(c.reply,c.task);const ok=BS.isCorrect(p,c.task);"
        "if(p!==c.parsed||ok!==c.correct)bad.push({reply:c.reply,task:c.task,js:p,py:c.parsed,jsOk:ok,pyOk:c.correct});}"
        "console.log(JSON.stringify({n:cases.length,bad:bad.slice(0,5),nbad:bad.length}));"
    )
    r = subprocess.run([NODE, "-e", script, str(ROOT / "web" / "play" / "core.js")], input=json.dumps(cases),
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["nbad"] == 0, f"{out['nbad']}/{out['n']} mismatches, e.g. {out['bad']}"
