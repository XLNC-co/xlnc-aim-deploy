"""Track D: the local demo UI (aim_harbor/ui). No Docker, no network beyond 127.0.0.1, no real key, $0.

Run: .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor/test_track_d_ui.py
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from aim.deploy.engine_loader import ENGINE_BLOB_SHA   # the release engine pin, read from its own loader
from aim_harbor import paths, summary
from aim_harbor.ui import backend as real_backend
from aim_harbor.ui import render, server

# Built at run time so no compiled or cached file ever holds the whole sentinel (tests use this sentinel).
SENTINEL = "sk-TEST-" + "SENTINEL-DO-NOT-USE-0000"
UI_DIR = Path(server.__file__).resolve().parent
LIVE_LOCAL = "http://127.0.0.1:9"  # nothing listens on port 9 here; any judge call fails fast, $0


# ------------------------------------------------------------------------------------------------ helpers
class Client:
    def __init__(self, app: server.App | None = None):
        self.srv = server.make_server(0, app)
        self.port = self.srv.server_address[1]
        self.t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.t.start()
        self.bodies: list[str] = []

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def req(self, method, path, body=None, headers=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        h = {"Content-Type": "application/json"} if (body is not None and raw is None) else {}
        h.update(headers or {})
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                code, hdrs, text = resp.status, dict(resp.headers), resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            code, hdrs, text = e.code, dict(e.headers), e.read().decode("utf-8")
        self.bodies.append(text + "\n" + json.dumps(hdrs))
        try:
            js = json.loads(text)
        except ValueError:
            js = None
        return code, hdrs, js, text

    def get(self, path):
        return self.req("GET", path)

    def post(self, path, body):
        return self.req("POST", path, body)

    def wait(self, job, timeout=90):
        end = time.time() + timeout
        while time.time() < end:
            code, _, js, _ = self.get(f"/api/jobs/{job}")
            assert code == 200
            if js["status"] == "done":
                return js
            time.sleep(0.2)
        raise AssertionError("job did not finish")


@pytest.fixture
def client():
    c = Client()
    yield c
    c.close()


def summary_with_error():
    return {
        "schema": render.SCHEMA, "source": "live", "kind": "aim_panel", "job_dir": None,
        "pass_at_1": {"value": None, "n_total": 2, "n_valid": 0, "n_errored": 2},
        "trials": [{"trial": "t1", "task": "fx", "performer": "oracle", "status": "error", "reward": None,
                    "error": {"type": "AimPreflightError", "message": "credential expired"}, "items": {}},
                   {"trial": "t2", "task": "fx", "performer": "oracle", "status": "error", "reward": None,
                    "error": {"type": "AimGateFailure", "message": "gate failed"}, "items": {}}],
        "rasch": {"engine": "AIM Deploy inverted-CAT engine (test)", "aim_commit": ENGINE_BLOB_SHA[:8], "error": None,
                  "persons": [{"performer": "oracle", "measure": None, "se": None, "status": "error", "note": None}],
                  "items": [{"item": "i1", "mhc_level": None, "location": None, "status": "NO_DECLARED_LEVEL",
                             "note": None}]},
        "aim": {"measure": None, "se": None, "level": None, "level_status_word": None,
                "gates": [{"name": "fit", "status": "not_reported", "detail": None},
                          {"name": "weird", "status": "unknown-status", "detail": None}],
                "judges": [], "calibration_version": None, "row_key": None,
                "trial_label": "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).",
                "error": {"type": "AimUnscorableError", "message": "undecided waypoint"}},
        "why_both": None,
    }


class StubBackend:
    """Delegates read-only and text calls to the real backend; Harbor calls are stubbed (no Docker in tests)."""

    def __init__(self, result=None, block: threading.Event | None = None, leak_key=False):
        self.result, self.block, self.leak_key, self.seen_keys = result, block, leak_key, []
        self.list_tasks = lambda: [{"id": "fx-task", "kind": "task", "n_tasks": 1}]
        self.task_path = lambda tid: Path("/nonexistent/fx-task") if tid == "fx-task" else None
        self.list_jobs = lambda: [{"id": "fx-job", "finished": True}]
        self.fixture_texts = real_backend.fixture_texts
        self.job_path = lambda jid: Path("/nonexistent/fx-job") if jid == "fx-job" else None
        self.import_run = real_backend.import_run
        self.error = real_backend.error

    def score_text(self, text, performer, kind, judge, src="", severity=None):
        self.seen_keys.append(judge and judge.get("api_key"))
        if self.result is not None:
            return self.result
        return real_backend.score_text(text, performer, kind, judge, src, severity=severity)

    def _harbor(self, judge):
        self.seen_keys.append(judge and judge.get("api_key"))
        if self.block:
            self.block.wait(10)
        if self.leak_key:
            raise RuntimeError("upstream said: bad key " + str(judge.get("api_key")))
        return self.result or real_backend.error("BackendMissing", "stub")

    def run_task(self, tp, agent, judge):
        return self._harbor(judge)

    def regrade(self, jp, judge):
        return self._harbor(judge)


def stub_client(**kw) -> Client:
    app = server.App()
    app.backend = StubBackend(**kw)
    return Client(app)


# ------------------------------------------------------------------------------------------------ server basics
def test_binds_loopback_only(client):
    assert client.srv.server_address[0] == "127.0.0.1"
    assert server.HOST == "127.0.0.1" and server.DEFAULT_PORT == 8765
    src = Path(server.__file__).read_text(encoding="utf-8")
    assert "0.0.0.0" not in src and "--host" not in src


def test_csp_and_security_headers(client):
    for path in ("/", "/static/app.js", "/static/styles.css", "/api/state", "/api/recorded", "/nope"):
        _, h, _, _ = client.get(path)
        csp = h.get("Content-Security-Policy", "")
        assert "default-src 'none'" in csp and "connect-src 'self'" in csp and "script-src 'self'" in csp, path
        assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
        assert h.get("Cache-Control") == "no-store" and h.get("X-Content-Type-Options") == "nosniff"
        assert "Set-Cookie" not in h


def test_static_whitelist_and_host_and_origin_checks(client):
    assert client.get("/static/../server.py")[0] == 404
    assert client.get("/static/server.py")[0] == 404
    code, _, js, _ = client.req("GET", "/api/state", headers={"Host": "evil.example"})
    assert code == 421
    code, _, js, _ = client.req("POST", "/api/setup/provider", raw=b'{"kind":"fake"}', headers={"Content-Type": "text/plain"})
    assert code == 415
    code, _, js, _ = client.req("POST", "/api/setup/provider", {"kind": "fake"}, headers={"Origin": "https://evil.example"})
    assert code == 403


# ------------------------------------------------------------------------------------------------ wizard order
def test_wizard_order_enforced_server_side(client):
    assert client.post("/api/run/text", {"text": "x", "performer_kind": "ai"})[2]["error"]["type"] == "SetupIncomplete"
    assert client.post("/api/harbor/run", {"task": "x"})[2]["error"]["type"] == "SetupIncomplete"
    assert client.post("/api/setup/key", {"key": "abc"})[0] == 409            # key before provider
    assert client.post("/api/setup/provider", {"kind": "openai_compatible"})[0] == 400  # base URL required
    assert client.post("/api/setup/provider", {"kind": "openai_compatible", "base_url": "http://example.com/v1"})[0] == 400
    assert client.post("/api/setup/provider", {"kind": "openai_compatible", "base_url": "https://u:p@x.example/v1"})[0] == 400
    code, _, js, _ = client.post("/api/setup/provider", {"kind": "openai_compatible", "base_url": LIVE_LOCAL})
    assert code == 200 and js["setup"]["needs_key"] and not js["setup"]["ready"]
    code, _, js, _ = client.post("/api/run/text", {"text": "x", "performer_kind": "ai"})
    assert code == 409 and "key" in js["error"]["message"]
    code, _, js, _ = client.post("/api/setup/key", {"key": "has space"})
    assert code == 400
    code, _, js, _ = client.post("/api/setup/key", {"key": "k-abc123"})
    assert code == 200 and js["setup"]["key_set"] and js["setup"]["ready"] and "k-abc123" not in json.dumps(js)
    # validations still apply after setup
    assert client.post("/api/run/text", {"text": "   ", "performer_kind": "ai"})[2]["error"]["type"] == "EmptyWorkProduct"
    assert client.post("/api/run/text", {"text": "x", "performer_kind": "alien"})[0] == 400
    code, _, js, _ = client.post("/api/run/text", {"text": "A short work product.", "performer_kind": "robot"})
    assert code == 400 and js["error"]["type"] == "BadSeverity"     # no severity, no default
    code, _, js, _ = client.post("/api/run/text", {"text": "A short work product.", "performer_kind": "robot",
                                                   "severity": 0})
    assert code == 202
    done = client.wait(js["job"])
    assert done["html"] and ("summary" in done)
    # fake judges: no key step; switching provider drops the key
    code, _, js, _ = client.post("/api/setup/provider", {"kind": "fake"})
    assert js["setup"]["ready"] and not js["setup"]["key_set"]
    assert client.post("/api/setup/key", {"key": "abc"})[0] == 400
    code, _, js, _ = client.post("/api/setup/provider", {"kind": "venice"})
    assert js["setup"]["base_url"] == "https://api.venice.ai/api/v1" and not js["setup"]["ready"]


def test_page_flow_order_in_markup():
    html = (UI_DIR / "static" / "index.html").read_text(encoding="utf-8")
    order = [html.index(f'data-screen="{i}"') for i in range(6)]
    assert order == sorted(order)
    steps = re.findall(r'<li data-step="(\d)">([^<]+)</li>', html)
    assert [s[1] for s in steps] == ["Judge provider", "API key", "Mode", "Run", "Results"]
    for label in ("Run with AIM Deploy only (no Harbor)", "Run with Harbor", "Re-score a saved Harbor job",
                  "Import a Harbor run", "Demo with recorded results (no keys)", "Fake judges (offline test, $0)",
                  "https://api.venice.ai/api/v1", "Forget keys", "a person, an AI or a robot"):
        assert label in html, label
    for fid in ("baseUrl", "keyInput", "perfKind", "perfName", "workText", "workFile", "taskSel", "jobSel", "importPath"):
        assert re.search(r'<label class="field"[^>]*>[^<]*\s*<(input|select|textarea) id="%s"' % fid, html), fid


# ------------------------------------------------------------------------------------------------ key handling
def _scan_for_sentinel(roots, since: float) -> list[str]:
    hits = []
    skip = {".venv", ".venv-harbor", ".git", ".tools"}
    needle = SENTINEL.encode()
    for root in roots:
        root = Path(root)
        if not root.exists():
            continue
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in skip]
            for fn in fns:
                p = Path(dp) / fn
                try:
                    st = p.stat()
                    if st.st_mtime < since or st.st_size > 64 * 1024 * 1024 or not p.is_file():
                        continue
                    if needle in p.read_bytes():
                        hits.append(str(p))
                except OSError:
                    continue
    return hits


def test_sentinel_key_never_returned_logged_or_written(capfd):
    t0 = time.time() - 1
    c = stub_client(leak_key=True)
    try:
        assert c.post("/api/setup/provider", {"kind": "openai_compatible", "base_url": LIVE_LOCAL})[0] == 200
        code, _, js, _ = c.post("/api/setup/key", {"key": SENTINEL})
        assert code == 200 and js["setup"]["key_set"] is True
        for p in ("/", "/index.html", "/static/index.html", "/static/app.js", "/static/styles.css", "/api/state",
                  "/api/fixture_texts",
                  "/api/recorded", "/api/harbor/tasks", "/api/harbor/jobs", "/api/jobs/none"):
            c.get(p)
        code, _, js, _ = c.post("/api/run/text", {"text": "A short work product.", "performer_kind": "ai", "performer": "x",
                                                  "severity": 0})
        assert code == 202
        c.wait(js["job"])
        code, _, js, _ = c.post("/api/harbor/run", {"task": "fx-task"})
        assert code == 202
        done = c.wait(js["job"])
        assert "[key removed]" in done["html"] and done["summary"]["error"]["type"] == "RuntimeError"
        code, _, js, _ = c.post("/api/harbor/regrade", {"job": "fx-job"})
        c.wait(js["job"])
        code, _, js, _ = c.post("/api/harbor/import", {"job": "fx-job"})
        c.wait(js["job"])
        c.post("/api/harbor/import", {"path": "/nonexistent/path"})
        assert SENTINEL in c.srv.app.backend.seen_keys          # handed to the backend in memory
        code, _, js, _ = c.post("/api/setup/forget", {})
        assert js["setup"]["key_set"] is False and c.srv.app.keys.judge()["api_key"] is None
        assert c.get("/api/state")[2]["setup"]["key_set"] is False
    finally:
        c.close()
    for body in c.bodies:
        assert SENTINEL not in body
    out, err = capfd.readouterr()
    assert SENTINEL not in out and SENTINEL not in err
    hits = _scan_for_sentinel([paths.REPO_ROOT, paths.WORK_DIR, tempfile.gettempdir()], t0)
    assert hits == [], hits


def test_page_code_uses_no_browser_storage_or_external_hosts():
    js = (UI_DIR / "static" / "app.js").read_text(encoding="utf-8")
    html = (UI_DIR / "static" / "index.html").read_text(encoding="utf-8")
    for bad in ("localStorage", "sessionStorage", "document.cookie", "indexedDB", "caches.", "serviceWorker",
                "XMLHttpRequest", "eval(", "new Function"):
        assert bad not in js, bad
    assert not re.search(r"""fetch\(\s*["']https?:""", js)
    assert not re.search(r"""(src|href)=["']https?:""", html)
    assert "<script>" not in html and " style=" not in html and " on" + "click=" not in html
    assert 'type="password"' in html and 'id="keyInput"' in html
    assert 'inp.value = "";' in js  # the field is cleared at once


# ------------------------------------------------------------------------------------------------ error vs 0
def _field(html: str, name: str) -> list[str]:
    return re.findall(r'data-field="%s">(.*?)</(?:span|p|td)>' % name, html, re.S)


def test_error_renders_as_error_never_zero():
    h = render.render_summary(summary_with_error())
    for v in _field(h, "measure") + _field(h, "reward") + _field(h, "level"):
        assert "error" in v and re.sub(r"<[^>]+>", "", v).strip() not in ("0", "0.00", "0.0", "")
    assert "AimUnscorableError" in h and "undecided waypoint" in h and "AimPreflightError" in h
    assert 'class="err"' in h and "NOT REPORTED" in h
    assert "PASS" not in re.sub(r"pass@1|Pass rate|passed", "", h)  # an unknown gate status is never shown as passed
    assert "0%" not in h
    text = re.sub(r"<[^>]+>", " ", h).replace("counted as 0", "").replace("not a 0", "")
    assert not re.search(r"(?<![\w.−-])0(?:\.0+)?(?![\w.%])", text.replace("pass@1", ""))


def test_nan_and_genuine_zero_are_told_apart():
    s = summary_with_error()
    s["aim"] = dict(s["aim"], error=None, measure=float("nan"), se=0.31, level="L10")
    h = render.render_summary(s)
    assert "error" in _field(h, "measure")[0]
    s2 = summary_with_error()
    s2["pass_at_1"] = {"value": 0.0, "n_total": 3, "n_valid": 2, "n_errored": 1}
    s2["trials"][0] = dict(s2["trials"][0], status="scored", reward=0, error=None)
    h2 = render.render_summary(s2)
    assert "0%" in h2 and "0 (fail)" in h2 and "1 errored trial left out (never counted as 0)" in h2


def test_error_shows_through_the_server_not_as_zero():
    c = stub_client(result=summary_with_error())
    try:
        c.post("/api/setup/provider", {"kind": "fake"})
        code, _, js, _ = c.post("/api/run/text", {"text": "x", "performer_kind": "person", "severity": 0})
        done = c.wait(js["job"])
        assert "err" in done["html"] and "AimUnscorableError" in done["html"]
        assert done["summary"]["aim"]["measure"] is None
    finally:
        c.close()


def test_backend_missing_is_an_error_object(monkeypatch):
    monkeypatch.setattr(real_backend, "SCORE_TEXT", ("aim_harbor.no_such_module_track_d", ("score_text",)))
    res = real_backend.score_text("x", "p", "ai", {"kind": "fake", "base_url": None, "api_key": None})
    assert set(res) == {"error"} and res["error"]["type"] == "BackendMissing"
    assert "error" in render.render_summary(res) and 'class="err"' in render.render_summary(res)
    monkeypatch.setattr(real_backend, "RUN", ("aim_harbor.ui.render", ("no_such_fn",)))
    assert real_backend.run_task(Path("."), "oracle", None)["error"]["type"] == "BackendMissing"


def test_aim_block_is_wrapped_and_only_signature_kwargs_are_passed(monkeypatch, tmp_path):
    import types, sys
    mod = types.ModuleType("aim_harbor._track_d_fake_client")
    seen = {}

    def score_text(text, scale_id="mhc-l713", *, environ=None, fixtures_dir=None):
        seen.update(text=text, env=environ, fx=fixtures_dir)
        return {"measure": 0.5, "se": 0.3, "level": "L11", "level_status_word": "EXPLORATORY", "gates": [],
                "judges": [], "calibration_version": "v", "row_key": "r",
                "trial_label": "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).", "error": None}
    mod.score_text = score_text
    monkeypatch.setitem(sys.modules, mod.__name__, mod)
    monkeypatch.setattr(real_backend, "SCORE_TEXT", (mod.__name__, ("score_text",)))
    res = real_backend.score_text("hello", "bot-1", "robot", {"kind": "venice", "base_url": "https://b", "api_key": "k"})
    assert res["schema"] == render.SCHEMA and res["source"] == "live" and res["kind"] == "aim_text"
    assert res["pass_at_1"] == {"value": None, "n_total": 0, "n_valid": 0, "n_errored": 0}
    assert seen["env"][real_backend.ENV_API_KEY] == "k" and seen["env"][real_backend.ENV_PRESET] == "venice"
    # Mode 1 starts no AIM service and hands the fake-judge fixture of the release scorer
    assert not hasattr(real_backend, "SERVICE") and "AIM_HARBOR_AIM_URL" not in seen["env"] and seen["fx"] == real_backend.fake_judges_dir()
    assert real_backend.ENV_API_KEY not in os.environ          # the key never enters the process environment
    assert "performer" not in res                              # only schema keys reach the page
    h = render.render_summary(res)
    assert "Not applicable" in h and "L11" in h and "RECORDED EXAMPLE" not in h


# ------------------------------------------------------------------------------------------------ results view content
def test_results_order_mhc_words_label_and_why_both(client):
    _, _, js, _ = client.get("/api/recorded")
    h = js["examples"][0]["html"]
    i_pass, i_level = h.index("Pass rate (pass@1)"), h.index("Model of Hierarchical Complexity (MHC) scale")
    assert i_pass < i_level < h.index("the MHC scale")
    assert "Why both numbers" in h and "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)." in h
    assert "Gates" in h and "Judges (provenance)" in h and "NOT REPORTED" in h
    assert "standard error" in h


EVIDENCE_SCOPE = ("Designed for behavioral residuals (texts) from people, AI systems, or robots; the shipped calibration "
                  "and validation evidence covers AI-generated texts only.")


def test_why_note_states_what_the_evidence_covers(client):
    # the fallback note, used when a summary carries no note of its own
    fallback = render.render_summary(summary_with_error())
    assert fallback.count(EVIDENCE_SCOPE) == 1
    assert "shared by people, AIs and robots" not in fallback
    # a recorded example carries its own note (a pinned file), so the page adds the sentence beside the level
    examples = client.get("/api/recorded")[2]["examples"]
    assert examples
    for ex in examples:
        assert EVIDENCE_SCOPE not in ex["summary"]["why_both"] and ex["html"].count(EVIDENCE_SCOPE) == 1
    # a run with no level makes no such claim, so nothing is added to its own note
    no_level = dict(summary_with_error(), aim=None, why_both="Its own note.")
    assert EVIDENCE_SCOPE not in render.render_summary(no_level)


def test_live_call_note_is_about_the_harbor_add_on_only(client):
    page = client.get("/")[3]
    note = re.search(r'<p class="muted" id="liveJudgeNote">([^<]*)</p>', page).group(1)
    assert note == ("The Harbor add-on refuses live judge calls today. For live calls use the local app, the CLI or the "
                    "MCP server. With an OpenAI-compatible endpoint or Venice a run here ends in an error before any call "
                    "is made. Choose Fake judges to see a result.")
    assert "AIM Deploy refuses every live judge call" not in page


def test_recorded_level_comes_from_the_release_cut_mapping(client):
    from aim.deploy import cut_se as CSE
    cuts = CSE.load_cut_se()
    _, _, js, _ = client.get("/api/recorded")
    for ex in js["examples"]:
        a = ex["summary"]["aim"]
        k = cuts.order_of(a["measure"])
        assert a["level"] == f"L{k}" and a["level_status_word"] == CSE.band_label(cuts, k)
        assert f"L{k}" in ex["html"] and a["level_status_word"] in ex["html"]
    assert [e["summary"]["aim"]["level"] for e in js["examples"]] == ["L10", "L11"]


# ------------------------------------------------------------------------------------------------ recorded label
def test_recorded_example_label_on_every_recorded_screen_and_result(client):
    code, _, js, _ = client.get("/api/recorded")  # no setup needed, works offline
    assert code == 200 and js["examples"]
    for ex in js["examples"]:
        assert ex["summary"]["source"] == "recorded_example"
        h = ex["html"]
        assert 'class="rec-banner"' in h
        n_blocks = h.count('class="block-h"') + h.count("<h4>")
        assert h.count("RECORDED EXAMPLE") >= n_blocks + 1
        for blk in re.findall(r'<h3 class="block-h">(.*?)</h3>', h) + re.findall(r"<h4>(.*?)</h4>", h):
            assert "RECORDED EXAMPLE" in blk
    page = (UI_DIR / "static" / "index.html").read_text(encoding="utf-8")
    rec = re.search(r'data-screen="rec".*?</section>', page, re.S).group(0)
    assert rec.count("RECORDED EXAMPLE") >= 3 and 'id="recBanner"' in page
    js_src = (UI_DIR / "static" / "app.js").read_text(encoding="utf-8")
    assert js_src.count("(RECORDED EXAMPLE)") >= 2


def test_recorded_file_can_never_render_as_live(monkeypatch, tmp_path):
    data = json.loads(server.RECORDED_FILE.read_text(encoding="utf-8"))
    data["examples"][0]["summary"]["source"] = "live"
    f = tmp_path / "rec.json"
    f.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(server, "RECORDED_FILE", f)
    exs = server.load_recorded()
    assert all(e["summary"]["source"] == "recorded_example" for e in exs)
    assert "RECORDED EXAMPLE" in render.render_summary(exs[0]["summary"])


def test_live_results_carry_no_recorded_label():
    s = summary_with_error()
    assert "RECORDED EXAMPLE" not in render.render_summary(s)


# ------------------------------------------------------------------------------------------------ words
BANNED = summary.forbidden_words      # the words are held only as digests in aim_harbor/summary.py


def test_no_banned_words_in_any_ui_asset(client):
    files = [p for p in UI_DIR.rglob("*") if p.is_file() and p.suffix in (".py", ".html", ".js", ".css", ".json", ".md")]
    assert files
    for p in files:
        assert not BANNED(p.read_text(encoding="utf-8")), p
    # the add-on's README section (from "## AIM Deploy on Harbor" to the end) is the UI's user documentation
    readme = (paths.REPO_ROOT / "README.md").read_text(encoding="utf-8")
    section = readme[readme.index("\n## AIM Deploy on Harbor\n"):]
    assert "## Local demo UI" in section and not BANNED(section)
    for path in ("/", "/static/app.js", "/static/styles.css", "/api/recorded", "/api/state"):
        assert not BANNED(client.get(path)[3]), path
    assert not BANNED(render.render_summary(summary_with_error()))


def test_page_and_readme_say_early_preview(client):
    html = client.get("/")[3]
    assert "AIM Deploy local app." in html
    readme = (paths.REPO_ROOT / "README.md").read_text(encoding="utf-8")
    section = readme[readme.index("\n## AIM Deploy on Harbor\n"):]
    assert "AIM Deploy local app." in section


# ------------------------------------------------------------------------------------------------ long runs
def test_long_runs_poll_and_one_harbor_job_at_a_time():
    gate = threading.Event()
    c = stub_client(block=gate)
    try:
        c.post("/api/setup/provider", {"kind": "fake"})
        t0 = time.time()
        code, _, js, _ = c.post("/api/harbor/run", {"task": "fx-task"})
        assert code == 202 and time.time() - t0 < 5          # returns at once; the run continues in the background
        assert c.get(f"/api/jobs/{js['job']}")[2]["status"] == "running"
        code, _, js2, _ = c.post("/api/harbor/regrade", {"job": "fx-job"})
        assert code == 409 and js2["error"]["type"] == "Busy"
        assert c.post("/api/harbor/run", {"task": "../../etc"})[0] == 400
        assert c.post("/api/harbor/run", {"task": "fx-task", "agent": "some-other-agent"})[0] == 400
        gate.set()
        done = c.wait(js["job"])
        assert done["status"] == "done" and 'class="err"' in done["html"]
    finally:
        gate.set()
        c.close()


def test_main_parses_port_flag(monkeypatch):
    seen = {}

    class FakeSrv:
        server_address = ("127.0.0.1", 9999)

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            seen["closed"] = True

    monkeypatch.setattr(server, "make_server", lambda port: seen.setdefault("port", port) and FakeSrv() or FakeSrv())
    assert server.main(["--port", "9999"]) == 0 and seen == {"port": 9999, "closed": True}
