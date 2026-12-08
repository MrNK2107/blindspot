import json
from pathlib import Path

import pytest
import requests

from blindspot.eval.adapters import BlindAdapter, make_adapter, slug
from blindspot.eval.adapters.base import AdapterError
from blindspot.eval.adapters.gemini import GeminiAdapter, load_key
from blindspot.eval.adapters.ollama import OllamaAdapter
from blindspot.eval.adapters.openai_compat import OpenAICompatAdapter
from blindspot.eval.parser import is_correct, parse
from blindspot.eval.prompt import TEMPLATE_SHA, build_prompt, prompt_sha
from blindspot.schema import read_jsonl

MINI = Path(__file__).parent / "fixtures" / "miniset"
TASKS = list(read_jsonl(MINI / "tasks.jsonl"))
IMG = str(MINI / TASKS[0]["image"])


def test_make_adapter_specs():
    assert make_adapter("oracle").name == "oracle"
    assert make_adapter("random").name == "random"
    assert make_adapter("ollama:gemma3:4b").name == "ollama:gemma3:4b"
    assert make_adapter("gemini:gemini-2.5-flash-lite").name == "gemini:gemini-2.5-flash-lite"
    assert make_adapter("openai_compat:gpt-4o-mini").name == "openai_compat:gpt-4o-mini"
    b = make_adapter("blind:gemma3:4b")
    assert isinstance(b, BlindAdapter) and b.name == "blind:ollama:gemma3:4b" and b.blind
    assert make_adapter("blind:gemini:x").name == "blind:gemini:x"
    with pytest.raises(ValueError):
        make_adapter("nope:x")
    with pytest.raises(ValueError):
        make_adapter("ollama")
    assert slug("blind:ollama:gemma3:4b") == "blind_ollama_gemma3_4b"


def test_oracle_scores_100_on_fixture():
    o = make_adapter("oracle")
    for t in TASKS:
        reply = o.answer(t, None, build_prompt(t))
        assert "ANSWER:" in reply and len(reply.splitlines()) > 1
        assert is_correct(parse(reply, t), t), (t["id"], reply)


def test_oracle_on_synthetic_types():
    o = make_adapter("oracle")
    cases = [
        {"id": "a", "answer_type": "set", "answer": "Blue|Green|Red", "choices": ["Red", "Green", "Blue"]},
        {"id": "b", "answer_type": "yesno", "answer": "no"},
        {"id": "c", "answer_type": "int", "answer": "0"},
        {"id": "d", "answer_type": "label", "answer": "Approve loan", "choices": ["Approve loan", "X"]},
    ]
    for i in range(30):
        for c in cases:
            c = dict(c, id=f"{c['id']}{i}")
            assert is_correct(parse(o.answer(c, None, ""), c), c)


def test_random_is_deterministic_and_valid():
    r = make_adapter("random")
    for t in TASKS:
        pub = {k: v for k, v in t.items() if k != "answer"}
        a1, a2 = r.answer(pub, None, ""), r.answer(pub, None, "")
        assert a1 == a2
        assert parse(a1, t) is not None


def test_random_near_chance_on_yesno():
    r = make_adapter("random")
    tasks = [{"id": f"t{i}", "answer_type": "yesno", "answer": "yes"} for i in range(2000)]
    acc = sum(is_correct(parse(r.answer(t, None, ""), t), t) for t in tasks) / len(tasks)
    assert 0.45 < acc < 0.55


def test_prompt_is_fixed_and_hashed():
    t = TASKS[0]
    p = build_prompt(t)
    assert t["question"].strip() in p and "ANSWER: <answer>" in p
    assert prompt_sha(p) == prompt_sha(build_prompt(t))
    assert prompt_sha(p) != prompt_sha(build_prompt(TASKS[1] | {"question": "other"}))
    assert len(TEMPLATE_SHA) == 64


# --- ollama (HTTP mocked) -----------------------------------------------------
class FakeResp:
    def __init__(self, code, data=None, text=""):
        self.status_code, self._data, self.text = code, data, text

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append({"url": url, "json": json, "timeout": timeout, "headers": headers})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_ollama_payload_and_answer():
    s = FakeSession([FakeResp(200, {"message": {"content": "hm\nANSWER: 3"}})])
    a = OllamaAdapter("gemma3:4b", session=s, host="http://h:1")
    out = a.answer({}, IMG, "Q?")
    assert out.endswith("ANSWER: 3")
    c = s.calls[0]
    assert c["url"] == "http://h:1/api/chat"
    body = c["json"]
    assert body["model"] == "gemma3:4b" and body["stream"] is False and body["keep_alive"] == "5m"
    assert body["options"]["temperature"] == 0 and body["options"]["num_ctx"] == 4096
    assert len(body["messages"][0]["images"]) == 1 and body["messages"][0]["content"] == "Q?"
    assert c["timeout"] > 0


def test_ollama_blind_sends_no_image():
    s = FakeSession([FakeResp(200, {"message": {"content": "ANSWER: yes"}})])
    b = BlindAdapter(OllamaAdapter("gemma3:4b", session=s))
    b.answer({}, IMG, "Q?")
    assert "images" not in s.calls[0]["json"]["messages"][0]


