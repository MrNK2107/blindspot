"""End-to-end browser tests of the Playground against a mock provider (no real API key, no network)."""
import base64
import hashlib
import http.server
import json
import re
import socketserver
import subprocess
import sys
import threading
from functools import partial
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")

ROOT = Path(__file__).resolve().parent.parent
PLAY = ROOT / "web" / "play"
OPENAI = "https://api.openai.com/v1/chat/completions"


@pytest.fixture(scope="session")
def site():
    if not (PLAY / "pairs.json").exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build_play.py")], check=True)

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    httpd = socketserver.TCPServer(("127.0.0.1", 0), partial(Quiet, directory=str(PLAY)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}/"
    httpd.shutdown()


@pytest.fixture(scope="session")
def truth():
    """sha256 of image bytes -> task record (the mock provider 'sees' the diagram through its hash)."""
    out = {}
    for line in open(ROOT / "data" / "release" / "tasks.jsonl", encoding="utf-8"):
        t = json.loads(line)
        out[hashlib.sha256((ROOT / "data" / "release" / t["image"]).read_bytes()).hexdigest()] = t
    return out


@pytest.fixture(scope="session")
def browser():
    with pw.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


class Mock:
    """Routes provider calls. mode: oracle | const | 401 | fail_after:<k> (400 from call k on) | slow"""

    def __init__(self, truth, mode="oracle"):
        self.truth, self.mode, self.calls, self.hosts = truth, mode, 0, set()

    def __call__(self, route):
        self.calls += 1
        n = self.calls
        body = route.request.post_data_json
        if self.mode == "401":
            return route.fulfill(status=401, content_type="application/json", body=json.dumps({"error": {"message": "bad key"}}))
        m = re.fullmatch(r"fail_range:(\d+)-(\d+)", self.mode)
        if m and int(m.group(1)) <= n <= int(m.group(2)):
            return route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": {"message": "boom"}}))
        url = body["messages"][0]["content"][1]["image_url"]["url"]
        h = hashlib.sha256(base64.b64decode(url.split(",", 1)[1])).hexdigest()
        t = self.truth[h]
        ans = "yes" if self.mode == "const" else t["answer"]
        text = f"Looking at the diagram.\nANSWER: {ans}"
        payload = json.dumps({"choices": [{"message": {"content": text}}]})
        if self.mode == "slow":
            import time
            time.sleep(0.4)
        route.fulfill(status=200, content_type="application/json", body=payload)


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1100, "height": 900}, accept_downloads=True)
    pg = ctx.new_page()
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    yield pg
    ctx.close()


def connect(pg, site, mock, key="sk-test-123", provider="openai"):
    pg.route(OPENAI, mock)
    pg.goto(site)
    pg.wait_for_selector("#provs .prov")
    pg.click(f'.prov[data-p="{provider}"]')
    if provider != "ollama":
        pg.fill("#key", key)
    pg.click("#test")


def test_landing_explains_twins_and_s2_locked(page, site):
    page.goto(site)
    page.wait_for_selector("#demo figure")
    assert page.locator("#demo figure").count() == 2
    assert "locked" in page.get_attribute("#s2", "class")
    assert page.is_disabled("#run")
    assert page.input_value("#key") == "" and page.get_attribute("#key", "type") == "password"


def test_full_flow_oracle_scores_100(page, site, truth):
    mock = Mock(truth, "oracle")
    connect(page, site, mock)
    page.wait_for_selector("#testMsg.ok")
    assert "Connected" in page.inner_text("#testMsg")
    assert "locked" not in page.get_attribute("#s2", "class")
    page.click('.size[data-s="quick"]')
    assert "10 pairs" in page.inner_text("#estimate") and "20 calls" in page.inner_text("#estimate")
    page.click("#run")
    page.wait_for_selector("#s4:not([hidden])", timeout=60000)
    assert page.inner_text("#verdict .big").startswith("100%")
    assert page.locator("#pairs details.pr").count() == 10
    assert page.locator("#chart .cr.you").count() == 1
    assert "gpt-4o-mini" in page.inner_text("#chart .cr.you")
    assert page.locator("#breakdown table").count() == 2
    assert mock.calls == 21   # 1 connection test + 20 task calls
    assert page.errors == []
    with page.expect_download() as d:
        page.click("#dlJson")
    data = json.load(open(d.value.path(), encoding="utf-8"))
    assert data["metrics"]["twinAccuracy"] == 1 and len(data["tasks"]) == 20
    assert "sk-test-123" not in json.dumps(data)
    with page.expect_download() as d:
        page.click("#dlCsv")
    assert open(d.value.path(), encoding="utf-8").read().count("\n") == 20


def test_quick_run_covers_every_question_type_family_filter_works(page, site, truth):
    connect(page, site, Mock(truth))
    page.wait_for_selector("#testMsg.ok")
    page.click('.size[data-s="quick"]')
    page.click('.chip[data-f="flowchart"]')           # off
    page.click('.chip[data-f="routemap"]')            # off -> only floorplan left
    page.click('.chip[data-f="floorplan"]')           # must stay on (at least one family)
    assert page.get_attribute('.chip[data-f="floorplan"]', "aria-pressed") == "true"
    assert "from 60 available" in page.inner_text("#estimate")
    page.click("#run")
    page.wait_for_selector("#s4:not([hidden])", timeout=60000)
    rows = page.locator("#breakdown table").first.inner_text()
    assert "floorplan" in rows and "flowchart" not in rows and "routemap" not in rows


