"""The seat source and the seat result page of the local demo UI (aim_harbor/ui). No Docker, no network beyond
127.0.0.1, no real key, $0. The seat numbers come from the release's seat scorer; the ratings are the FAKE SEAT JUDGES.

Run: .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor/test_seat_ui.py
"""
from __future__ import annotations

import hashlib
import html
import importlib.util
import json
import re
import subprocess
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from aim.deploy import messages as M
from aim.deploy import seat_data as sd
from aim.deploy import seat_scoring as ss
from aim_harbor import contract as C
from aim_harbor import paths, summary
from aim_harbor import release_score as RS
from aim_harbor import seat_results as SR
from aim_harbor import seat_score as SS
from aim_harbor.ui import backend, render, server

REPO = paths.REPO_ROOT
UI_DIR = REPO / "aim_harbor" / "ui"
FIX = REPO / "harbor" / "datasets" / "aim-panel-fixture"
SHOTS = REPO / "docs" / "screenshots"
RECORDED_FILE_SHA256 = "691c6c5cc70d71fcbc7a77ace7edd6afe257697d7bfa0bd33759412b5157839a"
RECORDED_PNG_SHA256 = "a52c450fe14b45a83847cfc608d997d981a57ad17a15578321e824e401dfb632"
MODE1_PNG_SHA256 = "403f4df1bc46823224fce69cf48b5fd7ef1729dad324f5985c9ff58b9bacbe31"
NO_PROVIDER_SENTENCE = "Seat scoring uses no provider. Your provider choice and key are not used for this result."
MODE1_SEAT_NOTE = "mode1.png does not show the Cal-2027.01 seats choice that release 2 added to the judge severities of that form."
RECORDED_NOT_RETAKEN = ("recorded.png was captured for release 1. It does not show the recorded seat example that release 2 added to "
         "that page. It was not recaptured.")
RECORDED_RETAKEN = "recorded.png was captured again for release 2, in the same way."
SEAT_SHOT_ROW = ("| seat_result.png | Seat result with the fake seat judges: a location and a range from the Cal-2027.01 seats, "
         "with no pass or fail and no level |")
SEAT_SHOT_LINE = ("![Seat result with the fake seat judges: a location and a range from the Cal-2027.01 seats, with no pass or "
         "fail and no level](docs/screenshots/seat_result.png)")
SEAT_SHOT_MISSING = "No image of the seat result page was captured for release 2."
SEAT_SHOT_CAPTURED = "seat_result.png was captured for release 2, in the same way."
RECORDED_INTRO = ("RECORDED EXAMPLE: these results are replayed from a file. The panel results were recorded on Oct 25, "
                  "2026; the seat example uses the Cal-2027.01 seats. Nothing is run here and no judge is called. No key "
                  "is needed.")
README_DEMO = ("Replays three recorded results: two from the Oct 25, 2026 calibration panel (two paragraphs by Benjamin "
               "Franklin, 1729) and one seat example on the Cal-2027.01 seats.")
README_SEATS_CHOICE = ("Or choose **Cal-2027.01 seats** and a level from 8 to 12: the result is a location and a range "
                       "only, with no level claim.")
README_SEATS_RESULT = ("A result on the Cal-2027.01 seats has no pass rate, level, status word, ruler or gate: it shows a "
                       "location and a range only. The rest of this section is about the other results.")
TEST_KEY = "sk-TEST-" + "SENTINEL-DO-NOT-USE-0000"   # built at run time (as test_track_d_ui.py)


def text_of(task: str) -> str:
    return (FIX / task / "solution" / "work_product.txt").read_text(encoding="utf-8")


def replay_pair(name: str) -> dict:
    pairs = json.loads((REPO / "tests" / "seat_replay.json").read_text(encoding="utf-8"))["pairs"]
    (p,) = [p for p in pairs if p["name"] == name]
    return p


def text_summary(order_text: str) -> dict:
    """The seat summary of one text whose result document is the base's answer to this order (in this process)."""
    return SR.seat_summary_for_text(SS.seat_block(ss.score_order_document(order_text), row_key=None), performer="p")


def example_order(level: int) -> str:
    return (REPO / "data" / "seat_orders" / f"order_l{level}.json").read_text(encoding="utf-8")


def without_block_lines(page: str) -> str:
    return re.sub(r'<div class="block-lines">.*?</div>', "", page, flags=re.S)


