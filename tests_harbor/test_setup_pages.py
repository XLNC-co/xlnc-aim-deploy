"""The setup pages of the local demo say what the app does today.

The suite has no browser, so each test reads a file or the answer of a route on 127.0.0.1; what a browser shows is
read from the page file and the page script. No Docker, no network, $0.

Run: .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor/test_setup_pages.py
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import threading
import urllib.request
from pathlib import Path

import pytest

from aim_harbor import paths, release_score, summary
from aim_harbor.ui import backend, server

REPO = paths.REPO_ROOT
PAGE = REPO / "aim_harbor" / "ui" / "static" / "index.html"
SCRIPT = REPO / "aim_harbor" / "ui" / "static" / "app.js"
README = REPO / "README.md"
SHOTS = REPO / "docs" / "screenshots"

# The planned text of each sentence, as the page, the page script and the README hold it.
KEY_STEP_HEADING = "API key (not used by this app today)"
KEY_NOT_USED = "The key is held in memory. This app does not send it to any judge service and does not test it."
FIXTURE_LABEL = ('Or load a fixture work product. The fake judges hold ratings for the ones marked "ratings held"; '
                 "any other text ends in an error. Fake judges are test data, not a calibration.")
MARK_HELD = "(ratings held)"
MARK_NONE = "(no ratings: shows an error)"
README_FIXTURES = ('Fake judges hold ratings for the fixture work products that the list on that screen marks '
                   '"ratings held"; any other text needs real')
FIXTURE_LOADED = "Loaded fixture aim-panel-a. The performer was set to An AI."
FIXTURE_LOADED_EXAMPLE = ("aim-panel-a", "An AI")
KEY_CLEARED = "The provider changed, so the key you set for the previous provider was cleared."
PLACEHOLDER = "0 is a placeholder, not an estimate for any judge."
HELD_RATINGS = ("These ratings are made-up test data. To score ratings you hold, use the seat scorer panel in the "
                "main app, or the command line.")
HELD_RATINGS_NO_PANEL = "These ratings are made-up test data. To score ratings you hold, use the command line."
SCORER_ENV = ("Scoring runs the release scorer in this repository's .venv. If that folder is missing, create it as "
              "the README describes, then restart this app.")
README_SCORER_ENV = ('To watch results with no key, choose "Demo with recorded results". Scoring with the fake judges '
                     "runs the release scorer in this repository's .venv, which needs numpy.")
APP_GONE = "This page cannot reach the app. It may have stopped. Start it again, then reload this page."
README_KEY = "It would go only to the judge provider you chose; today this app sends it to no judge service."
FIXTURE_DOC = ("Work products of the aim-panel fixture tasks. The fake judges (_judges/fake) hold ratings for the ones "
               "whose `ratings_held` is true; any other text ends in an error.")
WIZARD_NOT_RETAKEN = ('wizard.png was captured for release 1, before the heading of the key step was reworded and '
                      'before the sentence under the "Key set" line was added. It was not recaptured.')
WIZARD_RETAKEN = "wizard.png was captured again for release 2, in the same way."
MODE1_NOT_RETAKEN = ("mode1.png was captured for release 1, before the label of the fixture list was reworded, before "
                     "the entries of that list gained their marks and before the page said which performer a loaded "
                     "fixture sets. It was not recaptured.")
MODE1_RETAKEN = "mode1.png was captured again for release 2, in the same way, and cropped at the same line."

# The words these sentences replace.
OLD_KEY_STEP_HEADING = "Enter your API key"
OLD_FIXTURE_LABEL = ("Or load a fixture work product (the texts the fake judges hold ratings for; fake judges are test "
                     "data, not a calibration)")
OLD_README_FIXTURES = "Fake judges can score the fixture work products listed on that screen"
OLD_README_KEY = "It goes only to the judge provider you chose."

# The sha256 of each page image as release 1 shipped it.
WIZARD_SHA256 = "674b4eb79a57214208eb4b3eefda5bbfa45ee7e759c107911ff54b566a0545e0"
MODE1_SHA256 = "403f4df1bc46823224fce69cf48b5fd7ef1729dad324f5985c9ff58b9bacbe31"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _screen(html: str, screen: str) -> str:
    start = html.index('<section data-screen="%s"' % screen)
    return html[start:html.index("</section>", start)]


def _harbor_section() -> str:
    readme = _text(README)
    return readme[readme.index("\n## AIM Deploy on Harbor\n"):]


def _block_after(src: str, opener: str) -> str:
    """The text inside the braces that open at the end of `opener` (which must stand once in src)."""
    assert src.count(opener) == 1, opener
    i = src.index(opener) + len(opener)
    depth = 1
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i:j]
    raise AssertionError("no closing brace after " + opener)


def _loaded_parts(js: str) -> tuple:
    branch = _block_after(js, "if (t.id === id) {")
    m = re.search(r'byId\("fileMsg"\)\.textContent = "([^"]*)" \+ t\.id \+ "([^"]*)" \+ '
                  r'perf\.options\[perf\.selectedIndex\]\.text \+ "([^"]*)";', branch)
    assert m, branch
    return branch, m.groups()


def _option_text(html: str, select_id: str, value: str) -> str:
    sel = html[html.index('<select id="%s">' % select_id):]
    sel = sel[:sel.index("</select>")]
    m = re.search(r'<option value="%s">([^<]+)</option>' % re.escape(value), sel)
    assert m, value
    return m.group(1)


def _held(text: str) -> bool:
    try:
        release_score.fake_ratings(text.encode("utf-8"), backend.fake_judges_dir())
    except Exception:
        return False
    return True


@pytest.fixture
def local_app():
    srv = server.make_server(0)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    def call(method: str, path: str, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (srv.server_address[1], path), data=data,
                                     method=method, headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8"))

    yield call
    srv.shutdown()
    srv.server_close()


def test_key_step_says_the_key_is_not_used():
    html = _text(PAGE)
    step = _screen(html, "2")
    assert '<h1 id="h2">%s</h1>' % KEY_STEP_HEADING in step
    assert step.count(KEY_NOT_USED) == 1
    assert step.index('id="keyState"') < step.index(KEY_NOT_USED) < step.index('id="keyMsg"')
    assert OLD_KEY_STEP_HEADING not in html
    steps = re.findall(r'<li data-step="(\d)">([^<]+)</li>', html)
    assert [s[1] for s in steps] == ["Judge provider", "API key", "Mode", "Run", "Results"]
    assert re.search(r'<label class="field">API key\s*<input id="keyInput" type="password"', step)
    js = _text(SCRIPT)
    assert 'ks.textContent = s.key_set ? "Key set" : (s.needs_key ? "No key set" : "No key needed");' in js
    assert 'inp.value = "";' in js


def test_fixture_list_marks_which_texts_have_ratings(local_app):
    listed = local_app("GET", "/api/fixture_texts")["texts"]
    folders = sorted(p.parent.parent.name for p in
                     (backend.harbor_datasets_dir() / "aim-panel-fixture").glob("*/solution/work_product.txt"))
    assert [t["id"] for t in listed] == folders and listed
    answers = [_held(t["text"]) for t in listed]
    assert [t["ratings_held"] for t in listed] == answers
    assert all(isinstance(t["ratings_held"], bool) for t in listed)
    assert True in answers and False in answers
    assert " ".join(backend.fixture_texts.__doc__.split()) == FIXTURE_DOC
    html = _text(PAGE)
    label = html[html.index(FIXTURE_LABEL):]
    assert label.index('<select id="fixtureSel">') < label.index("</label>")
    assert OLD_FIXTURE_LABEL not in html
    js = _text(SCRIPT)
    assert 'var RATINGS_HELD = %s;' % json.dumps(MARK_HELD) in js
    assert 'var NO_RATINGS = %s;' % json.dumps(MARK_NONE) in js
    assert 'return t.id + " " + (t.ratings_held === true ? RATINGS_HELD : NO_RATINGS);' in js
    section = _harbor_section()
    assert section.count(README_FIXTURES) == 1 and OLD_README_FIXTURES not in section


def test_fixture_choice_names_the_performer_it_set():
    js = _text(SCRIPT)
    handler = _block_after(js, 'byId("fixtureSel").addEventListener("change", function () {')
    branch, parts = _loaded_parts(js)
    assert branch in handler
    assert 'perf = byId("perfKind"); perf.value = "ai";' in branch
    assert branch.index('perf.value = "ai";') < branch.index('byId("fileMsg").textContent')
    assert "innerHTML" not in branch
    html = _text(PAGE)
    performer = _option_text(html, "perfKind", "ai")
    fixture_id, example_performer = FIXTURE_LOADED_EXAMPLE
    assert performer == example_performer
    assert parts[0] + fixture_id + parts[1] + performer + parts[2] == FIXTURE_LOADED
    run = _screen(html, "4")
    assert run.index('id="fixtureSel"') < run.index('id="fileMsg"') < run.index('id="sevBox"')


def test_provider_change_says_the_key_was_cleared(local_app):
    keyed = next(k for k, v in local_app("GET", "/api/state")["providers"].items()
                 if v["needs_key"] and v["base_url"])
    first = local_app("POST", "/api/setup/provider", {"kind": keyed})["setup"]
    assert first["needs_key"] and not first["key_set"]
    held = local_app("POST", "/api/setup/key", {"key": "not-a-key"})["setup"]
    assert held["key_set"] is True
    same = local_app("POST", "/api/setup/provider", {"kind": keyed})["setup"]
    assert same["key_set"] is True
    changed = local_app("POST", "/api/setup/provider", {"kind": "fake"})["setup"]
    assert changed["key_set"] is False
    js = _text(SCRIPT)
    assert 'var KEY_CLEARED = %s;' % json.dumps(KEY_CLEARED) in js
    assert js.count("KEY_CLEARED") == 2
    body = _block_after(js, "function chooseProvider() {")
    before = body.index("var keyWasSet = !!(state.setup && state.setup.key_set);")
    assert before < body.index('api("POST", "/api/setup/provider", body)')
    answer = _block_after(body, 'api("POST", "/api/setup/provider", body).then(function (r) {')
    emptied = 'byId("keyClearedMsg").textContent = "";'
    assert js.count(emptied) == 1 and answer.lstrip().startswith(emptied)
    assert answer.index(emptied) < answer.index("if (!r.ok)")
    shown = 'if (keyWasSet && !state.setup.key_set) { byId("keyClearedMsg").textContent = KEY_CLEARED; }'
    assert body.index("state.setup = r.data.setup;") < body.index(shown)
    assert 'id="keyClearedMsg"' in _screen(_text(PAGE), "1")


def test_run_step_names_the_scorer_environment(monkeypatch):
    html = _text(PAGE)
    run = _screen(html, "4")
    aim_only = run[run.index('<div id="runAim"'):run.index('<div id="runHarbor"')]
    assert aim_only.count(SCORER_ENV) == 1
    assert re.search(re.escape(SCORER_ENV) + r'</p>\s*<button class="btn btn-primary" id="runText"', aim_only)
    assert SCORER_ENV not in run[run.index('<div id="runHarbor"'):]
    section = _harbor_section()
    assert section.count(README_SCORER_ENV) == 1
    assert "python3 -m venv .venv " in section
    monkeypatch.delenv(release_score.RELEASE_PYTHON_ENV, raising=False)
    venv = REPO / ".venv"
    assert release_score.release_python() == venv / "bin" / "python"
    for sentence in (SCORER_ENV, README_SCORER_ENV):
        assert "this repository's " + venv.name in sentence


def test_setup_page_sentences_equal_the_planned_text():
    html, js, section = _text(PAGE), _text(SCRIPT), _harbor_section()
    for sentence in (KEY_STEP_HEADING, KEY_NOT_USED, FIXTURE_LABEL, PLACEHOLDER, SCORER_ENV):
        assert html.count(sentence) == 1, sentence
    assert (html.count(HELD_RATINGS), html.count(HELD_RATINGS_NO_PANEL)) in ((1, 0), (0, 1))
    note = HELD_RATINGS if HELD_RATINGS in html else HELD_RATINGS_NO_PANEL
    provider = _screen(html, "1")
    assert provider.index('value="fake"') < provider.index("</fieldset>") < provider.index(note)
    sev = html[html.index('id="judgeSeverity"'):]
    assert sev.index(PLACEHOLDER) < sev.index('id="severityHelp"')
    for name, sentence in (("APP_GONE", APP_GONE), ("KEY_CLEARED", KEY_CLEARED), ("RATINGS_HELD", MARK_HELD),
                           ("NO_RATINGS", MARK_NONE)):
        assert js.count("var %s = %s;" % (name, json.dumps(sentence))) == 1, name
    helper = _block_after(js, "function api(method, path, body) {")
    assert 'error: { type: "NetworkError", message: APP_GONE }' in helper
    _, parts = _loaded_parts(js)
    fixture_id, performer = "aim-panel-b", "A robot"
    planned = FIXTURE_LOADED
    for example, value in zip(FIXTURE_LOADED_EXAMPLE, (fixture_id, performer)):
        assert planned.count(example) == 1
        planned = planned.replace(example, value)
    assert parts[0] + fixture_id + parts[1] + performer + parts[2] == planned
    for sentence in (README_FIXTURES, README_SCORER_ENV, README_KEY):
        assert section.count(sentence) == 1, sentence
    for old, text in ((OLD_KEY_STEP_HEADING, html), (OLD_FIXTURE_LABEL, html), (OLD_README_FIXTURES, section),
                      (OLD_README_KEY, section)):
        assert old not in text, old
    shots = _text(SHOTS / "README.md")
    for pair in ((WIZARD_NOT_RETAKEN, WIZARD_RETAKEN), (MODE1_NOT_RETAKEN, MODE1_RETAKEN)):
        assert sum(shots.count(s) for s in pair) == 1, pair
    spec = importlib.util.spec_from_file_location("seat_checks_by_path", REPO / "tests" / "seat_checks.py")
    checks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checks)
    planned_texts = (KEY_STEP_HEADING, KEY_NOT_USED, FIXTURE_LABEL, MARK_HELD, MARK_NONE, README_FIXTURES,
                     FIXTURE_LOADED, KEY_CLEARED, PLACEHOLDER, HELD_RATINGS, HELD_RATINGS_NO_PANEL, SCORER_ENV,
                     README_SCORER_ENV, APP_GONE, README_KEY, WIZARD_NOT_RETAKEN, WIZARD_RETAKEN, MODE1_NOT_RETAKEN,
                     MODE1_RETAKEN)
    for sentence in planned_texts:
        assert checks.barred_word_hits(sentence) == [], sentence
        assert not summary.forbidden_words(sentence), sentence


def test_each_changed_page_image_has_one_of_its_two_sentences():
    shots = _text(SHOTS / "README.md")
    lines = shots.split("\n")
    after = shots.index("mode1_result.png was captured before")
    table = shots.index("| File | Screen |")
    for image, release_1_sha256, not_retaken, retaken in (
            ("wizard.png", WIZARD_SHA256, WIZARD_NOT_RETAKEN, WIZARD_RETAKEN),
            ("mode1.png", MODE1_SHA256, MODE1_NOT_RETAKEN, MODE1_RETAKEN)):
        assert not_retaken.startswith(image + " ") and retaken.startswith(image + " ")
        present = [s for s in (not_retaken, retaken) if s in shots]
        assert len(present) == 1, image
        same_bytes = hashlib.sha256((SHOTS / image).read_bytes()).hexdigest() == release_1_sha256
        assert (present[0] == not_retaken) is same_bytes, image
        i = lines.index(present[0])
        assert lines[i - 1] == "" and lines[i + 1] == ""
        assert after < shots.index(present[0]) < table


def test_app_gone_shows_in_the_step_message_line():
    js, html = _text(SCRIPT), _text(PAGE)
    helper = _block_after(js, "function api(method, path, body) {")
    assert helper.count("status: 0") == 1
    assert 'function () { return { ok: false, status: 0, data: { error: { type: "NetworkError", message: APP_GONE } } }; }' in helper
    gone = "r.status === 0"
    forget = _block_after(js, 'api("POST", "/api/setup/forget", {}).then(function (r) {')
    assert forget.index("if (r.ok) {") < forget.index('else if (%s) { say("keyMsg", APP_GONE); }' % gone)
    assert _screen(html, "2").count('id="keyMsg"') == 1
    run = _screen(html, "4")
    assert run.count('id="runMsg"') == 1 and run.index('<div id="runHarbor"') < run.index('id="runMsg"')
    for path, empty_texts in (("/api/fixture_texts", ["No fixture texts found"]),
                              ("/api/harbor/tasks", ["No tasks found in harbor/datasets"]),
                              ("/api/harbor/jobs", ["No saved jobs yet", "No saved jobs yet"])):
        answer = _block_after(js, 'api("GET", "%s").then(function (r) {' % path)
        assert answer.count('if (%s) { say("runMsg", APP_GONE); }' % gone) == 1, path
        for empty in set(empty_texts):
            assert js.count('"%s"' % empty) == answer.count('"%s"' % empty) == len(empty_texts), path
            assert answer.count('%s ? "" : "%s"' % (gone, empty)) == len(empty_texts), path


def test_setup_notes_are_shown_and_the_key_note_is_hidden_for_fake_judges_only(local_app):
    html, js = _text(PAGE), _text(SCRIPT)
    held_note = HELD_RATINGS if HELD_RATINGS in html else HELD_RATINGS_NO_PANEL
    for note_id, sentence in (("fakeRatingsNote", held_note), ("keyUse", KEY_NOT_USED),
                              ("severityPlaceholder", PLACEHOLDER), ("scorerEnvNote", SCORER_ENV)):
        assert html.count('id="%s"' % note_id) == 1, note_id
        assert html.count('<p class="muted" id="%s">%s</p>' % (note_id, sentence)) == 1, note_id
    assert [n for n in ("fakeRatingsNote", "severityPlaceholder", "scorerEnvNote") if n in js] == []
    assert js.count('"keyUse"') == 1
    assert 'byId("keyUse").hidden = !s.needs_key;' in _block_after(js, "function renderKey() {")
    providers = local_app("GET", "/api/state")["providers"]
    assert [k for k, v in providers.items() if not v["needs_key"]] == ["fake"]
    kinds = re.findall(r'<input type="radio" name="provider" value="([a-z_]+)">', _screen(html, "1"))
    assert sorted(kinds) == sorted(providers)
    for kind in sorted(k for k, v in providers.items() if v["base_url"] or not v["needs_key"]):
        setup = local_app("POST", "/api/setup/provider", {"kind": kind})["setup"]
        assert setup["needs_key"] is providers[kind]["needs_key"]
