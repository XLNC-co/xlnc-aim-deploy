# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the seat scorer panel. Run them with the command in ui/README.md (Tests), with
AIM_UI_SCORER_PYTHON set to a Python that has numpy. The suite has no browser: where a test reads the source of the
page script, what a browser shows is inferred from that source. The scorer runs in child processes."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import ast
import hashlib
import importlib.util
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aimui import labels, seats  # noqa: E402
from aimui.judges import OPEN_JUDGES  # noqa: E402
from aimui.server import MAX_BODY, App  # noqa: E402

TREE = ROOT.parent
SEATS_JS = ROOT / "static" / "seats.js"
APP_JS = ROOT / "static" / "app.js"
INDEX_HTML = ROOT / "static" / "index.html"
SEATS_PY = ROOT / "aimui" / "seats.py"
LABELS_PY = ROOT / "aimui" / "labels.py"
README = ROOT / "README.md"
REPLAY = TREE / "tests" / "seat_replay.json"
SCORER = os.environ.get(seats.SCORER_VARIABLE) or sys.executable
CHILD_ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY}
for _name in ("HOME", "TMPDIR"):
    if _name in os.environ:
        CHILD_ENV[_name] = os.environ[_name]
NO_NUMPY = ("import sys, runpy; sys.modules['numpy'] = None; sys.argv = ['score_order'] + sys.argv[1:]; "
            "runpy.run_module('aim.deploy.tools.score_order', run_name='__main__')")
TOKEN = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9.]+){2,}")
STORAGE_WORDS = ("localStorage", "sessionStorage", "document.cookie", "indexedDB", "innerHTML", "outerHTML",
                 "insertAdjacentHTML", "document.write", "eval(")

PLANNED = {
    "intro": "Score ratings you hold with the Cal-2027.01 seats. One level per order. Location and range only: no level claim.",
    "vs_wizard": "The wizard below can run mock demo reads or opt-in live BYOK reads. The seat scorer on this page is the repository's seat scorer, run on ratings you paste.",
    "python_hint": "The seat scorer needs a Python that has numpy. Set AIM_UI_SCORER_PYTHON to one, or start the app from one.",
    "not_started": "The seat scorer could not be started or returned no document. Nothing was scored. If AIM_UI_SCORER_PYTHON is set, check that it names a working Python.",
    "stub": "The wizard uses mock judges and a placeholder score, and nothing the wizard shows is a measurement. The seat scorer panel gives a location and a range from pasted ratings; read the limits first.",
    "readme_panel": "The seat scorer panel lists the Cal-2027.01 judges of each level with MCpk, rank and tags, and gives a location and a range for ratings you paste for one level. It runs the repository's seat scorer in a child process. The limits of those numbers and the meaning of each tag are in docs/CERTAINTY.md, sections \"Limits\" and \"Tags\".",
    "readme_intro": "This folder holds the local app for XLNC AIM Deploy. It runs on your own computer and answers only at 127.0.0.1. Its wizard can run mock demo reads with a placeholder score, or opt-in live BYOK reads that score with the Cal-2027.01 seats. A placeholder score is not a result and not a measurement. A separate panel, the seat scorer, gives a location and a range from ratings you paste, with the Cal-2027.01 seats; read the limits in docs/CERTAINTY.md first.",
    "readme_judges": "Mock demo mode offers only the three judges of the Oct 25 pack: mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash and deepseek-v4-1-flash-1017. Live mode lists the judges of L8 to L12 from the active pack. The seat scorer panel lists the Cal-2027.01 judges of each level from the published table.",
    "readme_numpy": "The seat scorer panel also needs numpy in some Python. If none is found the panel says so when the page loads, and scoring is off. The judge list and the mock wizard still work. To turn scoring on, start the app with AIM_UI_SCORER_PYTHON set to the path of a Python that has numpy.",
    "readme_no_key": "The seat scorer panel needs no key.",
    "readme_example": "An example of starting the app with a Python that has numpy, from the `ui` folder: `AIM_UI_SCORER_PYTHON=/path/to/python3 ./start.sh`. The path is made up; put the path of your own Python in its place.",
    "no_key": "No key is needed on this panel, and nothing leaves this computer.",
    "ready": "Scoring is ready.",
    "off": "Scoring is off: no Python with numpy was found. The judge list still works, and so does the mock wizard. To turn scoring on, stop the app and start it again with AIM_UI_SCORER_PYTHON set to the path of a Python that has numpy.",
    "table_head": "Judge | Rank | MCpk | MCpk SE | Tags | Seat | Not pickable from (UTC)",
    "looking": "Looking for a Python that can score on this computer.",
    "no_se": "No seat standard error, so ratings from it are refused.",
    "ratings_help": "One rating per line: the judge exactly as listed, a comma, then a whole number from 0 to 8. Ratings must already be in the categories the calibration used; the limits say why.",
    "score_button": "Score ratings",
    "score_passing": "Score the ratings that pass the check (3)",
    "left_out": "Note from this page: ratings left out: 2 of 5 (positions in what you entered: 2 and 5). The result is for the other 3 only.",
    "copy_note": "This copy holds the calibration records labeled in the result. This app cannot check whether a newer release exists.",
    "choose_level": "Choose a level to see the judges that can be scored.",
    "not_listed": "Your judge is not listed? Ratings from a judge with no seat cannot be scored here, because this release has no calibration for it. Scoring ratings you hold calls no judge.",
    "example_button": "Load an example order",
    "example_note": "These are example ratings that ship with the repository. They are not yours.",
    "result_controls": "Copy result | Save result | Read the limits",
    "limits_missing": "The limits are in docs/CERTAINTY.md, section \"Limits\". That file was not found in this copy.",
    "heading": "Seat scorer",
}
LABEL_KEYS = {
    "intro": "seat_intro", "vs_wizard": "seat_vs_wizard", "python_hint": "seat_python_hint", "stub": "stub",
    "no_key": "seat_no_key", "ready": "seat_ready", "off": "seat_off", "table_head": "seat_table_head",
    "looking": "seat_looking", "no_se": "seat_no_se", "ratings_help": "seat_ratings_help",
    "score_button": "seat_score_button", "copy_note": "seat_copy_note", "choose_level": "seat_choose_level",
    "not_listed": "seat_not_listed", "example_button": "seat_example_button", "example_note": "seat_example_note",
    "result_controls": "seat_result_controls", "limits_missing": "seat_limits_missing", "heading": "seat_heading",
}
TEMPLATE_KEYS = {"score_passing": "seat_score_passing", "left_out": "seat_left_out_note"}
EXAMPLE_FILL = {
    "score_passing": {"count": 3},
    "left_out": {"left": 2, "total": 5, "positions": "2 and 5", "kept": 3},
}
README_KEYS = ("readme_panel", "readme_intro", "readme_judges", "readme_numpy", "readme_no_key", "readme_example")
README_TABLE_LINE_SHA256 = (469, "e90b0b2b1a9d6e0ee3d2c33fcca01c6481c811c1162e5b7c9be7d2572509a827")
TABLE_NOTE_SHA256 = (543, "8e457f6fa6da24df1b8860ae7985344bb024c23a3d0822b6ca6ad176edb0972f")
START_LINE_SHA256 = (211, "f074467c70664340f8e8103ae52aea8210fb40dfc5445973d973b67e4dfb67a8")
LEAD_IDS = ("seatHeading", "seatNoKey", "seatStatus", "seatIntro", "seatVsWizard", "seatLimitsLead", "seatLevel")


def _load(name, path):
    """A module loaded by its path, registered before it runs."""
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


SEAT_DATA = _load("ui_test_seat_data", TREE / "aim" / "deploy" / "seat_data.py")
MESSAGES = _load("ui_test_messages", TREE / "aim" / "deploy" / "messages.py")
SEAT_CHECKS = _load("ui_test_seat_checks", TREE / "tests" / "seat_checks.py")