def same(got, want, where=()):
    """Floats within 1e-9 at any depth, everything else exactly."""
    if isinstance(want, bool) or want is None or isinstance(want, str):
        assert got == want, where
    elif isinstance(want, float):
        assert isinstance(got, float) and abs(got - want) <= 1e-9, where
    elif isinstance(want, int):
        assert (type(got), got) == (int, want), where
    elif isinstance(want, list):
        assert isinstance(got, list) and len(got) == len(want), where
        for i, (g, w) in enumerate(zip(got, want)):
            same(g, w, where + (i,))
    else:
        assert list(got) == list(want), where
        for k in want:
            same(got[k], want[k], where + (k,))


class Client:
    def __init__(self):
        self.srv = server.make_server(0)
        self.port = self.srv.server_address[1]
        self.t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.t.start()
        self.bodies: list = []

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"} if body is not None else {}
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                code, text = resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            code, text = e.code, e.read().decode("utf-8")
        self.bodies.append(text)
        return code, json.loads(text)

    def run_seat_text(self, text: str, level) -> dict:
        code, js = self.req("POST", "/api/run/text", {"text": text, "performer_kind": "ai", "performer": "p",
                                                      "severity_source": "seats", "seat_level": level})
        assert code == 202, js
        for _ in range(3000):                       # polled by count, no clock
            code, out = self.req("GET", f"/api/jobs/{js['job']}")
            assert code == 200
            if out["status"] == "done":
                return out
            time.sleep(0.1)
        raise AssertionError("the seat run did not finish")


@pytest.fixture
def client():
    c = Client()
    yield c
    c.close()


def fake_setup(c: Client) -> None:
    assert c.req("POST", "/api/setup/provider", {"kind": "fake"})[0] == 200


# ------------------------------------------------------------------------------------------------ the seat source
def test_seat_source_levels_8_to_12(client, monkeypatch, tmp_path):
    code, js = client.req("GET", "/api/severity_table")
    assert code == 200 and js["seat_levels"] == list(sd.LEVELS) and min(sd.LEVELS) == 8 and max(sd.LEVELS) == 12
    monkeypatch.setattr(sd, "LEVELS", (10, 11))
    assert client.req("GET", "/api/severity_table")[1]["seat_levels"] == [10, 11]
    monkeypatch.undo()
    page = (UI_DIR / "static" / "index.html").read_text(encoding="utf-8")
    (inner,) = re.findall(r'<select id="seatLevel"[^>]*>(.*?)</select>', page, re.S)
    assert "<option" not in inner
    assert ('value="seats"> Cal-2027.01 seats (location and range only), at level\n'
            '            <select id="seatLevel" aria-label="Level for the Cal-2027.01 seats" disabled></select>') in page
    # The seat choice stands after the published rows and their notes, so the table reads as the published choice's.
    assert page.index('id="sevTableNote"') < page.index('value="seats"') < page.index('value="entered"')
    # The page script sends the level as the number the server listed, never as text.
    js = (UI_DIR / "static" / "app.js").read_text(encoding="utf-8")
    assert 'body.seat_level = Number(byId("seatLevel").value);' in js and 'o.value = String(v);' in js
    five = re.compile(r"\b8\s*,\s*9\s*,\s*10\s*,\s*11\s*,\s*12\b")
    for p in sorted(UI_DIR.rglob("*")):
        if p.is_file() and p.suffix in (".py", ".js", ".html", ".css", ".json"):
            assert not five.search(p.read_text(encoding="utf-8")), p
    fake_setup(client)
    text = text_of("aim-panel-a")
    for level in client.req("GET", "/api/severity_table")[1]["seat_levels"]:
        out = client.run_seat_text(text, level)
        s = out["summary"]
        SR.validate_seat_summary(s)
        assert s["counts"]["n_seat_scored"] == 1 and s["seat"]["result"]["level_named_by_caller"] == level
        assert render.SEAT_HEADING in out["html"]
    # A level that is not in the response: the fixture has no ratings for it -> the add-on's own fixture error.
    out = client.run_seat_text(text, 13)
    assert out["summary"]["error"]["type"] == "AimJudgeError"
    assert out["summary"]["error"]["message"].startswith("FAKE_SEAT_LEVEL_UNKNOWN") and 'class="err"' in out["html"]
    # The same level where the fixture holds ratings, so the order reaches the base -> the base's refusal.
    ratings = json.loads(SS.fake_seat_order(text.encode("utf-8"), 10))["ratings"]
    fx = tmp_path / "fx"
    fx.mkdir()
    odd = ("10", float(10))       # a level of another type: handed on as it is, so the base refuses it
    (fx / SS.FAKE_SEAT_JUDGES_FILE).write_text(json.dumps({
        "schema": SS.FAKE_SEAT_SCHEMA, "label": SS.FAKE_SEAT_LABEL, "data_label": "FAKE",
        "fixtures": {C.fixture_id_for_text(text.encode("utf-8")): {
            "task": "t", "levels": dict({"13": ratings}, **{json.dumps(v): ratings for v in odd})}}}))
    monkeypatch.setattr(backend, "fake_seat_judges_dir", lambda: fx)
    for level in (13,) + odd:
        out = client.run_seat_text(text, level)
        got = json.loads(SS.fake_seat_order(text.encode("utf-8"), level, fx))["level"]
        assert (type(got), got) == (type(level), level)
        base = ss.score_order_document(json.dumps({"schema": ss.ORDER_SCHEMA, "level": level, "ratings": ratings}))
        assert base["scored"] is False, level
        s = out["summary"]
        SR.validate_seat_summary(s)
        assert s["counts"] == {"n_total": 1, "n_seat_scored": 0, "n_errored": 1}, level
        assert s["trials"][0]["error"] == base["refusal"]["message"]
        assert html.escape(base["refusal"]["message"], quote=True) in out["html"]
        assert 'data-field="location"><span class="missing">' in out["html"]