def test_constant_answer_scores_low_and_flags_flip_blindness(page, site, truth):
    connect(page, site, Mock(truth, "const"))
    page.wait_for_selector("#testMsg.ok")
    page.click('.size[data-s="standard"]')
    page.click("#run")
    page.wait_for_selector("#s4:not([hidden])", timeout=120000)
    twin = float(page.inner_text("#verdict .big").split("%")[0])
    assert twin < 25
    assert page.locator('#filter button:has-text("Missed")').count() == 1


def test_bad_key_is_explained_and_blocks_run(page, site, truth):
    connect(page, site, Mock(truth, "401"))
    page.wait_for_selector("#testMsg.bad")
    assert "rejected the key" in page.inner_text("#testMsg")
    assert "locked" in page.get_attribute("#s2", "class") and page.is_disabled("#run")


def test_missing_key_asks_for_it_without_calling(page, site, truth):
    mock = Mock(truth)
    page.route(OPENAI, mock)
    page.goto(site)
    page.wait_for_selector("#provs .prov")
    page.click('.prov[data-p="openai"]')
    page.click("#test")
    assert "Paste your API key" in page.inner_text("#testMsg") and mock.calls == 0


def test_ollama_unreachable_gives_actionable_hint(page, site):
    page.route("http://localhost:11434/**", lambda r: r.abort())
    page.goto(site)
    page.wait_for_selector("#provs .prov")
    page.click('.prov[data-p="ollama"]')
    assert page.is_hidden("#keyWrap")
    page.click("#test")
    page.wait_for_selector("#testMsg.bad")
    assert "OLLAMA_ORIGINS" in page.inner_text("#testMsg")


def test_editing_credentials_after_connect_relocks_run(page, site, truth):
    connect(page, site, Mock(truth))
    page.wait_for_selector("#testMsg.ok")
    page.fill("#model", "other-model")
    assert "locked" in page.get_attribute("#s2", "class") and page.is_disabled("#run")


def test_stop_midrun_keeps_partial_results(page, site, truth):
    connect(page, site, Mock(truth, "slow"))
    page.wait_for_selector("#testMsg.ok")
    page.select_option("#par", "1")
    page.click('.size[data-s="quick"]')
    page.click("#run")
    page.wait_for_selector("#live .lv:nth-child(5)", timeout=30000)
    page.click("#stop")
    page.wait_for_selector("#s4:not([hidden])", timeout=30000)
    n = page.locator("#pairs details.pr").count()
    assert 1 <= n < 10


def test_failed_calls_can_be_retried(page, site, truth):
    mock = Mock(truth, "fail_range:6-7")   # call 1 is the connection test; two task calls fail
    connect(page, site, mock)
    page.wait_for_selector("#testMsg.ok")
    page.select_option("#par", "1")
    page.click('.size[data-s="quick"]')
    page.click("#run")
    page.wait_for_selector("#s4:not([hidden])", timeout=60000)
    assert page.is_visible("#retry") and "2 failed calls" in page.inner_text("#retry")
    mock.mode = "oracle"
    page.click("#retry")
    page.wait_for_selector("#retry", state="hidden", timeout=60000)
    assert page.locator("#pairs details.pr").count() == 10
    assert page.inner_text("#verdict .big").startswith("100%")


def test_all_calls_failing_stops_early_with_reason(page, site, truth):
    mock = Mock(truth, "fail_range:2-999")
    connect(page, site, mock)
    page.wait_for_selector("#testMsg.ok")
    page.click('.size[data-s="deep"]')
    page.click("#run")
    page.wait_for_selector("#back", timeout=60000)
    assert "Stopped" in page.inner_text("#runStatus") and mock.calls < 30   # did not burn 240 calls


def test_key_never_stored_and_only_provider_host_contacted(page, site, truth):
    hosts = set()
    page.on("request", lambda r: hosts.add(re.match(r"https?://([^/]+)", r.url).group(1)))
    connect(page, site, Mock(truth), key="sk-SECRET-VALUE")
    page.wait_for_selector("#testMsg.ok")
    page.click('.size[data-s="quick"]')
    page.click("#run")
    page.wait_for_selector("#s4:not([hidden])", timeout=60000)
    assert hosts <= {site.split("//")[1].rstrip("/"), "api.openai.com"}, hosts
    for store in ("localStorage", "sessionStorage"):
        assert "sk-SECRET-VALUE" not in page.evaluate(f"JSON.stringify(Object.assign({{}}, {store}))")
    assert "sk-SECRET-VALUE" not in page.evaluate("document.cookie")


def test_settings_remembered_but_not_key(page, site, truth):
    connect(page, site, Mock(truth), key="k1")
    page.wait_for_selector("#testMsg.ok")
    page.click('.size[data-s="deep"]')
    page.reload()
    page.wait_for_selector("#provs .prov")
    assert page.get_attribute('.prov[data-p="openai"]', "aria-checked") == "true"
    assert page.get_attribute('.size[data-s="deep"]', "aria-checked") == "true"
    assert page.input_value("#key") == ""


def test_mobile_layout_has_no_horizontal_scroll(browser, site, truth):
    ctx = browser.new_context(viewport={"width": 390, "height": 800})
    pg = ctx.new_page()
    connect(pg, site, Mock(truth))
    pg.wait_for_selector("#testMsg.ok")
    pg.click('.size[data-s="quick"]')
    pg.click("#run")
    pg.wait_for_selector("#s4:not([hidden])", timeout=60000)
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
    ctx.close()