def _constant(path, name):
    """The literal value a module assigns to name, read without importing the module."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(name)


RESULT_KEYS = _constant(TREE / "aim" / "deploy" / "seat_scoring.py", "RESULT_KEYS")


def _replay():
    return json.loads(REPLAY.read_text(encoding="utf-8"))


def _pairs():
    return {p["name"]: p for p in _replay()["pairs"]}


def _command(program, args, stdin_bytes=b"", root=TREE):
    """(exit status, standard output) of the command run by the test."""
    out = subprocess.run([program, "-B", "-m", seats.COMMAND_MODULE] + list(args), input=stdin_bytes,
                         capture_output=True, cwd=str(root), env=dict(CHILD_ENV), timeout=120)
    return out.returncode, out.stdout


def _json_doc(raw):
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    return json.loads(raw)


def _core_doc(raw):
    doc = _json_doc(raw)
    if isinstance(doc, dict):
        doc = dict(doc)
        doc.pop("calibration_age", None)
    return doc


def _program(folder, name, body):
    """A stand-in program made by the test: a shell script with the given body."""
    path = Path(folder) / name
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


def _no_numpy_program(folder, name="no_numpy"):
    """A stand-in interpreter that runs the real command with numpy hidden, so it exits 5."""
    return _program(folder, name, "shift 3\nexec '%s' -B -c \"%s\" \"$@\"" % (sys.executable, NO_NUMPY))


def _block(src, start):
    """The text from the first brace at or after start to its matching brace."""
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError("brace")


def _function(src, name):
    return _block(src, src.index("function %s(" % name))


def _first_statement(body):
    return body[1:].strip().split("\n")[0].strip()


def _fill(template, values):
    return re.sub(r"\{(\w+)\}", lambda m: str(values[m.group(1)]), template)


def _close(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) <= 1e-9
    if isinstance(a, dict):
        return isinstance(b, dict) and sorted(a) == sorted(b) and all(_close(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
    return a == b and type(a) is type(b)


def _page_lines(doc):
    """The lines the page script's line builder makes for a document, built from the same labels."""
    if doc["scored"] is True:
        return [labels.LABELS["seat_warning_prefix"] + w["text"] for w in doc["warnings"]] + doc["block_lines"]
    return [doc["refusal"]["message"], labels.LABELS["seat_remedy_prefix"] + doc["refusal"]["remedy"]]


def _page_order(schema, level, ratings_text):
    """The order the page script builds from the text area: split at the last comma, digits only become a number."""
    ratings = []
    for row in ratings_text.split("\n"):
        if row == "":
            continue
        identity, _, rest = row.rpartition(",")
        if "," not in row:
            identity, rest = row, ""
        ratings.append({"identity": identity, "category": int(rest) if re.fullmatch(r"[0-9]+", rest) else rest})
    return json.dumps({"schema": schema, "level": level, "ratings": ratings}, separators=(",", ":")).encode("utf-8")


def _ui_files():
    out = []
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT).parts
        if not path.is_file() or rel[0] in ("scratch", "severity_table", ".venv"):
            continue
        out.append(path)
    return out


class CountingPipe(seats.SeatPipe):
    """The real pipe, counting the children it starts."""

    def __init__(self, environ=None):
        super().__init__(environ)
        self.runs = []

    def run_child(self, program, args, stdin_bytes):
        self.runs.append((program, tuple(args)))
        return super().run_child(program, args, stdin_bytes)


class SpyKeys:
    """A key holder that records every name asked of it. Only secrets answers, as the log line needs."""

    def __init__(self):
        self.asked = []

    def __getattr__(self, name):
        self.asked.append(name)
        if name == "secrets":
            return lambda: []
        raise AttributeError(name)