# ------------------------------------------------------------------------------------------------ the seat page
def test_seat_result_has_no_level_word_no_ruler_no_reward_no_rate(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("a release 1 block was called for a seat result")

    for name in ("ruler_svg", "_release_cuts", "pass_block", "level_block", "trials_html", "rasch_html"):
        monkeypatch.setattr(render, name, refuse)
    assert render.SEAT_HEADING == "Location and range from Cal-2027.01 seats"
    assert render.SEAT_PLAIN == ("This trial was scored with Cal-2027.01 seats. It reports a location and a range "
                                 "only. It carries no pass or fail and no level. The value `aim_seat_scored` marks a "
                                 "scored trial; it is not a pass and not a rate.")
    assert render.SEAT_REWARD_WORDS == "not reported for seat results"
    for level in sd.LEVELS:
        s = text_summary(example_order(level))
        page = render.render_summary(s)
        assert render.SEAT_HEADING in page and render.SEAT_PLAIN in html.unescape(page)
        rest = without_block_lines(page)
        assert "<svg" not in rest and "pass@1" not in rest and "%" not in rest and "Pass rate" not in rest
        assert not re.search(r"\bL(?:%s)\b" % "|".join(str(v) for v in sd.LEVELS), rest), level
        assert render.PLAIN_SE_LABEL not in page and "level_status_word" not in page
        cells = re.findall(r'<td data-field="reward">(.*?)</td>', page)
        assert cells == [f'<span class="missing">{render.SEAT_REWARD_WORDS}</span>']
        assert not re.search(r'data-field="reward">\s*[-−]?\d', page)
        loc = re.findall(r'<td data-field="location">(.*?)</td>', page)
        assert loc == [render.num(s["seat"]["result"]["location"], 3)]


def test_block_lines_shown_verbatim():
    for level in sd.LEVELS:
        s = text_summary(example_order(level))
        lines = s["seat"]["result"]["block_lines"]
        page = render.render_seat_summary(s)
        shown = re.findall(r'<p class="block-line">(.*?)</p>', page)
        assert shown == [html.escape(line, quote=True) for line in lines], level
        assert [html.unescape(x) for x in shown] == lines


def _head_render():
    """render.py as the last commit holds it, or None where there is no git checkout."""
    try:
        r = subprocess.run(["git", "--no-optional-locks", "show", "HEAD:aim_harbor/ui/render.py"], cwd=str(REPO),
                           capture_output=True, text=True, timeout=60)
    except OSError:
        return None
    if r.returncode != 0:
        return None
    mod = types.ModuleType("render_at_head")
    exec(compile(r.stdout, "render_at_head", "exec"), mod.__dict__)
    return mod


def test_release_1_page_unchanged_for_release_1_block(monkeypatch):
    summaries = [ex["summary"] for ex in server.load_recorded()]
    live = json.loads(json.dumps(summaries[0]))
    live["source"] = "live"
    summaries.append(live)
    head = _head_render()
    if head is not None and head.SCHEMA == render.SCHEMA:
        for s in summaries:
            assert render.render_summary(s) == head.render_summary(s)

    def refuse(*a, **k):
        raise AssertionError("a release 1 summary reached the seat page")

    monkeypatch.setattr(render, "render_seat_summary", refuse)
    for s in summaries:
        page = render.render_summary(s)
        assert "Pass rate (pass@1)" in page and render.SEAT_HEADING not in page and "SchemaError" not in page


def test_seat_page_prints_warning_and_remedy_lines():
    src = (UI_DIR / "render.py").read_text(encoding="utf-8")
    assert M.WARNING_PREFIX not in src and M.REMEDY_PREFIX not in src
    s = text_summary(replay_pair("cutoff_judge_l12")["order_text"])
    res = s["seat"]["result"]
    assert res["warnings"]
    page = render.render_seat_summary(s)
    first_line = page.index('<p class="block-line">')
    for w in res["warnings"]:
        shown = html.escape(M.WARNING_PREFIX + w["text"], quote=True)
        assert shown in page and page.index(shown) < first_line
    refused = text_summary(replay_pair("category_9")["order_text"])
    ref = refused["seat"]["result"]["refusal"]
    page = render.render_seat_summary(refused)
    message = html.escape(ref["message"], quote=True)
    remedy = html.escape(M.REMEDY_PREFIX + ref["remedy"], quote=True)
    assert message in page and remedy in page and page.index(message) < page.index(remedy)
    assert 'data-field="location"><span class="missing">' in page


def test_error_row_carries_the_remedy_of_its_refusal(tmp_path):
    assert SR.SEAT_TRIAL_KEYS == ("trial", "task", "performer", "status", "error", "remedy", "seat")
    refused = SS.seat_block(ss.score_order_document(replay_pair("category_9")["order_text"]), row_key=None)
    scored = SS.seat_block(ss.score_order_document(example_order(10)), row_key=None)
    ref = refused["result"]["refusal"]
    assert isinstance(ref["remedy"], str) and ref["remedy"]
    remedy = html.escape(M.REMEDY_PREFIX + ref["remedy"], quote=True)
    message = html.escape(ref["message"], quote=True)
    # One text: the row takes the remedy; the page shows the remedy line of the block itself, once.
    s = SR.seat_summary_for_text(refused, performer="p")
    assert s["trials"][0]["remedy"] == ref["remedy"]
    assert render.render_seat_summary(s).count(remedy) == 1
    assert SR.seat_summary_for_text(scored, performer="p")["trials"][0]["remedy"] is None
    # A job: the error row takes the remedy, and the page, which does not show its seat block, shows the remedy line
    # under the message.
    job = tmp_path / "job"
    for name, block, rewards, exc in (("a", scored, SR.SEAT_REWARDS, None),
                                      ("g", refused, None, {"exception_type": "AimGateFailed",
                                                            "exception_message": ref["message"]})):
        (job / name / "verifier").mkdir(parents=True)
        (job / name / "verifier" / SS.SEAT_BLOCK_FILE).write_text(json.dumps(block), encoding="utf-8")
        (job / name / "result.json").write_text(json.dumps({"trial_name": name, "task_name": name, "verifier_result": {
            "rewards": rewards}, "exception_info": exc}), encoding="utf-8")
    (job / "result.json").write_text("{}", encoding="utf-8")
    doc = SR.seat_summary_from_job(job)
    assert [(t["trial"], t["status"], t["remedy"]) for t in doc["trials"]] == [("a", "seat_scored", None),
                                                                              ("g", "error", ref["remedy"])]
    page = render.render_seat_summary(doc)
    assert page.count(remedy) == 1 and page.index(message) < page.index(remedy)
    # The check of a trial row: the remedy is null or a non-empty string, and null on a scored row.
    for i, value, kept in ((1, None, True), (1, "", False), (1, 5, False), (0, ref["remedy"], False)):
        bad = json.loads(json.dumps(doc))
        bad["trials"][i]["remedy"] = value
        if kept:
            SR.validate_seat_summary(bad)
        else:
            with pytest.raises(SR.SeatSummaryInvalid):
                SR.validate_seat_summary(bad)


def test_live_choice_never_gives_a_seat_result_without_the_sentence(client):
    live = next(k for k, v in server.PROVIDERS.items() if v["needs_key"] and v["base_url"] is None)
    code, _ = client.req("POST", "/api/setup/provider", {"kind": live, "base_url": "http://127.0.0.1:9"})
    assert code == 200
    assert client.req("POST", "/api/setup/key", {"key": TEST_KEY})[0] == 200
    for level in (10, 13):
        out = client.run_seat_text(text_of("aim-panel-a"), level)
        if "schema" in out["summary"]:
            assert html.escape(NO_PROVIDER_SENTENCE, quote=True) in out["html"]
    out = client.run_seat_text(text_of("aim-panel-a"), 10)
    assert out["summary"]["counts"]["n_seat_scored"] == 1 and NO_PROVIDER_SENTENCE in html.unescape(out["html"])
    out = client.run_seat_text(text_of("aim-panel-gatefail"), 10)
    assert out["summary"]["counts"] == {"n_total": 1, "n_seat_scored": 0, "n_errored": 1}
    assert NO_PROVIDER_SENTENCE in html.unescape(out["html"])
    assert not [b for b in client.bodies if TEST_KEY in b]
    assert render.SEAT_NO_PROVIDER == NO_PROVIDER_SENTENCE


def test_seat_run_needs_no_key_and_other_runs_still_do(client):
    text = text_of("aim-panel-a")
    seat = {"text": text, "performer_kind": "ai", "performer": "p", "severity_source": "seats", "seat_level": 10}
    code, js = client.req("POST", "/api/run/text", seat)
    assert code == 409 and js["error"]["type"] == "SetupIncomplete" and js["error"]["message"].startswith("Step 1")
    live = next(k for k, v in server.PROVIDERS.items() if v["needs_key"] and v["base_url"] is None)
    code, js = client.req("POST", "/api/setup/provider", {"kind": live, "base_url": "http://127.0.0.1:9"})
    assert code == 200 and js["setup"]["needs_key"] and not js["setup"]["ready"] and not js["setup"]["key_set"]
    out = client.run_seat_text(text, 10)
    assert out["summary"]["counts"]["n_seat_scored"] == 1 and NO_PROVIDER_SENTENCE in html.unescape(out["html"])
    for other in ({"severity_source": "published", "severity_level": "L10"}, {"severity": 0}):
        code, js = client.req("POST", "/api/run/text", dict({"text": text, "performer_kind": "ai"}, **other))
        assert code == 409 and js["error"]["type"] == "SetupIncomplete" and js["error"]["message"].startswith("Step 2")
    for path in ("/api/harbor/run", "/api/harbor/regrade", "/api/harbor/import"):
        code, js = client.req("POST", path, {"task": "x", "job": "x", "severity_source": "seats"})
        assert code == 409 and js["error"]["message"].startswith("Step 2"), path
    # The page still asks for a key at step 2 when the chosen provider needs one.
    script = (UI_DIR / "static" / "app.js").read_text(encoding="utf-8")
    assert script.count("if (state.step === 2) return !!s.ready;") == 1


# ------------------------------------------------------------------------------------------------ recorded examples
def test_api_recorded_keeps_examples_and_adds_seat_examples(client):
    code, js = client.req("GET", "/api/recorded")
    assert code == 200 and list(js) == ["label", "examples", "seat_examples"]
    assert [{k: v for k, v in ex.items() if k != "html"} for ex in js["examples"]] == server.load_recorded()
    data = json.loads((UI_DIR / "recorded" / "recorded_examples.json").read_text(encoding="utf-8"))
    assert [ex["id"] for ex in js["examples"]] == [ex["id"] for ex in data["examples"]]
    assert js["label"] == data["label"] == render.RECORDED_LABEL
    (seat,) = js["seat_examples"]
    assert set(seat) == {"title", "summary", "html"} and render.RECORDED_LABEL in seat["html"]


def test_recorded_seat_example_renders():
    data = json.loads((UI_DIR / "recorded" / "recorded_seat_examples.json").read_text(encoding="utf-8"))
    assert list(data) == ["label", "seat_examples"] and data["label"] == render.RECORDED_LABEL
    assert len(data["seat_examples"]) == 1
    for ex in data["seat_examples"]:
        assert list(ex) == ["title", "summary"] and ex["title"] == "Cal-2027.01 seats (location and range only)"
        SR.validate_seat_summary(ex["summary"])
        assert ex["summary"]["seat"]["result"]["level_named_by_caller"] == 10
        page = render.render_seat_summary(ex["summary"], recorded=True)
        heads = re.findall(r"<h[1-6][^>]*>(.*?)</h[1-6]>", page)
        assert heads and all(render.RECORDED_LABEL in h for h in heads)
        assert 'class="rec-banner"' in page and "SchemaError" not in page
        fresh = SS.run_seat(SS.fake_seat_order(text_of("aim-panel-a").encode("utf-8"), 10))
        assert sorted(fresh) == sorted(ss.RESULT_KEYS)
        for block in (ex["summary"]["seat"], ex["summary"]["trials"][0]["seat"]):
            stored = block["result"]
            for k in ("block_lines", "refusal", "warnings"):
                assert fresh[k] == stored[k], k
            same(json.loads(ss.dumps_document(fresh)), stored)


def test_recorded_examples_file_bytes_unchanged():
    raw = (UI_DIR / "recorded" / "recorded_examples.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == RECORDED_FILE_SHA256


def test_recorded_page_and_readme_name_the_seat_example():
    page = (UI_DIR / "static" / "index.html").read_text(encoding="utf-8")
    rec = page[page.index('<section data-screen="rec"'):]
    assert page.count(RECORDED_INTRO) == 1 and f'<p class="intro">{RECORDED_INTRO}</p>' in rec[:rec.index("</section>")]
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    section = " ".join(readme[readme.index("\n## AIM Deploy on Harbor\n"):].split())
    for sentence in (README_DEMO, README_SEATS_CHOICE, README_SEATS_RESULT):
        assert section.count(sentence) == 1, sentence
    assert "**Demo with recorded results (no keys).** " + README_DEMO in section
    assert '"' + RS.SEVERITY_SOURCE_ENTERED + '". ' + README_SEATS_CHOICE + " - **Run with Harbor:**" in section
    assert "### Reading the results " + README_SEATS_RESULT + " The pass rate (pass@1)" in section
    spec = importlib.util.spec_from_file_location("seat_checks_by_path", REPO / "tests" / "seat_checks.py")
    checks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checks)
    for sentence in (RECORDED_INTRO, README_DEMO, README_SEATS_CHOICE, README_SEATS_RESULT):
        assert checks.barred_word_hits(sentence) == [] and not summary.forbidden_words(sentence), sentence


# ------------------------------------------------------------------------------------------------ images
def test_seat_path_images_have_their_sentences():
    shots = (SHOTS / "README.md").read_text(encoding="utf-8")
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    present = [s for s in (RECORDED_NOT_RETAKEN, RECORDED_RETAKEN) if s in shots]
    assert len(present) == 1
    same = hashlib.sha256((SHOTS / "recorded.png").read_bytes()).hexdigest() == RECORDED_PNG_SHA256
    assert (present[0] == RECORDED_NOT_RETAKEN) is same
    if (SHOTS / "seat_result.png").is_file():
        assert SEAT_SHOT_ROW in shots.splitlines() and SEAT_SHOT_CAPTURED in shots and SEAT_SHOT_LINE in readme.splitlines() and SEAT_SHOT_MISSING not in shots
    else:
        assert SEAT_SHOT_MISSING in shots and SEAT_SHOT_ROW not in shots and SEAT_SHOT_CAPTURED not in shots and SEAT_SHOT_LINE not in readme
    if hashlib.sha256((SHOTS / "mode1.png").read_bytes()).hexdigest() == MODE1_PNG_SHA256:
        assert MODE1_SEAT_NOTE in shots
    lines = shots.split("\n")
    for s in [x for x in (MODE1_SEAT_NOTE, RECORDED_NOT_RETAKEN, RECORDED_RETAKEN, SEAT_SHOT_MISSING, SEAT_SHOT_CAPTURED) if x in shots]:
        i = lines.index(s)
        assert lines[i - 1] == "" and lines[i + 1] == ""
        assert shots.index("mode1_result.png was captured before") < shots.index(s) < shots.index("| File | Screen |")