def test_ollama_retries_then_succeeds():
    s = FakeSession([requests.ConnectionError("down"), FakeResp(500, text="oops"),
                     FakeResp(200, {"message": {"content": "ANSWER: 1"}})])
    a = OllamaAdapter("m", session=s, retries=2, sleep=lambda _s: None)
    assert a.answer({}, None, "q") == "ANSWER: 1"
    assert len(s.calls) == 3


def test_ollama_gives_up():
    s = FakeSession([requests.Timeout("t")] * 3)
    a = OllamaAdapter("m", session=s, retries=2, sleep=lambda _s: None)
    with pytest.raises(AdapterError):
        a.answer({}, None, "q")


def test_ollama_4xx_not_retried():
    s = FakeSession([FakeResp(404, text="model not found")])
    a = OllamaAdapter("m", session=s, retries=2, sleep=lambda _s: None)
    with pytest.raises(AdapterError):
        a.answer({}, None, "q")
    assert len(s.calls) == 1


# --- gemini (SDK mocked; never calls the real API) ----------------------------
class FakeAPIError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class FakeModels:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        r = self.script.pop(0)
        if isinstance(r, Exception):
            raise r
        return type("R", (), {"text": r})()


class FakeClient:
    def __init__(self, script):
        self.models = FakeModels(script)


def test_gemini_answer_with_image_and_temperature_zero():
    c = FakeClient(["ok\nANSWER: no"])
    a = GeminiAdapter("gemini-2.5-flash-lite", client=c, rpm=0)
    assert a.answer({}, IMG, "Q?") == "ok\nANSWER: no"
    call = c.models.calls[0]
    assert call["model"] == "gemini-2.5-flash-lite"
    assert len(call["contents"]) == 2 and call["contents"][-1] == "Q?"
    assert call["config"].temperature == 0


def test_gemini_backoff_on_429_uses_retry_delay():
    sleeps = []
    c = FakeClient([FakeAPIError(429, "RESOURCE_EXHAUSTED ... 'retryDelay': '7s'"),
                    FakeAPIError(503, "UNAVAILABLE"), "ANSWER: 4"])
    a = GeminiAdapter("m", client=c, rpm=0, sleep=sleeps.append)
    assert a.answer({}, None, "q") == "ANSWER: 4"
    assert sleeps == [7.0, 10.0]


def test_gemini_400_not_retried():
    c = FakeClient([FakeAPIError(400, "INVALID_ARGUMENT")])
    a = GeminiAdapter("m", client=c, rpm=0, sleep=lambda s: None)
    with pytest.raises(AdapterError):
        a.answer({}, None, "q")
    assert len(c.models.calls) == 1


def test_gemini_throttle():
    t = [0.0]
    sleeps = []

    def sleep(s):
        sleeps.append(s)
        t[0] += s

    c = FakeClient(["ANSWER: 1", "ANSWER: 2"])
    a = GeminiAdapter("m", client=c, rpm=30, sleep=sleep, clock=lambda: t[0])
    a.answer({}, None, "q")
    a.answer({}, None, "q")
    assert sleeps == [pytest.approx(2.0)]


def test_gemini_key_from_env_or_file(tmp_path, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("BLINDSPOT_GEMINI_KEY_FILE", raising=False)
    with pytest.raises(AdapterError):
        load_key()
    f = tmp_path / "k.txt"
    f.write_text("\n\n  fake-key-123 \nsecond\n")
    monkeypatch.setenv("BLINDSPOT_GEMINI_KEY_FILE", str(f))
    assert load_key() == "fake-key-123"
    monkeypatch.setenv("GEMINI_API_KEY", "env-key")
    assert load_key() == "env-key"


# --- openai-compatible (HTTP mocked) -----------------------------------------
def test_openai_compat(monkeypatch):
    monkeypatch.setenv("BLINDSPOT_OPENAI_BASE_URL", "http://x/v1/")
    monkeypatch.setenv("BLINDSPOT_OPENAI_API_KEY", "sk-test")
    s = FakeSession([FakeResp(429), FakeResp(200, {"choices": [{"message": {"content": "ANSWER: 2"}}]})])
    a = OpenAICompatAdapter("m", session=s, sleep=lambda _s: None)
    assert a.answer({}, IMG, "Q?") == "ANSWER: 2"
    c = s.calls[-1]
    assert c["url"] == "http://x/v1/chat/completions"
    assert c["headers"]["Authorization"] == "Bearer sk-test"
    parts = c["json"]["messages"][0]["content"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert c["json"]["temperature"] == 0


def test_openai_compat_requires_key(monkeypatch):
    monkeypatch.delenv("BLINDSPOT_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(AdapterError):
        OpenAICompatAdapter("m", session=FakeSession([])).answer({}, None, "q")


def test_replay_adapter_serves_stored_replies_and_errors_on_missing(tmp_path):
    import json

    import pytest

    from blindspot.eval.adapters import AdapterError, make_adapter

    f = tmp_path / "r.jsonl"
    f.write_text(json.dumps({"id": "A", "reply": "ANSWER: yes", "model": "chat-model"}) + "\n", encoding="utf-8")
    ad = make_adapter(f"replay:{f}")
    assert ad.name == "chat-model" and ad.cacheable is False
    assert ad.answer({"id": "A"}, None, "p") == "ANSWER: yes"
    with pytest.raises(AdapterError):
        ad.answer({"id": "B"}, None, "p")
    with pytest.raises(ValueError):
        make_adapter(f"replay:{tmp_path / 'nope.jsonl'}")