class Base(test_stub.Base):
    def scratch(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        return folder

    def root_at(self, folder):
        old = seats.REPO_ROOT
        seats.REPO_ROOT = Path(folder)
        self.addCleanup(setattr, seats, "REPO_ROOT", old)

    def scored(self, raw):
        doc = json.loads(raw.decode("utf-8"))
        if doc.get("scored") is not True:
            refusal = doc.get("refusal") or {}
            self.fail("%s %s" % (refusal.get("kind"), refusal.get("code")))
        return doc

    def listing(self, lv, level_text):
        st, hd, body = lv.req("GET", "/api/seats?level=" + level_text)
        self.assertEqual(st, 200)
        return json.loads(body.decode("utf-8"))


class TestSeatPanel(Base):
    def test_panel_is_above_the_wizard_and_needs_no_key(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        start = html.index('<section id="seatPanel"')
        end = html.index("</section>", start)
        self.assertLess(end, html.index('<ol id="steps"'))
        self.assertLess(end, html.index('class="screen"'))
        self.assertEqual(html.count('<section id="seatPanel"'), 1)
        panel = html[start:end]
        self.assertTrue(panel.split(">", 1)[1].lstrip().startswith('<h2 id="seatHeading" data-label="seat_heading">'))
        places = [panel.index('id="%s"' % name) for name in LEAD_IDS]
        self.assertEqual(places, sorted(places))
        lead = re.search(r'<button id="seatLimitsLead"[^>]*>', panel).group(0)
        self.assertNotIn("disabled", lead)
        self.assertLess(panel.index('id="seatLimitsLead"'), panel.index('id="seatResult"'))
        self.assertIn('<p id="seatNoKey" data-label="seat_no_key"></p>', panel)
        self.assertEqual(labels.LABELS["seat_no_key"], PLANNED["no_key"])
        self.assertEqual(labels.LABELS["seat_heading"], PLANNED["heading"])
        src = SEATS_JS.read_text(encoding="utf-8")
        self.assertIn('byId("seatLimitsLead").textContent = parts(P.labels.seat_result_controls)[2];', src)
        pipe = CountingPipe(environ={"AIM_PACKS_DIR": _AIM_PACKS_EMPTY})
        lv = self.live(App(environ={}, seat_pipe=pipe))
        st, cfg = lv.j("GET", "/api/config")
        self.assertFalse(cfg["key"]["key_present"])
        doc = self.listing(lv, "10")
        self.assertIn("seats", doc)
        st, hd, body = lv.req("GET", "/api/seats/example?level=10")
        self.assertEqual(st, 200)
        st, hd, body = lv.req("GET", "/api/seats/limits")
        self.assertIn(st, (200, 404))

    def test_status_shows_at_load_with_no_numpy(self):
        folder = self.scratch()
        stand_in = _no_numpy_program(folder)
        pipe = CountingPipe(environ={seats.SCORER_VARIABLE: stand_in, "PATH": "/usr/bin:/bin"})
        lv = self.live(App(environ={}, seat_pipe=pipe))
        st, status = lv.j("GET", "/api/seats/status")
        self.assertEqual((st, status), (200, {"scoring_ready": False}))
        self.assertEqual([p for p, _ in pipe.runs], [stand_in])
        st, status = lv.j("GET", "/api/seats/status")
        self.assertEqual((st, status, len(pipe.runs)), (200, {"scoring_ready": False}, 1))
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(cfg["labels"]["seat_off"], PLANNED["off"])
        self.assertEqual(cfg["labels"]["seat_looking"], PLANNED["looking"])
        self.assertIn("seats", self.listing(lv, "9"))
        self.assertEqual([p for p, a in pipe.runs if a[0] == "--list-level"], [sys.executable])
        st, body = lv.j("GET", "/api/seats/limits")
        if st == 404:
            self.assertEqual(body, {"message": PLANNED["limits_missing"]})
        else:
            self.assertEqual(st, 200)
            self.assertIsInstance(body["lines"], list)
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('<button id="seatScore" type="button" data-label="seat_score_button" disabled></button>', html)
        src = SEATS_JS.read_text(encoding="utf-8")
        self.assertEqual(src.count(".disabled = false"), 1)
        branch = _block(src, src.index("if (st.status === 200 && st.data && st.data.scoring_ready === true)"))
        self.assertIn('byId("seatScore").disabled = false;', branch)
        self.assertIn("P.ready = true;", branch)
        self.assertEqual(src.count("P.ready = true"), 1)
        for route, name in (("/api/seats/check", "checkRatings"), ("/api/seats/score", "scoreText")):
            self.assertEqual(src.count('"%s"' % route), 1)
            body = _function(src, name)
            self.assertIn('"%s"' % route, body)
            self.assertEqual(_first_statement(body), "if (!P.ready) { return; }")
        for text in (PLANNED["off"], PLANNED["readme_numpy"]):
            self.assertNotIn("check", text.lower())
        missing = str(Path(folder) / "missing_python")
        pipe = CountingPipe(environ={seats.SCORER_VARIABLE: missing})
        order = (TREE / "data" / "seat_orders" / "order_l10.json").read_bytes()
        self.assertEqual(pipe.score(order)[0], 503)
        self.assertEqual(pipe.status(), {"scoring_ready": False})
        self.assertEqual([p for p, _ in pipe.runs], [missing, missing])

    def test_panel_scoring_opens_no_socket(self):
        calls = []
        orig_connect = socket.socket.connect
        orig_connect_ex = socket.socket.connect_ex

        def spy(self_, *a, **k):
            calls.append(a)
            raise OSError("blocked in test")

        order = (TREE / "data" / "seat_orders" / "order_l10.json").read_bytes()
        socket.socket.connect = spy
        socket.socket.connect_ex = spy
        try:
            pipe = seats.SeatPipe()
            listed = pipe.list_level("10")
            checked = pipe.check(order)
            scored = pipe.score(order)
        finally:
            socket.socket.connect = orig_connect
            socket.socket.connect_ex = orig_connect_ex
        self.assertEqual(calls, [])
        self.assertEqual((listed[0], checked[0], scored[0]), (200, 200, 200))
        self.assertIn("seats", json.loads(listed[1].decode("utf-8")))
        self.assertIn("would_be_refused", json.loads(checked[1].decode("utf-8")))
        self.scored(scored[1])

    def test_panel_never_reads_key_holder(self):
        keys = SpyKeys()
        lv = self.live(App(keyholder=keys, environ={}))
        order = (TREE / "data" / "seat_orders" / "order_l11.json").read_bytes()
        self.listing(lv, "11")
        self.assertEqual(lv.req("GET", "/api/seats/example?level=11")[0], 200)
        self.assertIn(lv.req("GET", "/api/seats/limits")[0], (200, 404))
        self.assertEqual(lv.req("GET", "/api/seats/status")[0], 200)
        self.assertEqual(lv.req("POST", "/api/seats/check", raw=order)[0], 200)
        st, hd, body = lv.req("POST", "/api/seats/score", raw=order)
        self.assertEqual(st, 200)
        self.scored(body)
        self.assertEqual([name for name in keys.asked if name != "secrets"], [])
        self.assertIn("secrets", keys.asked)

    def test_saved_result_equals_the_scorer_document(self):
        lv = self.live(App(environ={}))
        for name in ("order_l10.json", "order_l12.json"):
            order = (TREE / "data" / "seat_orders" / name).read_bytes()
            st, hd, body = lv.req("POST", "/api/seats/score", raw=order)
            self.assertEqual(st, 200)
            self.scored(body)
            self.assertEqual(_core_doc(body), _core_doc(_command(SCORER, ["--order", "-"], order)[1]))
            self.assertIn("calibration_age", _json_doc(body))
        helper = _function(APP_JS.read_text(encoding="utf-8"), "call")
        self.assertIn("return resp.text().then(function (text) {", helper)
        self.assertIn("return { status: resp.status, data: data, text: text };", helper)
        src = SEATS_JS.read_text(encoding="utf-8")
        self.assertEqual(src.count("P.saved = "), 1)
        self.assertIn("P.saved = suppliedResult(res.text);", _function(src, "showDocument"))
        self.assertIn("new Blob([P.saved], ", _function(src, "saveResult"))
        self.assertIn("navigator.clipboard.writeText(P.saved);", _function(src, "copyResult"))
        controls = _function(src, "resultControls")
        self.assertIn("[[names[0], copyResult], [names[1], saveResult], [names[2], ", controls)
        self.assertEqual(PLANNED["result_controls"].split(" | "), parts(labels.LABELS["seat_result_controls"]))

    def test_example_order_scores_in_two_clicks(self):
        lv = self.live(App(environ={}))
        for level_text in seats.LEVEL_TEXTS:
            listed = self.listing(lv, level_text)
            st, hd, body = lv.req("GET", "/api/seats/example?level=" + level_text)
            self.assertEqual(st, 200)
            shipped = [p for p in sorted((TREE / "data" / "seat_orders").glob("*.json"))
                       if json.loads(p.read_text(encoding="utf-8"))["level"] == int(level_text)]
            self.assertEqual(len(shipped), 1)
            self.assertEqual(body, shipped[0].read_bytes())
            example = json.loads(body.decode("utf-8"))
            text = "\n".join("%s,%s" % (r["identity"], r["category"]) for r in example["ratings"])
            order = _page_order(listed["order_schema"], int(level_text), text)
            st, hd, checked = lv.req("POST", "/api/seats/check", raw=order)
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(checked.decode("utf-8"))["n_failing"], 0)
            st, hd, scored = lv.req("POST", "/api/seats/score", raw=order)
            self.assertEqual(st, 200)
            doc = self.scored(scored)
            direct = self.scored(_command(SCORER, ["--order", "-"], body)[1])
            self.assertEqual(doc["block_lines"], direct["block_lines"])
        src = SEATS_JS.read_text(encoding="utf-8")
        self.assertIn('byId("seatExample").addEventListener("click", loadExample);', src)
        self.assertIn('byId("seatScore").addEventListener("click", checkRatings);', src)
        self.assertIn('if (doc.n_failing === 0) { scoreText(text, null); return; }', _function(src, "checkRatings"))
        self.assertIn('return r.identity + "," + r.category;', _function(src, "loadExample"))
        self.assertIn('var cut = row.lastIndexOf(",");', _function(src, "readRatings"))
        reading = _function(src, "readRatings")
        self.assertIn('byId("seatRatings").value.split("\\n").forEach(function (row) {', reading)
        self.assertIn('if (row === "") { return; }', reading)
        self.assertIn("var identity = cut < 0 ? row : row.slice(0, cut);", reading)
        self.assertIn('var rest = cut < 0 ? "" : row.slice(cut + 1);', reading)
        self.assertIn("out.push({ identity: identity, category: ", reading)
        self.assertNotIn("trim(", src)
        self.assertNotIn("replace(/", reading)

    def test_new_scripts_use_no_storage_and_no_inner_html(self):
        for path in (SEATS_JS, APP_JS):
            text = path.read_text(encoding="utf-8")
            for word in STORAGE_WORDS:
                self.assertNotIn(word, text, path.name)
        src = SEATS_JS.read_text(encoding="utf-8")
        self.assertNotIn("fetch(", src)
        self.assertIn("var call = window.aimCall;", src)
        self.assertGreater(src.count(".textContent"), 0)

    def test_new_scripts_read_no_clock(self):
        self.assertNotIn("Date", SEATS_JS.read_text(encoding="utf-8"))
        self.assertNotIn("performance.now", SEATS_JS.read_text(encoding="utf-8"))
        tree = ast.parse(SEATS_PY.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        imported = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        for word in ("datetime", "time", "date"):
            self.assertNotIn(word, names | imported)
        for word in ("now", "today", "utcnow", "monotonic", "perf_counter"):
            self.assertNotIn(word, attrs)
        access_js = (ROOT / "static" / "access.js").read_text(encoding="utf-8")
        self.assertNotIn("Date", access_js)
        self.assertNotIn("performance.now", access_js)
        tree = ast.parse((ROOT / "aimui" / "access.py").read_text(encoding="utf-8"))
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        for word in ("now", "today", "utcnow", "monotonic", "perf_counter", "time"):
            self.assertNotIn(word, attrs)
        self.assertEqual([n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                          and isinstance(n.value, ast.Name) and n.value.id == "datetime"], ["fromisoformat"])

    def test_check_route_returns_the_check_document_unchanged(self):
        pairs = _pairs()
        lv = self.live(App(environ={}))
        bodies = [(TREE / "data" / "seat_orders" / "order_l10.json").read_bytes()]
        bodies += [pairs[name]["order_text"].encode("utf-8") for name in ("category_9", "identity_unknown", "not_json")]
        for i, order in enumerate(bodies):
            st, hd, body = lv.req("POST", "/api/seats/check", raw=order)
            self.assertEqual(st, 200)
            self.assertEqual(_core_doc(body), _core_doc(_command(sys.executable, ["--dry-run", "--order", "-"], order)[1]))
            self.assertIn("calibration_age", _json_doc(body))
            doc = json.loads(body.decode("utf-8"))
            if i < 3:
                self.assertIn("would_be_refused", doc)
                self.assertNotIn("scored", doc)
            else:
                self.assertIs(doc["scored"], False)
                self.assertIsInstance(doc["refusal"], dict)
                self.assertNotIn("would_be_refused", doc)
        self.assertEqual(json.loads(bodies[0].decode("utf-8"))["level"], 10)
        folder = self.scratch()
        pipe = seats.SeatPipe(environ={"AIM_PACKS_DIR": _AIM_PACKS_EMPTY})
        pipe.executable = _program(folder, "not_a_document", "printf '[]'")
        lv = self.live(App(environ={}, seat_pipe=pipe))
        st, err = lv.j("POST", "/api/seats/check", raw=bodies[0])
        self.assertEqual(st, 503)
        self.assertEqual(err["error"]["code"], seats.NOT_STARTED)
        self.assertEqual(err["error"]["message"], PLANNED["not_started"])

    def test_page_never_drops_a_rating_without_the_note(self):
        pairs = _pairs()
        lv = self.live(App(environ={}))
        order = pairs["category_9"]["order_text"].encode("utf-8")
        st, hd, body = lv.req("POST", "/api/seats/check", raw=order)
        doc = json.loads(body.decode("utf-8"))
        self.assertEqual((st, doc["n_failing"], doc["n_passing"]), (200, 1, 2))
        left = [e["position"] for e in doc["ratings"] if e["passes_checks"] is not True]
        note = _fill(labels.LABELS["seat_left_out_note"], {"left": doc["n_failing"], "total": doc["n_ratings"],
                                                           "positions": left[0], "kept": doc["n_passing"]})
        self.assertTrue(note.startswith(PLANNED["left_out"].split(" 2 of 5 ")[0] + " 1 of 3 "))
        src = SEATS_JS.read_text(encoding="utf-8")
        check = _function(src, "showCheck")
        self.assertIn("if (entry.passes_checks === true) { kept.push(ratings[entry.position - 1]); }"
                      " else { left.push(entry.position); }", check)
        self.assertIn("var note = fill(L.seat_left_out_note, ", check)
        self.assertIn("scoreText(orderText(kept, level, schema), note);", check)
        self.assertEqual(src.count("scoreText("), 3)
        self.assertEqual(src.count("orderText(kept, level, schema)"), 1)
        self.assertIn("function showCheck(doc, ratings, level, schema) {", src)
        self.assertEqual(_function(src, "orderText"),
                         "{\n    return JSON.stringify({ schema: schema, level: level, ratings: ratings });\n  }")
        self.assertIn("function orderText(ratings, level, schema) {", src)
        self.assertNotIn("P.level", check)
        self.assertNotIn("P.schema", check)
        checking = _function(src, "checkRatings")
        guard = "if (P.schema === null) { if (P.level === null) { line(root, P.labels.seat_choose_level); } return; }"
        self.assertIn(guard, checking)
        kept_state = "var level = P.level, schema = P.schema;"
        self.assertLess(checking.index(guard), checking.index(kept_state))
        self.assertLess(checking.index(kept_state), checking.index('call("POST", "/api/seats/check", text)'))
        self.assertIn("var text = orderText(ratings, level, schema);", checking)
        self.assertIn("showCheck(doc, ratings, level, schema);", checking)
        self.assertEqual(src.count("orderText("), 3)
        self.assertEqual(src.count("P.labels.seat_choose_level"), 2)
        loading = _function(src, "loadLevel")
        refused = _block(loading, loading.index("if (doc.scored === false) {"))
        self.assertIn("documentLines(doc).forEach(function (text) { line(msg, text); });", refused)
        self.assertTrue(refused.rstrip("}").rstrip().endswith("return;"))
        self.assertLess(loading.index("if (doc.scored === false) {"), loading.index("P.schema = doc.order_schema;"))
        self.assertEqual(src.count('byId("seatListMsg")'), 1)
        self.assertIn("if (note) { line(root, note); }", _function(src, "showDocument"))
        shown = _function(src, "showDocument")
        self.assertLess(shown.index("if (note) { line(root, note); }"), shown.index("documentLines(doc)"))
        checked = _function(src, "checkRatings")
        self.assertIn("scoreText(text, null);", checked)
        self.assertLess(checked.index("if (doc.n_failing === 0)"), checked.index("scoreText(text, null);"))

    def test_prefix_literals_equal_the_base_constants(self):
        self.assertEqual(labels.WARNING_PREFIX, MESSAGES.WARNING_PREFIX)
        self.assertEqual(labels.REMEDY_PREFIX, MESSAGES.REMEDY_PREFIX)
        self.assertEqual(labels.LABELS["seat_warning_prefix"], MESSAGES.WARNING_PREFIX)
        self.assertEqual(labels.LABELS["seat_remedy_prefix"], MESSAGES.REMEDY_PREFIX)
        src = LABELS_PY.read_text(encoding="utf-8")
        self.assertEqual(src.count(json.dumps(MESSAGES.WARNING_PREFIX)), 1)
        self.assertEqual(src.count(json.dumps(MESSAGES.REMEDY_PREFIX)), 1)
        for message_id, template in MESSAGES.MESSAGES.items():
            for piece in re.split(r"\{\w+\}", template):
                if len(piece) > 20:
                    self.assertNotIn(piece, src, message_id)

    def test_warning_and_remedy_lines_use_the_two_prefixes(self):
        pairs = _pairs()
        lv = self.live(App(environ={}))
        st, hd, body = lv.req("POST", "/api/seats/score", raw=pairs["cutoff_judge_l12"]["order_text"].encode("utf-8"))
        doc = self.scored(body)
        self.assertEqual(len(doc["warnings"]), 1)
        lines = _page_lines(doc)
        self.assertEqual(lines[0], MESSAGES.WARNING_PREFIX + doc["warnings"][0]["text"])
        self.assertEqual(lines[1:], doc["block_lines"])
        st, hd, body = lv.req("POST", "/api/seats/score", raw=pairs["category_9"]["order_text"].encode("utf-8"))
        doc = json.loads(body.decode("utf-8"))
        self.assertEqual((st, doc["scored"]), (200, False))
        self.assertEqual(_page_lines(doc), [doc["refusal"]["message"], MESSAGES.REMEDY_PREFIX + doc["refusal"]["remedy"]])
        src = SEATS_JS.read_text(encoding="utf-8")
        builder = _function(src, "documentLines")
        self.assertIn("return L.seat_warning_prefix + w.text;", builder)
        self.assertIn(".concat(doc.block_lines);", builder)
        self.assertIn("return [doc.refusal.message, L.seat_remedy_prefix + doc.refusal.remedy];", builder)
        self.assertEqual(src.count("L.seat_remedy_prefix + "), 3)

    def test_inline_limits_equal_the_certainty_document(self):
        folder = self.scratch()
        (Path(folder) / "docs").mkdir()
        lines = ["# " + PLANNED["heading"], "", seats.LIMITS_HEADING, "", PLANNED["ratings_help"], "",
                 PLANNED["copy_note"], "", "## " + PLANNED["heading"], "", PLANNED["example_note"], ""]
        (Path(folder).joinpath(*seats.LIMITS_FILE)).write_text("\n".join(lines), encoding="utf-8")
        roots = [Path(folder)]
        if TREE.joinpath(*seats.LIMITS_FILE).is_file():
            roots.append(TREE)
        for root in roots:
            self.root_at(root)
            text = root.joinpath(*seats.LIMITS_FILE).read_text(encoding="utf-8").split("\n")
            begin = text.index(seats.LIMITS_HEADING) + 1
            end = next((i for i in range(begin, len(text)) if text[i].startswith("#")), len(text))
            lv = self.live(App(environ={}))
            st, body = lv.j("GET", "/api/seats/limits")
            self.assertEqual((st, body), (200, {"lines": text[begin:end]}))
        self.root_at(Path(folder))
        st, body = self.live(App(environ={})).j("GET", "/api/seats/limits")
        self.assertEqual(body["lines"], ["", PLANNED["ratings_help"], "", PLANNED["copy_note"], ""])

    def test_limits_route_says_so_when_the_file_is_missing(self):
        folder = self.scratch()
        self.root_at(folder)
        lv = self.live(App(environ={}))
        st, body = lv.j("GET", "/api/seats/limits")
        self.assertEqual((st, body), (404, {"message": PLANNED["limits_missing"]}))
        (Path(folder) / "docs").mkdir()
        Path(folder).joinpath(*seats.LIMITS_FILE).write_text("# " + PLANNED["heading"] + "\n", encoding="utf-8")
        st, body = lv.j("GET", "/api/seats/limits")
        self.assertEqual((st, body), (404, {"message": PLANNED["limits_missing"]}))
        src = SEATS_JS.read_text(encoding="utf-8")
        shown = _function(src, "showLimits")
        self.assertIn("} else if (res.status === 404) {", shown)
        self.assertIn("line(box, P.labels.seat_limits_missing);", shown)

    def test_readme_start_line_names_a_panel_that_exists(self):
        length, digest = START_LINE_SHA256
        data = (TREE / "README.md").read_bytes()
        hits = [i for i in range(0, len(data) - length + 1) if hashlib.sha256(data[i:i + length]).hexdigest() == digest]
        self.assertEqual(len(hits), 1)
        self.assertTrue((ROOT / "start.sh").is_file())
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertEqual(html.count('<section id="seatPanel" aria-labelledby="seatHeading">'), 1)
        self.assertIn('<script src="seats.js"></script>', html)
        self.assertIn("seat scorer panel", data[hits[0]:hits[0] + length].decode("utf-8"))
        self.assertEqual(self.live().req("GET", "/seats.js")[0], 200)

    def test_panel_needs_no_key(self):
        lv = self.live(App(environ={}))
        order = (TREE / "data" / "seat_orders" / "order_l9.json").read_bytes()
        self.assertIn("seats", self.listing(lv, "9"))
        self.assertEqual(lv.req("POST", "/api/seats/check", raw=order)[0], 200)
        st, hd, body = lv.req("POST", "/api/seats/score", raw=order)
        self.assertEqual(st, 200)
        self.scored(body)
        st, cfg = lv.j("GET", "/api/config")
        self.assertFalse(cfg["key"]["key_present"])
        st, err = lv.j("POST", "/api/run", test_stub.good_run())
        self.assertEqual(err["error"]["code"], "NO_KEY")
        release_1_name = _constant(TREE / "aim" / "deploy" / "judge_access.py", "RELEASE_1_KEY_NAME")
        made_up = {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C", "OTHER_NAME": "placeholder_text",
                   "AIM_EXAMPLE_API_KEY": "placeholder_env_text", release_1_name: "placeholder_env_text"}
        self.assertEqual(seats.child_environment(made_up), {"PATH": "/usr/bin:/bin", "HOME": "/nonexistent",
                                                            "LANG": "C", "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(seats.CHILD_ENV_NAMES, ("PATH", "LANG", "LC_ALL", "TMPDIR", "HOME", "SYSTEMROOT", "AIM_PACKS_DIR"))
        self.assertEqual(seats.TIMEOUT_SECONDS, 30)
        seen = []
        orig_run = seats.subprocess.run

        def stand_in_run(cmd, **kw):
            seen.append(kw)
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

        seats.subprocess.run = stand_in_run
        try:
            got = seats.SeatPipe(environ=made_up).run_child(sys.executable, ["--list-level", "10"], b"")
        finally:
            seats.subprocess.run = orig_run
        self.assertIsNone(got)
        self.assertEqual([kw.get("timeout") for kw in seen], [seats.TIMEOUT_SECONDS])
        self.assertEqual(seen[0]["env"], seats.child_environment(made_up))
        pipe = CountingPipe(environ={"AIM_PACKS_DIR": _AIM_PACKS_EMPTY})
        lv = self.live(App(environ={}, seat_pipe=pipe))
        self.assertEqual(MAX_BODY, 200000)
        for path in ("/api/seats/score", "/api/seats/check"):
            st, body = lv.j("POST", path, raw=b"{}", headers={"Content-Length": str(MAX_BODY + 1)})
            self.assertEqual((st, body["error"]["code"]), (400, "BAD_REQUEST"), path)
        self.assertEqual(pipe.runs, [])

    def test_panel_routes_refuse_a_foreign_host_and_origin(self):
        pipe = CountingPipe()
        lv = self.live(App(environ={}, seat_pipe=pipe))
        for path in ("/api/seats?level=10", "/api/seats/status", "/api/seats/example?level=10", "/api/seats/limits"):
            st, body = lv.j("GET", path, headers={"Host": "evil.example"})
            self.assertEqual((st, body["error"]["code"]), (403, "FORBIDDEN"), path)
        order = (TREE / "data" / "seat_orders" / "order_l10.json").read_bytes()
        for path in ("/api/seats/score", "/api/seats/check"):
            st, body = lv.j("POST", path, raw=order, headers={"Origin": "http://evil.example"})
            self.assertEqual((st, body["error"]["code"]), (403, "FORBIDDEN"), path)
            st, body = lv.j("POST", path, raw=order, headers={"Host": "evil.example"})
            self.assertEqual((st, body["error"]["code"]), (403, "FORBIDDEN"), path)
        self.assertEqual(pipe.runs, [])

    def test_no_second_order_is_offered_when_no_rating_passes(self):
        pairs = _pairs()
        lv = self.live(App(environ={}))
        st, hd, body = lv.req("POST", "/api/seats/check", raw=pairs["identity_unknown"]["order_text"].encode("utf-8"))
        doc = json.loads(body.decode("utf-8"))
        self.assertEqual((st, doc["n_passing"]), (200, 0))
        self.assertGreater(doc["n_failing"], 0)
        src = SEATS_JS.read_text(encoding="utf-8")
        self.assertEqual(src.count("L.seat_score_passing"), 1)
        check = _function(src, "showCheck")
        gate = _block(check, check.index("if (doc.n_passing > 0) {"))
        self.assertIn("fill(L.seat_score_passing, { count: doc.n_passing })", gate)
        self.assertIn("if (kept.length === 0) { return; }", gate)
        self.assertLess(gate.index("if (kept.length === 0) { return; }"), gate.index("scoreText(orderText(kept, level, schema), note);"))

    def test_panel_sentences_equal_the_planned_text(self):
        for key, label in LABEL_KEYS.items():
            self.assertEqual(labels.LABELS[label], PLANNED[key], key)
        self.assertEqual(labels.REFUSALS[seats.NOT_STARTED], PLANNED["not_started"])
        for key, label in TEMPLATE_KEYS.items():
            self.assertEqual(_fill(labels.LABELS[label], EXAMPLE_FILL[key]), PLANNED[key], key)
        self.assertEqual(_fill(labels.LABELS["seat_score_passing"], {"count": 7}),
                         PLANNED["score_passing"].replace("(3)", "(7)"))
        src = LABELS_PY.read_text(encoding="utf-8")
        for key in list(LABEL_KEYS) + ["not_started"]:
            self.assertIn(json.dumps(PLANNED[key]), src, key)
        readme = README.read_text(encoding="utf-8").split("\n")
        for key in README_KEYS:
            self.assertEqual(readme.count(PLANNED[key]), 1, key)
        length, digest = README_TABLE_LINE_SHA256
        found = [line for line in readme if (len(line.encode("utf-8")), hashlib.sha256(line.encode("utf-8")).hexdigest())
                 == (length, digest)]
        self.assertEqual(len(found), 1)
        named = re.findall(r"`([A-Z_]+)=/path/to/python3 \./start\.sh`", PLANNED["readme_example"])
        self.assertEqual(named, [seats.SCORER_VARIABLE])
        self.assertIn("environ.get(SCORER_VARIABLE)", SEATS_PY.read_text(encoding="utf-8"))
        html = INDEX_HTML.read_text(encoding="utf-8")
        for label in ("seat_heading", "seat_no_key", "seat_intro", "seat_vs_wizard", "seat_choose_level",
                      "seat_not_listed", "seat_ratings_help", "seat_example_button", "seat_example_note",
                      "seat_score_button", "stub"):
            self.assertEqual(html.count('data-label="%s"' % label), 1, label)
        js = SEATS_JS.read_text(encoding="utf-8")
        for label in ("seat_looking", "seat_ready", "seat_off", "seat_table_head", "seat_no_se", "seat_copy_note",
                      "seat_result_controls", "seat_limits_missing", "seat_python_hint", "seat_left_out_note",
                      "seat_score_passing", "seat_warning_prefix", "seat_remedy_prefix"):
            self.assertIn("." + label, js, label)

    def test_list_each_level_counts(self):
        data = SEAT_DATA.load_seat_data()
        lv = self.live(App(environ={}))
        total, identities, scored = 0, set(), 0
        for level_text in seats.LEVEL_TEXTS:
            doc = self.listing(lv, level_text)
            mine = sorted(s.identity for s in data.seats.values() if s.level == int(level_text))
            self.assertEqual(sorted(s["identity"] for s in doc["seats"]), mine, level_text)
            self.assertEqual(doc["level"], int(level_text))
            total += len(doc["seats"])
            identities.update(s["identity"] for s in doc["seats"])
            scored += sum(1 for s in doc["seats"] if s["seat_scoring"] == "SCORED")
            self.assertEqual(doc["mcpk_note"], data.mcpk_note)
            for sentence in SEAT_CHECKS.mcpk_sentences(data):
                self.assertIn(sentence.rstrip("."), doc["mcpk_note"])
            self.assertIsInstance(doc["tag_glosses"], dict)
            self.assertTrue(all(tag in doc["tag_glosses"] for s in doc["seats"] for tag in s["tags"]), level_text)
        self.assertEqual((total, len(identities), scored), (90, 22, 87))
        src = SEATS_JS.read_text(encoding="utf-8")
        table = _function(src, "drawTable")
        self.assertIn('seat.not_pickable_after_utc === null ? "" : seat.not_pickable_after_utc].forEach(', table)
        self.assertIn('byId("seatMcpkNote").textContent = doc.mcpk_note;', table)
        self.assertIn("seat.tags.forEach(function (tag) { used[tag] = true; });", table)
        self.assertIn("Object.keys(doc.tag_glosses).sort().forEach(function (tag) {", table)
        self.assertIn('if (used[tag]) { glosses.appendChild(make("li", doc.tag_glosses[tag])); }', table)
        self.assertEqual(src.count("doc.mcpk_note"), 1)
        self.assertEqual(src.count("seat.not_pickable_after_utc"), 2)
        self.assertEqual(parts(labels.LABELS["seat_table_head"])[-1], parts(PLANNED["table_head"])[-1])
        self.assertEqual(len(parts(PLANNED["table_head"])), 7)

    def test_ui_route_returns_the_command_output_unchanged(self):
        pairs = _pairs()
        lv = self.live(App(environ={}))
        orders = [p.read_bytes() for p in sorted((TREE / "data" / "seat_orders").glob("*.json"))]
        self.assertEqual(len(orders), 5)
        orders += [pairs[name]["order_text"].encode("utf-8") for name in ("category_9", "identity_unknown", "not_json")]
        for order in orders:
            st, hd, body = lv.req("POST", "/api/seats/score", raw=order)
            self.assertEqual(st, 200)
            self.assertEqual(hd["content-type"], "application/json")
            self.assertEqual(_core_doc(body), _core_doc(_command(SCORER, ["--order", "-"], order)[1]))
            self.assertIn("calibration_age", _json_doc(body))
            doc = json.loads(body.decode("utf-8"))
            if doc["scored"] is not True:
                self.assertNotEqual(doc["refusal"]["kind"], seats.ENVIRONMENT_KIND)
        for level_text in seats.LEVEL_TEXTS:
            st, hd, body = lv.req("GET", "/api/seats?level=" + level_text)
            self.assertEqual(_core_doc(body), _core_doc(_command(sys.executable, ["--list-level", level_text])[1]))
            self.assertIn("calibration_age", _json_doc(body))

    def test_replay_pairs_through_the_route(self):
        replay = _replay()
        self.assertEqual(replay["table_sha256"], SEAT_DATA.TABLE_SHA256)
        self.assertEqual(replay["step_values_sha256"], SEAT_DATA.STEP_FILE_SHA256)
        self.assertEqual(replay["calibration_version"], SEAT_DATA.load_seat_data().calibration_version)
        lv = self.live(App(environ={}))
        names = []
        for pair in replay["pairs"]:
            st, hd, body = lv.req("POST", "/api/seats/score", raw=pair["order_text"].encode("utf-8"))
            self.assertEqual(st, 200, pair["name"])
            got = json.loads(body.decode("utf-8"))
            want = pair["result"]
            self.assertEqual(sorted(k for k in got if k != "calibration_age"), sorted(RESULT_KEYS), pair["name"])
            self.assertIn("calibration_age", got)
            self.assertEqual(sorted(want), sorted(RESULT_KEYS), pair["name"])
            for key in ("block_lines", "refusal", "warnings"):
                self.assertEqual(got[key], want[key], (pair["name"], key))
            for key in RESULT_KEYS:
                self.assertTrue(_close(got[key], want[key]), (pair["name"], key))
            names.append(pair["name"])
        self.assertEqual(len(names), 26)
        self.assertIn("repeated_level_key", names)
        self.assertIn("not_json", names)

    def test_repeated_key_is_refused_on_every_route(self):
        pair = _pairs()["repeated_level_key"]
        order = pair["order_text"].encode("utf-8")
        code = pair["result"]["refusal"]["code"]
        lv = self.live(App(environ={}))
        for route in ("/api/seats/score", "/api/seats/check"):
            st, hd, body = lv.req("POST", route, raw=order)
            doc = json.loads(body.decode("utf-8"))
            self.assertEqual((st, doc["scored"], doc["refusal"]["code"]), (200, False, code), route)
            self.assertEqual(doc["refusal"]["message"], pair["result"]["refusal"]["message"])
        folder = self.scratch()
        path = Path(folder) / "order.json"
        path.write_bytes(order)
        for args, stdin_bytes in ((["--order", str(path)], b""), (["--order", "-"], order)):
            rc, out = _command(SCORER, args, stdin_bytes)
            doc = json.loads(out.decode("utf-8"))
            self.assertEqual((rc, doc["refusal"]["code"]), (3, code))

    def test_scorer_candidates_and_the_exit_5_rule(self):
        self.assertEqual(seats.scorer_candidates({seats.SCORER_VARIABLE: "/x/py"}, "/a/py", "/b/py"), ["/x/py"])
        self.assertEqual(seats.scorer_candidates({}, "/a/py", "/b/py"), ["/a/py", "/b/py"])
        self.assertEqual(seats.scorer_candidates({}, "/a/py", "/a/py"), ["/a/py"])
        self.assertEqual(seats.scorer_candidates({}, "/a/py", None), ["/a/py"])
        folder = self.scratch()
        five_a = _no_numpy_program(folder, "five_a")
        five_b = _no_numpy_program(folder, "five_b")
        missing = str(Path(folder) / "missing_python")
        order = (TREE / "data" / "seat_orders" / "order_l10.json").read_bytes()
        rc, expected_env = _command(five_a, ["--order", "-"], order)
        self.assertEqual(rc, 5)
        self.assertEqual(json.loads(expected_env.decode("utf-8"))["refusal"]["kind"], seats.ENVIRONMENT_KIND)
        pipe = CountingPipe(environ={seats.SCORER_VARIABLE: five_a})
        pipe.executable, pipe.base_executable = SCORER, SCORER
        self.assertEqual(pipe.score(order), (200, expected_env))
        self.assertEqual([p for p, _ in pipe.runs], [five_a])
        pipe = CountingPipe(environ={"AIM_PACKS_DIR": _AIM_PACKS_EMPTY})
        pipe.executable, pipe.base_executable = five_a, SCORER
        st, body = pipe.score(order)
        self.assertEqual(st, 200)
        self.scored(body)
        self.assertEqual(pipe.kept, SCORER)
        pipe.executable, pipe.base_executable = missing, missing
        st, body = pipe.score(order)
        self.scored(body)
        self.assertEqual([p for p, _ in pipe.runs], [five_a, SCORER, SCORER])
        pipe = CountingPipe(environ={"AIM_PACKS_DIR": _AIM_PACKS_EMPTY})
        pipe.executable, pipe.base_executable = five_a, five_b
        self.assertEqual(pipe.score(order), (200, expected_env))
        self.assertEqual([p for p, _ in pipe.runs], [five_a, five_b])
        self.assertIsNone(pipe.kept)
        pipe = CountingPipe(environ={"AIM_PACKS_DIR": _AIM_PACKS_EMPTY})
        pipe.executable, pipe.base_executable = missing, _program(folder, "silent", "exit 0")
        st, body = pipe.score(order)
        self.assertEqual(st, 503)
        err = json.loads(body.decode("utf-8"))
        self.assertEqual(err, {"error": {"code": seats.NOT_STARTED, "message": PLANNED["not_started"]}})
        lv = self.live(App(environ={}, seat_pipe=pipe))
        st, hd, body = lv.req("POST", "/api/seats/score", raw=order)
        self.assertEqual((st, json.loads(body.decode("utf-8"))["error"]["code"]), (503, seats.NOT_STARTED))
        self.assertIs(App(environ={}).seats, seats.process_pipe())
        self.assertIs(App(environ={}).seats, App(environ={}).seats)
        st, body = seats.score(order)
        self.assertEqual((st, body), (200, _command(SCORER, ["--order", "-"], order)[1]))
        self.scored(body)
        self.assertEqual(seats.process_pipe().kept, SCORER)
        self.assertEqual(seats.list_level("10"), (200, _command(sys.executable, ["--list-level", "10"])[1]))

    def test_route_refuses_a_level_outside_8_to_12_itself(self):
        pipe = CountingPipe()
        lv = self.live(App(environ={}, seat_pipe=pipe))
        for value in ("13", "7", "0", "", "L10", "10.0", "%2010", "1e1"):
            for path in ("/api/seats?level=", "/api/seats/example?level="):
                st, body = lv.j("GET", path + value)
                self.assertEqual((st, body["error"]["code"]), (400, "BAD_REQUEST"), path + value)
        st, body = lv.j("GET", "/api/seats")
        self.assertEqual((st, body["error"]["code"]), (400, "BAD_REQUEST"))
        self.assertEqual(body["error"]["message"], labels.REFUSALS["BAD_REQUEST"])
        self.assertEqual(pipe.runs, [])

    def test_level_choices_equal_the_base_levels(self):
        texts = tuple(str(n) for n in SEAT_DATA.LEVELS)
        self.assertEqual(seats.LEVEL_TEXTS, texts)
        html = INDEX_HTML.read_text(encoding="utf-8")
        select = html[html.index('<select id="seatLevel"'):html.index("</select>")]
        self.assertEqual(tuple(re.findall(r'<option value="([^"]*)">', select)), texts)
        self.assertEqual(tuple(re.findall(r'<option value="[^"]*">L([^<]*)</option>', select)), texts)
        pattern = re.compile(r"\b8\b\D{1,12}\b9\b\D{1,12}\b10\b\D{1,12}\b11\b\D{1,12}\b12\b")
        holders = []
        for folder in ("aimui", "static"):
            for path in sorted((ROOT / folder).glob("*")):
                if path.is_file() and pattern.search(path.read_text(encoding="utf-8")):
                    holders.append(path.name)
        self.assertEqual(holders, ["seats.py"])
        pair = _pairs()["level_13"]
        lv = self.live(App(environ={}))
        st, hd, body = lv.req("POST", "/api/seats/score", raw=pair["order_text"].encode("utf-8"))
        doc = json.loads(body.decode("utf-8"))
        self.assertEqual((st, doc["scored"], doc["refusal"]["code"]), (200, False, "LEVEL_OUT_OF_RANGE"))

    def test_listing_route_passes_a_refusal_document_through(self):
        folder = Path(self.scratch()) / "copy"
        skip = shutil.ignore_patterns("__pycache__", "*.pyc")
        for part in ("aim", "data"):
            shutil.copytree(str(TREE / part), str(folder / part), ignore=skip)
        shutil.copytree(str(ROOT / "severity_table"), str(folder / "ui" / "severity_table"), ignore=skip)
        step = folder / SEAT_DATA.STEP_FILE
        real = (TREE / SEAT_DATA.STEP_FILE).read_bytes()
        raw = bytearray(step.read_bytes())
        i = raw.index(b"0")
        raw[i:i + 1] = b"1"
        step.write_bytes(bytes(raw))
        self.root_at(folder)
        lv = self.live(App(environ={}))
        st, hd, body = lv.req("GET", "/api/seats?level=10")
        rc, expected = _command(sys.executable, ["--list-level", "10"], root=folder)
        self.assertEqual((st, rc), (200, 4))
        self.assertEqual(_core_doc(body), _core_doc(expected))
        self.assertIn("calibration_age", _json_doc(body))
        doc = json.loads(body.decode("utf-8"))
        self.assertIs(doc["scored"], False)
        self.assertEqual((doc["refusal"]["kind"], doc["refusal"]["exit_status"]), ("data", 4))
        order = (folder / "data" / "seat_orders" / "order_l10.json").read_bytes()
        st, hd, scored = lv.req("POST", "/api/seats/score", raw=order)
        other = json.loads(scored.decode("utf-8"))
        self.assertEqual((st, other["scored"], other["refusal"]["code"]), (200, False, doc["refusal"]["code"]))
        pipe = seats.SeatPipe(environ={"AIM_PACKS_DIR": _AIM_PACKS_EMPTY})
        pipe.executable = _program(str(folder), "prints_nothing", "exit 0")
        lv = self.live(App(environ={}, seat_pipe=pipe))
        st, err = lv.j("GET", "/api/seats?level=10")
        self.assertEqual((st, err["error"]["code"]), (503, seats.NOT_STARTED))
        self.assertEqual((TREE / SEAT_DATA.STEP_FILE).read_bytes(), real)

    def test_seat_panel_does_not_use_the_release_1_entry(self):
        for path in (SEATS_PY, SEATS_JS):
            self.assertNotIn("estimate_theta_with_caller_severities", path.read_text(encoding="utf-8"))
        tree = ast.parse(SEATS_PY.read_text(encoding="utf-8"))
        imported = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        imported += [n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertEqual([m for m in imported if m.split(".")[0] == "aim"], [])
        self.assertEqual(sorted(imported), sorted(["json", "os", "subprocess", "sys", "threading", "pathlib", "labels"]))

    def test_ui_holds_no_copy_of_a_base_sentence(self):
        replay = _replay()
        pairs = {p["name"]: p for p in replay["pairs"]}
        sentences = set()
        for level_text in seats.LEVEL_TEXTS:
            sentences.update(pairs["example_l" + level_text]["result"]["block_lines"])
        for pair in replay["pairs"]:
            if pair["result"]["refusal"] is not None:
                sentences.add(pair["result"]["refusal"]["message"])
                sentences.add(pair["result"]["refusal"]["remedy"])
            sentences.update(w["text"] for w in pair["result"]["warnings"])
        listing = json.loads(_command(sys.executable, ["--list-level", "10"])[1].decode("utf-8"))
        order = (TREE / "data" / "seat_orders" / "order_l10.json").read_bytes()
        checked = json.loads(_command(sys.executable, ["--dry-run", "--order", "-"], order)[1].decode("utf-8"))
        sentences.update([checked["note"], checked["summary"], listing["mcpk_note"]])
        sentences.update(listing["tag_glosses"].values())
        ids = {replay["schema"], listing["schema"], listing["order_schema"], checked["schema"]}
        ids.update(p["result"]["schema"] for p in replay["pairs"])
        ids.add(SEAT_DATA.CALIBRATION_PREFIX)
        self.assertEqual(len(ids), 6)
        self.assertGreater(len(sentences), 40)
        sentences.discard(labels.LABELS["trial"])
        hits = []
        for path in _ui_files():
            data = path.read_bytes()
            for text in sentences | ids:
                if text.encode("utf-8") in data:
                    hits.append((path.relative_to(ROOT).as_posix(), hashlib.sha256(text.encode("utf-8")).hexdigest()))
        for path in sorted((ROOT / "severity_table").glob("*")):
            data = path.read_bytes()
            hits.extend((path.name, text) for text in ids if text.encode("utf-8") in data)
        self.assertEqual(hits, [])

    def test_ui_files_hold_no_identity_literal_and_no_barred_word(self):
        table = json.loads((ROOT / "severity_table" / "PUBLISHED_SEVERITY_TABLE.json").read_text(encoding="utf-8"))
        identities = set()
        for release in table["calibrations"]["releases"]:
            for row in release.get("rows", []):
                identities.add(row["identity"])
                identities.add(row["identity"].split("@")[0])
        identities -= set(OPEN_JUDGES)
        self.assertGreater(len(identities), 15)
        holders = []
        for path in _ui_files():
            text = path.read_text(encoding="utf-8")
            for identity in identities:
                if re.search(r"(?<![A-Za-z0-9._@-])%s(?![A-Za-z0-9_@-])" % re.escape(identity), text):
                    holders.append((path.name, identity))
        self.assertEqual(holders, [])
        new_text = [SEATS_PY.read_text(encoding="utf-8"), SEATS_JS.read_text(encoding="utf-8")]
        new_text += [v for k, v in labels.LABELS.items() if k.startswith("seat_") or k == "stub"]
        new_text.append(labels.REFUSALS[seats.NOT_STARTED])
        html = INDEX_HTML.read_text(encoding="utf-8")
        new_text.append(html[html.index('<section id="seatPanel"'):html.index('<ol id="steps"')])
        for text in new_text:
            self.assertEqual(SEAT_CHECKS.barred_word_hits(text), [], text[:60])
            self.assertTrue(SEAT_CHECKS.first_scale_mention_is_full(text))
            self.assertNotIn("Reasoning", text)

    def test_new_ui_files_follow_the_token_rule(self):
        offenders = []
        for path in (SEATS_PY, SEATS_JS, INDEX_HTML, LABELS_PY, ROOT / "aimui" / "server.py", APP_JS):
            for tok in TOKEN.findall(path.read_text(encoding="utf-8")):
                if any(ch.isdigit() for ch in tok) and tok not in OPEN_JUDGES:
                    offenders.append((path.name, tok))
        self.assertEqual(offenders, [])
        html = INDEX_HTML.read_text(encoding="utf-8")
        panel = html[html.index('<section id="seatPanel"'):html.index('<section id="accessScreen"')]
        for name in re.findall(r'id="([^"]*)"', panel):
            self.assertRegex(name, r"^seat[A-Z][A-Za-z]*$")
        for name in re.findall(r'byId\("([^"]*)"\)', SEATS_JS.read_text(encoding="utf-8")):
            self.assertIn('id="%s"' % name, panel)

    def test_table_note_names_the_release_1_entry_point(self):
        length, digest = TABLE_NOTE_SHA256
        html = INDEX_HTML.read_text(encoding="utf-8")
        note = re.search(r'<p id="tableNote">([^<]*)</p>', html).group(1).encode("utf-8")
        self.assertEqual((len(note), hashlib.sha256(note).hexdigest()), (length, digest))
        self.assertIn(b"The release 1 entry point takes the negative", note)
        self.assertIn(b"the seat scorer never scores with these rows", note)
        self.assertIn("def estimate_theta_with_caller_severities(",
                      (TREE / "aim" / "deploy" / "severity.py").read_text(encoding="utf-8"))

    def test_wizard_still_labeled_mock(self):
        self.assertEqual(labels.LABELS["stub"], PLANNED["stub"])
        self.assertEqual(labels.LABELS["seat_vs_wizard"], PLANNED["vs_wizard"])
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('<h1 id="h0">Mock wizard', html)
        self.assertIn('<span data-label="stub"></span>', html)
        st, cfg = self.live(App(environ={})).j("GET", "/api/config")
        self.assertIs(cfg["provider"]["mock"], True)
        self.assertEqual(cfg["labels"]["stub"], PLANNED["stub"])
        self.assertEqual(cfg["labels"]["seat_vs_wizard"], PLANNED["vs_wizard"])

    def test_static_file_rules(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"<script[^>]*>", html),
                         ['<script src="app.js">', '<script src="seats.js">', '<script src="access.js">', '<script src="help.js">', '<script src="telemetry.js">'])
        self.assertLess(html.index('src="app.js"'), html.index('src="seats.js"'))
        self.assertNotIn("unsafe-inline", html)
        self.assertIn("script-src 'self'", html)
        self.assertIn("connect-src 'self'", html)
        lv = self.live()
        st, hd, body = lv.req("GET", "/seats.js")
        self.assertEqual(st, 200)
        self.assertEqual(body, SEATS_JS.read_bytes())
        self.assertTrue(hd["content-type"].startswith("text/javascript"))
        self.assertNotIn("unsafe-inline", hd["content-security-policy"])
        self.assertIn("connect-src 'self'", hd["content-security-policy"])
        self.assertEqual(lv.req("GET", "/seats.py")[0], 404)
        self.assertEqual(lv.req("GET", "/aimui/seats.py")[0], 404)
        src = SEATS_JS.read_text(encoding="utf-8")
        for word in STORAGE_WORDS + ("http://", "https://", "fetch("):
            self.assertNotIn(word, src)
        self.assertNotIn("onclick", html)
        run_all = (Path(__file__).resolve().parent / "run_all.py").read_text(encoding="utf-8")
        self.assertIn("import test_seats  # noqa: E402", run_all)
        self.assertEqual(re.findall(r"^TEST_MODULES = \(([^)]*)\)$", run_all, re.M),
                         ["test_stub, test_wizard_text, test_seats, test_access, test_live_wizard, test_panel_trace, test_packs_api, test_live_rulings, test_ui_prep, test_live_failover, test_redaction_forms, test_run_journal_ui, test_se_floor_runner, test_stage_boundary_stop, test_passive_v3_ui, test_domain_dif_ui, test_performer_measure_ui, test_judge_disable, test_evidence_block, test_multi_item_order_export, test_help_diagnostics, test_stop_wording, test_mock_label, test_spend_limits, test_session_token, test_compare_partial, test_status_messages, test_active_live_routes, test_age_notice_style, test_keyboard_dialogs, test_text_precheck_ui, test_run_record_ui, test_telemetry_ui"])
        self.assertIn("for module in TEST_MODULES:", run_all)


def parts(text):
    return text.split(" | ")


if __name__ == "__main__":
    unittest.main()
