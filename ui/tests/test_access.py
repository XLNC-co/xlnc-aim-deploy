# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the Judge access screen, with live judge calls off. Run them with the command in ui/README.md
(Tests), with AIM_UI_SCORER_PYTHON set to a Python that has numpy. The suite has no browser: where a test reads the
source of the page script, what a browser shows is inferred from that source. The reach command runs in child
processes, and the base module is read in a child or from its source, never imported here."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import ast
import hashlib
import json
import re
import socket
import subprocess
import sys
import unittest
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_seats as TS  # noqa: E402
import test_stub  # noqa: E402
from aimui import access, labels, seats  # noqa: E402
from aimui.judges import OPEN_JUDGES  # noqa: E402
from aimui.keystore import DEFAULT_ENV_NAME, KeyHolder  # noqa: E402
from aimui.server import App  # noqa: E402

TREE = ROOT.parent
ACCESS_JS = ROOT / "static" / "access.js"
ACCESS_PY = ROOT / "aimui" / "access.py"
SERVER_PY = ROOT / "aimui" / "server.py"
THIS_FILE = Path(__file__).resolve()
BASE_MODULE = TREE / "aim" / "deploy" / "judge_access.py"
TABLE = ROOT / "severity_table" / "PUBLISHED_SEVERITY_TABLE.json"
REACH = "/api/access/reach"
STATUS = "/api/access/status"
HEADER = "x-aim-presence"
# A text shaped like a key, assembled at run time so no file holds it whole.
MARKER = "".join(["MRK", "-c3x9", "-Vq7", "-AA42", "-k8z"])
LEVEL = seats.LEVEL_TEXTS[0]
NEGATIONS = ("no", "not", "never", "nothing", "cannot", "none", "neither", "nor", "without")
BARRED_PHRASES = ("was skipped", "was set aside", "was used", "is sent", "is called", "tries", "Reaches", "can reach",
                  "Left on", "to use it")
SUFFIXES = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
# Length and sha256 of three list sentences held by digest: the service sentence of the screen (it names the hosting
# service, which this file never names), the keys line of the root README and the help line on a saved listing.
SERVICE_SHA256 = (148, "7b21df40658bfd8a4ea6c46232608e0f8d5fc20db86edd2477f4d62e4bb0fdfa")
ROOT_KEYS_LINE_SHA256 = (445, "01f516c61a080f1bea421e76deabefffbe416f9b506e1490b55ed677bf299eee")
LISTING_HELP_SHA256 = (339, "1a84fca83db83581c6920c34c8c0181da2bf89ca2bca583b347ef38873f6f793")
# The lines of ui/ that hold the hosting service's name, counted for each file: the label of the screen and the two
# release 1 files that have it.
SERVICE_WORD_LINES = {"aimui/labels.py": 1, "aimui/adapter.py": 2, "tests/test_stub.py": 3}

PLANNED = {
    "heading": "Judge access",
    "not_ready": "This screen cannot show reach: no Python with numpy was found. To turn reach on, stop the app and start it again with AIM_UI_SCORER_PYTHON set to the path of a Python that has numpy.",
    "intro": "This screen makes no live judge call. Nothing on this screen sends a text or a key off this computer. This screen is told only whether a variable is set, and it never reads, asks for or keeps a key value.",
    "ways": "No key is needed to score ratings you hold. There are three ways to start.",
    "way_one": "One key (simplest)",
    "way_one_note": "This screen shows which judges that key would reach, from the list you give.",
    "way_more": "More keys",
    "way_more_note": "Add one row for each other key you hold. A judge would count for the first row, from the top, whose list names it and whose key is set.",
    "way_none": "No key",
    "way_none_note": "Score ratings you already hold. This needs no key and sends nothing off this computer.",
    "way_none_off": "Scoring ratings you already hold needs no key, but it needs a Python with numpy, as reach does.",
    "rows_head": "Row | Variable name | Judges this key would reach",
    "as_of": "As of: an instant with a zone, for example 2026-12-19T00:00:00Z. This app reads no clock, so type the time you want the answer for.",
    "set": "The variable AIM_EXAMPLE_API_KEY is set. This screen does not read its value.",
    "not_set": "The variable AIM_EXAMPLE_API_KEY is not set. Set it in your terminal before you start this app.",
    "refused": "The reach command did not accept these rows or this time. Its own line is shown as given.",
    "bad_name": "Row 2: that text cannot be used as a variable name, so nothing was looked up. Type the name of a variable, never a key.",
    "what_if": "Count this key as set (what-if; no key is read)",
    "counted": "Row 1 is counted as set because you ticked the what-if box. No variable of that name is set, so no key would be found.",
    "list_help": "Judges this key would reach: one per line, named as in the judge list of this release. Or one line with the path of a saved listing file, which must end in .json. This app assumes nothing: with no list, no judge would be reached.",
    "listing_note": "A saved listing is matched by exact name. A judge that a service offers under another name would show as not listed.",
    "add_row": "Add another key",
    "name_help": "A variable name, not a key: the form AIM_<NAME>_API_KEY. Never type a key here.",
    "show": "Show what these keys would reach",
    "judges_head": "Order | Judge | Reach",
    "cannot_tell": "This screen makes no call, so it cannot tell whether a key works, whether it has run out, or whether a service still lists a model.",
    "not_started": "The reach command could not be started or returned no document. Nothing was looked up.",
    "pointer": "The Judge access screen shows which judges your keys would reach.",
    "choose_level": "Choose a level",
    "bad_time": "That text cannot be used as a time, so nothing was looked up. Type an instant with a zone, for example 2026-12-19T00:00:00Z.",
    "readme_screen": "The Judge access screen keeps no key value and has no field for one. It is told only whether a variable is set, and it shows which judges your keys would reach, from the lists you give. This screen makes no live judge call.",
    "readme_help": "The form of a saved listing file is in the help of the reach command: `python3 -B -m aim.deploy.tools.judge_access --help`, run from the top of the clone. A relative path that you type on the screen is taken from the top of the clone.",
    "readme_command": "env -i PATH=/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 AIM_UI_SCORER_PYTHON=/path/to/python3 \"$(command -v python3)\" -B tests/run_all.py",
    "readme_command_offline": "env -i PATH=/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 AIM_UI_SCORER_PYTHON=/path/to/python3 unshare -rn \"$(command -v python3)\" -B tests/run_all.py",
    "readme_numpy": "In both commands, put the path of a Python that has numpy in the place of the made-up `/path/to/python3`: the tests that run the seat scorer or the reach command need it, and without it they fail and do not skip.",
}
REFUSAL_KEYS = {"refused": access.REFUSED, "not_started": access.NOT_STARTED}
# The lines of ui/README.md the screen adds or changes; the two commands stand as code lines, after four spaces.
README_COMMANDS = ("readme_command", "readme_command_offline")
README_KEYS = ("readme_screen", "readme_help", "readme_numpy") + README_COMMANDS
# The allowlist of the child's environment, as the contract names its eight names.
CHILD_NAMES = ("PATH", "PYTHONDONTWRITEBYTECODE", "LANG", "LC_ALL", "TMPDIR", "HOME", "SYSTEMROOT", "AIM_PACKS_DIR")
# The elements the page file hides and the page script shows only when reach is ready, and the two it shows only when
# reach is not ready.
SHOWN_WHEN_READY = ("accessWayOneNote", "accessWayNoneNote", "accessAsk", "accessShow", "accessPointer")
SHOWN_WHEN_NOT_READY = ("accessNotReady", "accessWayNoneOff")
EXAMPLE_FILL = {"set": {"variable": "AIM_EXAMPLE_API_KEY"}, "not_set": {"variable": "AIM_EXAMPLE_API_KEY"},
                "bad_name": {"row": 2}, "counted": {"row": 1}}


def _aim(word):
    """A made-up variable name of the AIM form."""
    return "AIM_" + word + "_API_KEY"


SET_NAME = _aim("ACCESS_ONE")
OTHER_NAME = _aim("ACCESS_TWO")
THIRD_NAME = _aim("ACCESS_THREE")


def _label(word):
    return labels.REFUSALS[REFUSAL_KEYS[word]] if word in REFUSAL_KEYS else labels.LABELS["access_" + word]


def _instant(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _model_id(identity):
    return re.sub(r"@\d{4}-\d{2}-\d{2}$", "", identity)


def _plan():
    """The instant and the judges of the five states, read from the seat data of the copy."""
    data = TS.SEAT_DATA.load_seat_data()
    level_seats = sorted((s for s in data.seats.values() if s.level == int(LEVEL)), key=lambda s: s.rank_within_order)
    dated = [s for s in level_seats if s.not_pickable_after_utc]
    as_of = max(s.not_pickable_after_utc for s in dated)
    past = [s.identity for s in dated if _instant(s.not_pickable_after_utc) <= _instant(as_of)]
    return {"as_of": as_of, "first": level_seats[0], "second": level_seats[1], "past": past, "seats": level_seats,
            "mcpk_note": data.mcpk_note}


def _row(variable, ticked=False, **lists):
    row = {"key_variable": variable, "count_as_set": ticked}
    row.update(lists)
    return row


def _states(plan):
    """(state, request, presence letters, --keys) for the five states of the screen's table, in its order."""
    first, second, past = plan["first"].identity, plan["second"].identity, plan["past"]

    def body(*rows):
        return {"level": LEVEL, "as_of": plan["as_of"], "rows": list(rows)}
    return [
        ("no_key", body(_row(DEFAULT_ENV_NAME)), "n", "none"),
        ("one_key", body(_row(SET_NAME)), "s", "1"),
        ("one_key_list", body(_row(SET_NAME, judges=[first, past[0]])), "s", "1"),
        ("several", body(_row(SET_NAME, judges=[first]), _row(OTHER_NAME, judges=[second])), "sn", "1"),
        ("all_past", body(_row(SET_NAME, judges=list(past))), "s", "1"),
    ]


def _environ():
    """The environment the app is given: one variable of the AIM form set to the marker."""
    return {SET_NAME: MARKER, "PATH": "/usr/bin:/bin", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY}


def _base(query):
    """Answers of the base module, loaded by its path in a child that runs on the scorer interpreter."""
    code = ("import importlib.util, json, sys\n"
            "spec = importlib.util.spec_from_file_location('ui_test_judge_access', sys.argv[1])\n"
            "ja = importlib.util.module_from_spec(spec)\n"
            "sys.modules[spec.name] = ja\n"
            "spec.loader.exec_module(ja)\n"
            "q = json.loads(sys.stdin.read())\n"
            "out = {'release_1_name': ja.RELEASE_1_KEY_NAME, 'rows_schema': ja.ROWS_SCHEMA,\n"
            "       'max_rows': ja.MAX_ROWS, 'names': [ja.is_key_name(t) for t in q['names']],\n"
            "       'env': sorted(ja.child_environment(q['env']))}\n"
            "sys.stdout.write(json.dumps(out))\n")
    out = subprocess.run([TS.SCORER, "-B", "-c", code, str(BASE_MODULE)], input=json.dumps(query).encode("utf-8"),
                         capture_output=True, cwd=str(TREE), env=dict(TS.CHILD_ENV), timeout=120)
    if out.returncode != 0:
        raise AssertionError("the base module could not be loaded: exit status %d" % out.returncode)
    return json.loads(out.stdout.decode("utf-8"))


def _rows_input(rows, schema):
    """The rows file the test gives the command: names from the row numbers, the lists as they came."""
    out = []
    for number, row in enumerate(rows, start=1):
        entry = {"name": "row-%d" % number, "key_variable": row["key_variable"]}
        entry.update({k: row[k] for k in ("judges", "listing") if k in row})
        out.append(entry)
    return json.dumps({"schema": schema, "rows": out}).encode("utf-8")


def _command(args, stdin_bytes=b""):
    """(exit status, standard output, standard error) of the reach command run by the test on the scorer."""
    out = subprocess.run([TS.SCORER, "-B", "-m", access.REACH_MODULE] + list(args), input=stdin_bytes,
                         capture_output=True, cwd=str(TREE), env=dict(TS.CHILD_ENV), timeout=120)
    return out.returncode, out.stdout, out.stderr


def _codes(doc):
    return ([line["code"] for line in doc["lines"]], [row["code"] for row in doc["rows"]],
            {judge["identity"]: judge for judge in doc["judges"]})


def _screen(html):
    return html[html.index('<section id="accessScreen"'):html.index("</section>", html.index('<section id="accessScreen"'))]


class CountingAccess(access.AccessPipe):
    """The real pipe, recording each child it starts: program, arguments, environment and standard input."""

    def __init__(self):
        super().__init__()
        self.runs = []

    def run_child(self, program, args, stdin_bytes, env, cwd):
        self.runs.append({"program": program, "args": list(args), "env": dict(env), "stdin": stdin_bytes,
                          "cwd": str(cwd)})
        return super().run_child(program, args, stdin_bytes, env, cwd)


class NoValues(Mapping):
    """A mapping that has names and fails the test when a value is read."""

    def __init__(self, names):
        self.names = tuple(names)

    def __iter__(self):
        return iter(self.names)

    def __len__(self):
        return len(self.names)

    def __getitem__(self, name):
        raise AssertionError("a value was read")


class SpyEnviron(Mapping):
    """A mapping that records every use: iteration, membership and value reads."""

    def __init__(self):
        self.used = []

    def __iter__(self):
        self.used.append("iter")
        return iter(())

    def __len__(self):
        self.used.append("len")
        return 0

    def __getitem__(self, name):
        self.used.append("get")
        raise KeyError(name)


class Base(TS.Base):
    def app(self, environ, scorer=None, log=None, keyholder=None):
        pipe = seats.SeatPipe(environ={seats.SCORER_VARIABLE: scorer or TS.SCORER})
        counting = CountingAccess()
        app = App(keyholder=keyholder, environ=environ, log_sink=log if log is not None else [], seat_pipe=pipe,
                  access_pipe=counting)
        return app, counting

    def stand_in(self, name, body):
        app, counting = self.app({"PATH": "/usr/bin:/bin"}, scorer=TS._program(self.scratch(), name, body))
        return self.live(app), counting

    def reach(self, lv, body):
        return lv.req("POST", REACH, body)

    def refused(self, answer, code=access.REFUSED):
        st, hd, raw = answer
        err = json.loads(raw.decode("utf-8"))["error"]
        self.assertEqual((st, err["code"]), (400, code))
        return err


_ROUTE_STATES = {}


class TestAccessScreen(Base):
    def route_states(self):
        """The five states through the reach route once, with what each child was given; kept for the run."""
        if not _ROUTE_STATES:
            plan = _plan()
            log = []
            app, counting = self.app(_environ(), log=log)
            lv = self.live(app)
            for name, body, letters, keys in _states(plan):
                before = len(counting.runs)
                st, hd, raw = self.reach(lv, body)
                _ROUTE_STATES[name] = {"status": st, "headers": hd, "raw": raw, "body": body, "letters": letters,
                                       "keys": keys, "runs": counting.runs[before:], "log": list(log)}
            _ROUTE_STATES["plan"] = plan
        return _ROUTE_STATES

    def test_access_screen_makes_no_network_call(self):
        calls = []
        orig_connect = socket.socket.connect
        orig_connect_ex = socket.socket.connect_ex

        def spy(self_, *a, **k):
            calls.append(a)
            raise OSError("blocked in test")

        plan = _plan()
        app, counting = self.app(_environ())
        socket.socket.connect = spy
        socket.socket.connect_ex = spy
        try:
            status = app.access_status()
            answers = [app.access_reach(body) for _name, body, _l, _k in _states(plan)]
        finally:
            socket.socket.connect = orig_connect
            socket.socket.connect_ex = orig_connect_ex
        self.assertEqual(calls, [])
        self.assertIs(status["reach_ready"], True)
        self.assertEqual([a[0] for a in answers], [200] * 5)
        self.assertEqual(len(counting.runs), 5)

    def test_access_screen_refuses_every_key_value(self):
        plan = _plan()
        log = []
        app, counting = self.app({}, log=log)
        lv = self.live(app)
        good = _states(plan)[1][1]
        bodies = []
        bodies.append(dict(good, rows=[_row(MARKER)]))
        bodies.append(dict(good, **{MARKER: "x"}))
        bodies.append(dict(good, extra=MARKER))
        bodies.append(dict(good, rows=[dict(_row(SET_NAME), **{MARKER: "x"})]))
        bodies.append(dict(good, rows=[dict(_row(SET_NAME), extra=MARKER)]))
        bodies.append(dict(good, level=MARKER))
        bodies.append(dict(good, as_of=MARKER))
        seen = []
        for body in bodies:
            st, hd, raw = self.reach(lv, body)
            err = json.loads(raw.decode("utf-8"))["error"]
            self.assertEqual(st, 400)
            self.assertIn(err["code"], (access.REFUSED, "BAD_REQUEST"))
            seen.append(err["code"])
            self.assertNotIn(MARKER, raw.decode("utf-8"))
            self.assertNotIn(MARKER, json.dumps(hd))
        self.assertEqual(seen, [access.REFUSED] * 5 + ["BAD_REQUEST", access.REFUSED])
        self.assertEqual(counting.runs, [])
        self.assertNotIn(MARKER, "\n".join(log))

    def test_access_screen_keeps_no_key_value(self):
        plan = _plan()
        log = []
        app = App(environ=_environ(), log_sink=log,
                  seat_pipe=seats.SeatPipe(environ={seats.SCORER_VARIABLE: TS.SCORER}),
                  access_pipe=CountingAccess())
        lv = self.live(app)
        answers = [lv.req("GET", STATUS)]
        answers += [self.reach(lv, body) for _n, body, _l, _k in _states(plan)]
        self.assertEqual([a[0] for a in answers], [200] * 6)
        for st, hd, raw in answers:
            self.assertNotIn(MARKER.encode("utf-8"), raw)
            self.assertNotIn(MARKER, json.dumps(hd))
        self.assertNotIn(MARKER, "\n".join(log))
        self.assertTrue([line for line in log if REACH in line])
        for name, value in sorted(vars(access).items()):
            self.assertNotIn(MARKER, repr(value), name)
        self.assertNotIn(MARKER, repr(vars(app.access)))
        runs = app.access.runs
        self.assertEqual(len(runs), 5)
        for run in runs:
            self.assertNotIn(MARKER, json.dumps(run["args"]) + json.dumps(run["env"]))
            self.assertNotIn(MARKER.encode("utf-8"), run["stdin"])
        js = ACCESS_JS.read_text(encoding="utf-8")
        screen = _screen(TS.INDEX_HTML.read_text(encoding="utf-8"))
        for text in (js, screen):
            self.assertNotIn("password", text.lower())
            self.assertNotIn('"file"', text)
            self.assertNotIn("type=\"file\"", text)
        self.assertEqual(re.findall(r"<input[^>]*>", screen),
                         ['<input id="accessAsOf" type="text" autocomplete="off" spellcheck="false">'])
        self.assertNotIn("<textarea", screen)
        self.assertEqual(re.findall(r"<select id=\"(\w+)\"", screen), ["accessLevel"])
        self.assertEqual(re.findall(r'make\("(input|textarea|select)"\)', js), ["input", "input", "textarea"])
        self.assertEqual(re.findall(r'\.type = "(\w+)";', js), ["text", "checkbox"])
        self.assertEqual(sorted(re.findall(r'setAttribute\("data-field", "(\w+)"\)', js)),
                         ["box", "list", "name", "number", "presence"])
        for word in TS.STORAGE_WORDS + ("fetch(", "http://", "https://", "console."):
            self.assertNotIn(word, js)
        self.assertIn("var call = window.aimCall;", js)

    def test_off_mode_text_is_conditional(self):
        words = [w for w in PLANNED if w not in README_KEYS]
        texts = [_label(w) for w in words] + [labels.LABELS["access_service"]]
        self.assertEqual(len(texts), 31)
        self.assertIn(labels.LABELS["access_way_none_off"], texts)
        for text in texts:
            if text.rstrip().endswith("."):
                found = re.findall(r"\b(would|%s)\b" % "|".join(NEGATIONS), text, flags=re.IGNORECASE)
                self.assertTrue(found, text[:60])
            for phrase in BARRED_PHRASES:
                self.assertNotIn(phrase, text)
            self.assertEqual(TS.SEAT_CHECKS.barred_word_hits(text), [], text[:60])
            self.assertTrue(TS.SEAT_CHECKS.first_scale_mention_is_full(text))

    def test_reach_table_prints_the_mcpk_sentence_from_data(self):
        states = self.route_states()
        note = states["plan"]["mcpk_note"]
        for name in ("one_key_list", "all_past"):
            doc = json.loads(states[name]["raw"].decode("utf-8"))
            self.assertEqual(doc["mcpk_note"], note)
            self.assertEqual(len(TS.SEAT_CHECKS.mcpk_sentences(SimpleNamespace(mcpk_note=doc["mcpk_note"]))), 3)
        ranks = {s.identity: s.rank_within_order for s in states["plan"]["seats"]}
        for name in ("no_key", "one_key_list", "several", "all_past"):
            doc = json.loads(states[name]["raw"].decode("utf-8"))
            self.assertEqual({j["identity"]: j["rank_within_order"] for j in doc["judges"]}, ranks, name)
            for judge in doc["judges"]:
                self.assertTrue(isinstance(judge["text"], str) and judge["text"], judge["identity"])
        js = ACCESS_JS.read_text(encoding="utf-8")
        show = TS._function(js, "showDocument")
        self.assertIn('byId("accessMcpkNote").textContent = doc.mcpk_note;', show)
        self.assertLess(show.index("drawJudges(doc);"), show.index("doc.mcpk_note"))
        draw = TS._function(js, "drawJudges")
        self.assertIn('head(byId("accessJudgesHead"), A.labels.access_judges_head);', draw)
        self.assertIn('[judge.rank_within_order, judge.identity, judge.text].forEach(function (value) { '
                      'tr.appendChild(make("td", value)); });', draw)
        self.assertIn("doc.judges.forEach(function (judge) {", draw)
        self.assertEqual(len(labels.LABELS["access_judges_head"].split(" | ")), 3)
        holders =[p.name for p in TS._ui_files() if p.suffix in (".py", ".js", ".html", ".md")
                   and note in p.read_text(encoding="utf-8")]
        self.assertEqual(holders, [])
        for sentence in TS.SEAT_CHECKS.mcpk_sentences(TS.SEAT_DATA.load_seat_data()):
            self.assertNotIn(sentence, js)

    def test_variable_name_pattern(self):
        texts = [DEFAULT_ENV_NAME, _aim("ONE"), _aim("TWO_PARTS_9"), _aim("one").lower(), _aim("ONE TWO"),
                 _aim("ONE__TWO"), "OTHER" + "_SERVICE_KEY", "", MARKER]
        base = _base({"names": texts, "env": {}})
        ui = [access.is_variable_name(t) for t in texts]
        self.assertEqual(ui, base["names"])
        self.assertEqual(ui, [True, True, True, False, False, False, False, False, False])
        self.assertEqual(ACCESS_PY.read_text(encoding="utf-8").count("KEY_NAME_PATTERN = re.compile("), 1)
        plan = _plan()
        app, counting = self.app(_environ())
        lv = self.live(app)
        for text in [t for t, ok in zip(texts, ui) if not ok]:
            body = {"level": LEVEL, "as_of": plan["as_of"], "rows": [_row(text)]}
            answer = self.reach(lv, body)
            err = self.refused(answer)
            self.assertEqual(err["message"], TS._fill(labels.LABELS["access_bad_name"], {"row": 1}))
            self.assertEqual(err["row"], 1)
            if text:
                self.assertNotIn(text, answer[2].decode("utf-8"))
        for level in ("13", MARKER, 10, None):
            for as_of in (plan["as_of"], MARKER):
                body = {"level": level, "as_of": as_of, "rows": [_row(SET_NAME), _row(MARKER)]}
                answer = self.reach(lv, body)
                err = self.refused(answer)
                self.assertEqual((err["message"], err["row"]), (PLANNED["bad_name"], 2))
                self.assertNotIn(MARKER, answer[2].decode("utf-8"))
        self.assertEqual(counting.runs, [])
        shown = TS._function(ACCESS_JS.read_text(encoding="utf-8"), "showRefusal")
        self.assertIn('if (typeof error.row === "number" && rowsOf()[error.row - 1]) { '
                      'field(rowsOf()[error.row - 1], "name").value = ""; }', shown)
        screen = _screen(TS.INDEX_HTML.read_text(encoding="utf-8"))
        self.assertIn('<p><button id="accessShow" type="button" data-label="access_show" disabled hidden></button></p>\n'
                      '    <div id="accessFormMsg" aria-live="polite"></div>', screen)

    def test_reach_route_returns_the_command_output_unchanged(self):
        states = self.route_states()
        schema = _base({"names": [], "env": {}})["rows_schema"]
        for name, body, letters, keys in _states(states["plan"]):
            got = states[name]
            args = ["--level", LEVEL, "--as-of", body["as_of"], "--rows", "-", "--keys", keys, "--format", "json"]
            rc, out, _err = _command(args, _rows_input(body["rows"], schema))
            self.assertEqual((rc, got["status"]), (0, 200), name)
            self.assertEqual(got["raw"], out, name)
            self.assertEqual([r["args"] for r in got["runs"]], [args])
            self.assertEqual(got["headers"][HEADER], letters)
        pause = json.dumps({"pause": "STAND_IN_PAUSE", "detail": "a stand-in pause"})
        refusal = json.dumps({"schema": "stand-in", "scored": False,
                              "refusal": {"message": "a stand-in refusal", "remedy": "nothing"}})
        whole = json.dumps({"schema": "stand-in", "rows": [], "judges": [], "lines": []})
        partial = json.dumps({"schema": "stand-in", "rows": [], "lines": []})
        line = "".join(["STAND", "-IN-LINE-", "q4"])
        body = _states(states["plan"])[1][1]
        for script, want, printed in (("printf '%%s\\n' '%s'\nexit 3" % pause, 200, pause),
                                      ("printf '%%s\\n' '%s'\nexit 4" % refusal, 200, refusal),
                                      ("printf '%%s\\n' '%s'\nexit 0" % whole, 200, whole),
                                      ("printf '%s\\n' 'not a reach document'\nexit 0", 503, None),
                                      ("printf '%%s\\n' '%s'\nexit 0" % partial, 503, None),
                                      ("printf '%%s\\n' '%s' >&2\nexit 70" % line, 503, None)):
            lv, counting = self.stand_in("stand_in", script)
            st, hd, raw = self.reach(lv, body)
            self.assertEqual(st, want, script)
            self.assertEqual(len(counting.runs), 1)
            if want == 200:
                self.assertEqual(raw, printed.encode("utf-8") + b"\n")
                self.assertIn(HEADER, hd)
            else:
                err = json.loads(raw.decode("utf-8"))["error"]
                self.assertEqual(err, {"code": access.NOT_STARTED, "message": PLANNED["not_started"]})
                self.assertNotIn(HEADER, hd)
                self.assertNotIn(line.encode("utf-8"), raw)
        lv, counting = self.stand_in("refuses", "printf '%%s\\n' '%s' >&2\nexit 64" % line)
        err = self.refused(self.reach(lv, body))
        self.assertEqual((err["message"], err["detail"]), (PLANNED["refused"], line))
        second = "".join(["STAND", "-IN-SECOND-", "r5"])
        lv, counting = self.stand_in("refuses_twice", "printf '%%s\\n%%s\\n' '%s' '%s' >&2\nexit 64" % (line, second))
        answer = self.reach(lv, body)
        err = self.refused(answer)
        self.assertEqual(err, {"code": access.REFUSED, "message": PLANNED["refused"], "detail": line})
        self.assertNotIn(second.encode("utf-8"), answer[2])
        self.assertNotIn(HEADER, answer[1])
        self.assertEqual(len(counting.runs), 1)
        old = access.TIMEOUT_SECONDS
        self.addCleanup(setattr, access, "TIMEOUT_SECONDS", old)
        access.TIMEOUT_SECONDS = 0.5
        lv, counting = self.stand_in("slow", "printf '%%s\\n' '%s' >&2\nexec /bin/sleep 20" % line)
        st, hd, raw = self.reach(lv, body)
        self.assertEqual((st, json.loads(raw.decode("utf-8"))["error"]["code"]), (503, access.NOT_STARTED))
        self.assertNotIn(line.encode("utf-8"), raw)
        self.assertEqual(len(counting.runs), 1)
        self.assertEqual(old, 30)
        access.TIMEOUT_SECONDS = old
        for status, keys in ((0, ("schema", "rows", "judges", "lines")), (3, ("pause",)),
                             (4, ("schema", "scored", "refusal"))):
            doc = {key: [] for key in keys}
            self.assertTrue(access.one_document(status, json.dumps(doc).encode("utf-8")), status)
            self.assertFalse(access.one_document(status, json.dumps([doc]).encode("utf-8")), status)
            for key in keys:
                less = {other: [] for other in keys if other != key}
                self.assertFalse(access.one_document(status, json.dumps(less).encode("utf-8")), (status, key))
        for status in (1, 2, 5, 64, 70):
            self.assertFalse(access.one_document(status, whole.encode("utf-8")), status)
        # A candidate that cannot be started, or that ends with exit status 5, passes to the next one; when every
        # candidate does, the answer is 503.
        folder = Path(self.scratch())
        five = TS._program(folder, "exits_5", "exit 5")
        other_five = TS._program(folder, "exits_5_too", "exit 5")
        missing = str(folder / "not_there")
        pipe = CountingAccess()
        st, raw, hd = pipe.reach(body, _environ(), [missing, five, TS.SCORER], seats.LEVEL_TEXTS, TREE)
        self.assertEqual((st, raw, hd), (200, states["one_key"]["raw"], {access.PRESENCE_HEADER: "s"}))
        self.assertEqual([r["program"] for r in pipe.runs], [missing, five, TS.SCORER])
        pipe = CountingAccess()
        st, raw, hd = pipe.reach(body, _environ(), [five, other_five], seats.LEVEL_TEXTS, TREE)
        self.assertEqual((st, json.loads(raw.decode("utf-8"))["error"]["code"], hd), (503, access.NOT_STARTED, {}))
        self.assertEqual([r["program"] for r in pipe.runs], [five, other_five])
        js = ACCESS_JS.read_text(encoding="utf-8")
        show = TS._function(js, "showDocument")
        held = TS._block(show, show.index("if (doc.pause !== undefined) {"))
        self.assertIn("line(root, doc.pause);\n      if (doc.detail !== undefined) { line(root, doc.detail); }\n"
                      "      return;", held)
        refused = TS._block(show, show.index("if (doc.scored === false) {"))
        self.assertIn("line(root, doc.refusal.message);\n      line(root, L.seat_remedy_prefix + doc.refusal.remedy);\n"
                      "      return;", refused)
        self.assertLess(show.index(refused), show.index("drawJudges(doc);"))
        self.assertLess(show.index(held), show.index(refused))
        self.assertEqual(labels.LABELS["seat_remedy_prefix"], TS.MESSAGES.REMEDY_PREFIX)
        ask = TS._function(js, "askReach")
        self.assertIn("if (res.status !== 200 || !res.data) { showRefusal(res); return; }", ask)
        self.assertLess(ask.index("showRefusal(res)"), ask.index("showDocument(res.data);"))
        shown = TS._function(js, "showRefusal")
        self.assertIn('var msg = byId("accessFormMsg");', shown)
        self.assertIn("line(msg, error.message);\n    if (typeof error.detail === \"string\") { line(msg, error.detail); }",
                      shown)

    def test_five_states_show_the_planned_lines(self):
        states = self.route_states()
        plan = states["plan"]
        first, second, past = plan["first"].identity, plan["second"].identity, plan["past"]
        self.assertFalse(plan["first"].not_pickable_after_utc or plan["second"].not_pickable_after_utc)
        self.assertGreater(len(past), 1)
        quiet = {"JUDGE_NO_ROW", "JUDGE_NOT_PICKABLE", "JUDGE_NO_SEAT_SE"}
        one_used = {"USED_FIRST", "FIRST_IN_ORDER_NOT_REACHED"}
        for name in ("no_key", "one_key", "one_key_list", "several", "all_past"):
            doc = json.loads(states[name]["raw"].decode("utf-8"))
            lines, rows, judges = _codes(doc)
            self.assertEqual(states[name]["headers"][HEADER], states[name]["letters"], name)
            self.assertEqual((lines[0], lines[-1], len(lines)), ("CALLS_OFF", "KEY_FOOTER", 3), name)
            for code in lines + rows + [j["code"] for j in judges.values()]:
                self.assertIn(code, TS.MESSAGES.MESSAGES, code)
            for identity in past:
                self.assertEqual(judges[identity]["code"], "JUDGE_NOT_PICKABLE", name)
            if name in ("no_key", "one_key"):
                self.assertEqual((lines[1], rows), ("NO_JUDGE_REACHABLE", ["ROW_NO_LIST"]), name)
                self.assertTrue(all(j["code"] in quiet for j in judges.values()), name)
            elif name == "one_key_list":
                self.assertEqual(rows, ["ROW_REACH"])
                self.assertIn(lines[1], one_used)
                self.assertIn(judges[first]["code"], ("JUDGE_REACHED", "JUDGE_REACHED_UNTIL"))
                self.assertTrue(all(j["code"] in quiet for i, j in judges.items() if i != first))
                self.assertEqual(doc["rows"][0]["n_listed"], 2)
                self.assertEqual(doc["rows"][0]["n_reached"], 1)
            elif name == "several":
                self.assertEqual(rows, ["ROW_REACH", "ROW_KEY_NOT_SET"])
                self.assertEqual([r["warning"] for r in doc["rows"]], [False, True])
                self.assertIn(lines[1], one_used | {"NO_JUDGE_REACHABLE"})
                self.assertEqual((judges[second]["code"], judges[second]["row"]), ("JUDGE_KEY_NOT_SET", 2))
            else:
                self.assertEqual((rows, doc["rows"][0]["warning"]), (["ROW_NOT_NEEDED"], True))
                self.assertIn(lines[1], one_used | {"NO_JUDGE_REACHABLE"})
                for identity in past:
                    self.assertIn(judges[identity]["not_pickable_after_utc"], judges[identity]["text"])
        letters = {"s": "access_set", "n": "access_not_set", "w": "access_counted"}
        presence = TS._function(ACCESS_JS.read_text(encoding="utf-8"), "showPresence")
        for letter, key in letters.items():
            self.assertIn('letter === "%s"' % letter, presence)
            self.assertIn("L.%s" % key, presence)

    def test_missing_key_warns_and_still_shows_the_table(self):
        states = self.route_states()
        for name in ("no_key", "several", "all_past"):
            got = states[name]
            doc = json.loads(got["raw"].decode("utf-8"))
            self.assertEqual(got["status"], 200)
            self.assertEqual(len(doc["judges"]), len(states["plan"]["seats"]))
            warned = [e for e in doc["lines"] + doc["rows"] if e["warning"]]
            self.assertTrue(warned, name)
        js = ACCESS_JS.read_text(encoding="utf-8")
        show = TS._function(js, "showDocument")
        self.assertIn("(entry.warning ? L.seat_warning_prefix : \"\") + entry.text", show)
        self.assertIn("drawJudges(doc);", show)
        self.assertIn("doc.lines.concat(doc.rows).forEach(", show)
        self.assertEqual(labels.LABELS["seat_warning_prefix"], TS.MESSAGES.WARNING_PREFIX)

    def test_child_environment_is_narrower_than_the_base_rule(self):
        environ = {"PATH": "/usr/bin:/bin", "HOME": "/made/up", "LANG": "C", "LC_ALL": "C", "TMPDIR": "/made/tmp",
                   "PYTHONDONTWRITEBYTECODE": "1", "SYSTEMROOT": "C", "AIM_PACKS_DIR": "/made/packs",
                   "EDITOR": "vi", "PYTHONPATH": "/made/up",
                   SET_NAME: MARKER, DEFAULT_ENV_NAME: MARKER, "OTHER" + "_TOKEN": MARKER, "OTHER_SECRET": MARKER,
                   "DB" + "_PASSWORD": MARKER, "SERVICE" + "_KEY": MARKER, "lower" + "_api_key": MARKER}
        ui = access.child_environment(environ)
        base = set(_base({"names": [], "env": {name: "made-up" for name in environ}})["env"])
        self.assertTrue(set(ui) <= base, sorted(set(ui) - base))
        self.assertEqual(sorted(ui), sorted(access.CHILD_ENV_NAMES))
        self.assertEqual(sorted(access.CHILD_ENV_NAMES), sorted(CHILD_NAMES))
        self.assertEqual(len(access.CHILD_ENV_NAMES), len(CHILD_NAMES))
        self.assertEqual(sorted(ui), sorted(CHILD_NAMES))
        self.assertEqual(ui, {name: environ[name] for name in CHILD_NAMES})
        for name in ui:
            self.assertFalse(access.is_variable_name(name), name)
            self.assertFalse(name.upper().endswith(SUFFIXES), name)
        self.assertNotIn(MARKER, json.dumps(ui))
        self.assertEqual(access.child_environment({}), {})
        self.assertEqual(access.child_environment(NoValues([SET_NAME, "EDITOR"])), {})
        states = self.route_states()
        for name in ("no_key", "several"):
            self.assertEqual([r["env"] for r in states[name]["runs"]], [access.child_environment(_environ())])

    def test_release_1_variable_name_is_one_constant(self):
        self.assertEqual(_base({"names": [], "env": {}})["release_1_name"], DEFAULT_ENV_NAME)
        tree = ast.parse(ACCESS_PY.read_text(encoding="utf-8"))
        strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        self.assertNotIn(DEFAULT_ENV_NAME, " ".join(strings))
        self.assertIn("from .keystore import DEFAULT_ENV_NAME", ACCESS_PY.read_text(encoding="utf-8"))
        self.assertNotIn(DEFAULT_ENV_NAME, ACCESS_JS.read_text(encoding="utf-8"))
        self.assertNotIn(DEFAULT_ENV_NAME, _screen(TS.INDEX_HTML.read_text(encoding="utf-8")))
        st = access.status({}, True, seats.LEVEL_TEXTS)
        self.assertEqual((st["first_variable"], st["first_set"]), (DEFAULT_ENV_NAME, False))
        self.assertIs(access.status(NoValues([DEFAULT_ENV_NAME]), True, seats.LEVEL_TEXTS)["first_set"], True)
        js = ACCESS_JS.read_text(encoding="utf-8")
        self.assertIn("addRow(st.data.first_variable);", js)

    def test_rows_schema_literal_equals_the_base_constant(self):
        schema = _base({"names": [], "env": {}})["rows_schema"]
        self.assertEqual(access.ROWS_SCHEMA, schema)
        self.assertEqual(ACCESS_PY.read_text(encoding="utf-8").count('"%s"' % schema), 1)
        doc = json.loads(access.rows_document([_row(SET_NAME)]).decode("utf-8"))
        self.assertEqual(doc, {"schema": schema, "rows": [{"name": "row-1", "key_variable": SET_NAME}]})
        states = self.route_states()
        sent = json.loads(states["one_key"]["runs"][0]["stdin"].decode("utf-8"))
        self.assertEqual(sent["schema"], schema)

    def test_ui_ships_no_rows_file_and_no_judge_list(self):
        schema = _base({"names": [], "env": {}})["rows_schema"]
        holders = []
        for path in sorted(ROOT.rglob("*")):
            rel = path.relative_to(ROOT).parts
            if not path.is_file() or rel[0] in ("scratch", ".venv"):
                continue
            data = path.read_bytes()
            if schema.encode("utf-8") in data:
                holders.append(path.relative_to(ROOT).as_posix())
            if path.suffix == ".json":
                doc = json.loads(data.decode("utf-8"))
                self.assertFalse(isinstance(doc, dict) and isinstance(doc.get("rows"), list)
                                 and any(isinstance(r, dict) and "key_variable" in r for r in doc["rows"]), path.name)
                self.assertFalse(isinstance(doc, dict) and isinstance(doc.get("data"), list), path.name)
        self.assertEqual(holders, ["aimui/access.py"])
        table = json.loads(TABLE.read_text(encoding="utf-8"))
        identities = set()
        for release in table["calibrations"]["releases"]:
            for row in release.get("rows", []):
                identities.update((row["identity"], _model_id(row["identity"])))
        identities -= set(OPEN_JUDGES)
        self.assertGreater(len(identities), 15)
        for path in (ACCESS_PY, ACCESS_JS, THIS_FILE):
            text = path.read_text(encoding="utf-8")
            for identity in identities:
                self.assertIsNone(re.search(r"(?<![A-Za-z0-9._@-])%s(?![A-Za-z0-9_@-])" % re.escape(identity), text),
                                  (path.name, identity))
        doc = json.loads(access.rows_document([_row(DEFAULT_ENV_NAME)]).decode("utf-8"))
        self.assertEqual(sorted(doc["rows"][0]), ["key_variable", "name"])
        self.assertIn("if (lines.length === 0) { return {}; }", TS._function(ACCESS_JS.read_text(encoding="utf-8"),
                                                                            "listOf"))

    def test_service_sentence_stands_in_one_ui_file(self):
        text = labels.LABELS["access_service"]
        raw = text.encode("utf-8")
        self.assertEqual((len(raw), hashlib.sha256(raw).hexdigest()), SERVICE_SHA256)
        self.assertEqual([k for k, v in labels.LABELS.items() if v == text], ["access_service"])
        word = re.search(r"[a-z]+\.[a-z]{2,}(?=\W)", text).group(0)
        counts = {}
        for path in sorted(ROOT.rglob("*")):
            rel = path.relative_to(ROOT).parts
            if not path.is_file() or rel[0] in ("scratch", ".venv"):
                continue
            try:
                lines = path.read_text(encoding="utf-8").split("\n")
            except UnicodeDecodeError:
                continue
            n = sum(1 for line in lines if word in line)
            if n:
                counts[path.relative_to(ROOT).as_posix()] = n
        self.assertEqual(counts, SERVICE_WORD_LINES)
        self.assertEqual(TS.LABELS_PY.read_text(encoding="utf-8").count(text), 1)
        for path in (ACCESS_PY, ACCESS_JS, THIS_FILE):
            self.assertNotIn(word, path.read_text(encoding="utf-8"))

    def not_ready_app(self):
        """The app with a stand-in interpreter that runs the real command with numpy hidden, so it exits 5."""
        hide = ("import sys, runpy; sys.modules['numpy'] = None; module = sys.argv[1]; "
                "sys.argv = [module] + sys.argv[2:]; runpy.run_module(module, run_name='__main__')")
        stand_in = TS._program(self.scratch(), "no_numpy_any", "shift 2\nexec '%s' -B -c \"%s\" \"$@\""
                               % (sys.executable, hide))
        app, counting = self.app({"PATH": "/usr/bin:/bin"}, scorer=stand_in)
        return app, counting, stand_in

    def test_reach_not_ready_is_said_at_load(self):
        app, counting, stand_in = self.not_ready_app()
        lv = self.live(app)
        st, status = lv.j("GET", STATUS)
        self.assertEqual(st, 200)
        self.assertIs(status["reach_ready"], False)
        self.assertEqual(status["levels"], list(seats.LEVEL_TEXTS))
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(cfg["labels"]["access_not_ready"], PLANNED["not_ready"])
        body = _states(_plan())[1][1]
        st, err = lv.j("POST", REACH, body)
        self.assertEqual((st, err["error"]["code"]), (503, access.NOT_STARTED))
        self.assertEqual(len(counting.runs), 1)
        self.assertEqual(counting.runs[0]["program"], stand_in)
        html = TS.INDEX_HTML.read_text(encoding="utf-8")
        screen = _screen(html)
        self.assertIn('<h2 id="accessHeading" data-label="access_heading"></h2>\n    '
                      '<p id="accessNotReady" data-label="access_not_ready" hidden></p>', screen)
        self.assertIn('<button id="accessShow" type="button" data-label="access_show" disabled hidden></button>', screen)
        src = ACCESS_JS.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(\w+)\.disabled = false", src), ["show"])
        self.assertEqual(sorted(re.findall(r'.*byId\("accessShow"\).*', src)),
                         sorted(['        byId("accessShow").hidden = false;',
                                 '  byId("accessShow").addEventListener("click", askReach);',
                                 '    var show = byId("accessShow");']))
        self.assertIn('var show = byId("accessShow");', TS._function(src, "showState"))
        branch = TS._block(src, src.index('if (A.ready && byId("accessLevel").value !== "")'))
        self.assertIn("show.disabled = false;", branch)
        self.assertEqual(re.findall(r"A\.ready = [^;]*;", src), ["A.ready = st.data.reach_ready === true;"])
        self.assertEqual(src.count('"%s"' % REACH), 1)
        ask = TS._function(src, "askReach")
        self.assertIn('"%s"' % REACH, ask)
        self.assertEqual(TS._first_statement(ask), "if (!A.ready) { return; }")
        self.assertIn('byId("accessNotReady").hidden = false;', src)

    def test_reach_not_ready_hides_what_it_cannot_show(self):
        app, counting, _stand_in = self.not_ready_app()
        lv = self.live(app)
        st, status = lv.j("GET", STATUS)
        self.assertEqual(st, 200)
        self.assertIs(status["reach_ready"], False)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        for word in ("intro", "not_set", "cannot_tell", "way_none_off"):
            self.assertEqual(TS._fill(cfg["labels"]["access_" + word], EXAMPLE_FILL.get(word, {})), PLANNED[word], word)
        self.assertEqual(counting.runs, [])
        # The page file: the six elements carry hidden, "Show" stays off, and the variant stands under the heading of
        # the no-key way, directly after the paragraph it stands in for.
        html = TS.INDEX_HTML.read_text(encoding="utf-8")
        screen = _screen(html)
        for name in SHOWN_WHEN_READY + SHOWN_WHEN_NOT_READY:
            tag = re.findall(r'<\w+ id="%s"[^>]*>' % name, html)
            self.assertEqual(len(tag), 1, name)
            self.assertIn(" hidden", tag[0], name)
        self.assertIn('<button id="accessShow" type="button" data-label="access_show" disabled hidden>', screen)
        self.assertIn('<h3 id="accessWayNone" data-label="access_way_none"></h3>\n'
                      '    <p id="accessWayNoneNote" data-label="access_way_none_note" hidden></p>\n'
                      '    <p id="accessWayNoneOff" data-label="access_way_none_off" hidden></p>\n', screen)
        ask = screen[screen.index('<p id="accessAsk" hidden>'):]
        ask = ask[:ask.index("</p>")]
        for part in ('<select id="accessLevel"', 'data-label="access_choose_level"', 'data-label="access_as_of"',
                     '<input id="accessAsOf"'):
            self.assertEqual(ask.count(part), 1, part)
        self.assertEqual(screen.count("<select"), 1)
        self.assertEqual(screen.count('data-label="access_as_of"'), 1)
        self.assertNotIn('id="accessPointer"', screen)
        # The page script: each element is shown in one place only, in the branch of its state.
        src = ACCESS_JS.read_text(encoding="utf-8")
        status_cb = TS._block(src, src.index('call("GET", "%s").then(function (st) {' % STATUS))
        self.assertEqual(TS._first_statement(status_cb), "if (st.status !== 200 || !st.data) { return; }")
        start = status_cb.index("if (st.data.reach_ready === true) {")
        ready = TS._block(status_cb, start)
        other = TS._block(status_cb, status_cb.index("} else {", start + len(ready) - 1))
        self.assertEqual(re.findall(r"\.hidden\b[^;]*;", src), [".hidden = false;"] * 7)
        for name in SHOWN_WHEN_READY:
            statement = 'byId("%s").hidden = false;' % name
            self.assertEqual(src.count('byId("%s").hidden' % name), 1, name)
            self.assertEqual(ready.count(statement), 1, name)
        for name in SHOWN_WHEN_NOT_READY:
            statement = 'byId("%s").hidden = false;' % name
            self.assertEqual(src.count('byId("%s").hidden' % name), 1, name)
            self.assertEqual(other.count(statement), 1, name)
        # The what-if boxes: A.ready is set from the status answer before row 1 is made, and every box is made and
        # reset off while reach is not ready; only rule (a) turns a box off otherwise.
        self.assertLess(status_cb.index("A.ready = st.data.reach_ready === true;"),
                        status_cb.index("addRow(st.data.first_variable);"))
        settings = re.findall(r"box\.disabled = ([^;]*);", src)
        self.assertEqual(sorted(settings), ["!A.ready", "!A.ready", "true"])
        add = TS._function(src, "addRow")
        self.assertIn('box.setAttribute("data-field", "box");\n    box.disabled = !A.ready;', add)
        self.assertIn('name.addEventListener("input", function () { presence.textContent = ""; box.disabled = !A.ready; });',
                      add)
        presence = TS._function(src, "showPresence")
        rule_a = TS._block(presence, presence.index('if (letter === "s")'))
        self.assertIn("box.disabled = true;", rule_a)
        self.assertNotIn("box.disabled", src.replace(add, "").replace(rule_a, ""))

    def test_access_screen_follows_the_token_rule(self):
        html = TS.INDEX_HTML.read_text(encoding="utf-8")
        screen = _screen(html)
        offenders = []
        for name, text in (("access.py", ACCESS_PY.read_text(encoding="utf-8")),
                           ("access.js", ACCESS_JS.read_text(encoding="utf-8")), ("screen", screen),
                           ("labels.py", TS.LABELS_PY.read_text(encoding="utf-8")),
                           ("server.py", SERVER_PY.read_text(encoding="utf-8")),
                           ("app.js", TS.APP_JS.read_text(encoding="utf-8")),
                           ("README.md", TS.README.read_text(encoding="utf-8"))):
            for tok in (t.rstrip(".") for t in TS.TOKEN.findall(text)):
                if any(ch.isdigit() for ch in tok) and tok not in OPEN_JUDGES:
                    offenders.append((name, tok))
        self.assertEqual(offenders, [])
        ids = re.findall(r'id="([^"]*)"', screen)
        self.assertTrue(ids)
        for name in ids:
            self.assertRegex(name, r"^access[A-Z][A-Za-z]*$")
        js = ACCESS_JS.read_text(encoding="utf-8")
        outside = sorted(set(name for name in re.findall(r'byId\("([^"]*)"\)', js) if 'id="%s"' % name not in screen))
        self.assertEqual(outside, ["accessPointer"])
        wizard = html[html.index('<section class="screen" data-screen="0"'):]
        wizard = wizard[:wizard.index("</section>")]
        self.assertEqual(html.count('id="accessPointer"'), 1)
        self.assertIn('<p id="accessPointer" data-label="access_pointer" hidden></p>', wizard)
        for key in re.findall(r'data-label="([^"]*)"', screen) + ["access_pointer"]:
            self.assertIn(key, labels.LABELS)
            self.assertTrue(key.startswith("access_"), key)
        for key in set(re.findall(r"\bL\.(\w+)", js) + re.findall(r"A\.labels\.(\w+)", js)):
            self.assertIn(key, labels.LABELS)
        self.assertEqual(html.count('<section id="accessScreen"'), 1)
        self.assertLess(html.index("</section>", html.index('<section id="seatPanel"')),
                        html.index('<section id="accessScreen"'))
        self.assertLess(html.index('<section id="accessScreen"'), html.index('<ol id="steps"'))

    def test_readme_keys_line_names_a_screen_that_exists(self):
        length, digest = ROOT_KEYS_LINE_SHA256
        lines = [line for line in (TREE / "README.md").read_text(encoding="utf-8").split("\n")
                 if len(line.encode("utf-8")) == length and hashlib.sha256(line.encode("utf-8")).hexdigest() == digest]
        self.assertEqual(len(lines), 1)
        self.assertIn("The " + labels.LABELS["access_heading"] + " screen", lines[0])
        html = TS.INDEX_HTML.read_text(encoding="utf-8")
        self.assertEqual(html.count('<section id="accessScreen" aria-labelledby="accessHeading">'), 1)
        self.assertIn('<h2 id="accessHeading" data-label="access_heading"></h2>', _screen(html))
        self.assertIn(PLANNED["readme_screen"], TS.README.read_text(encoding="utf-8").split("\n"))

    def test_what_if_box_counts_a_row_and_says_so(self):
        plan = _plan()
        log = []
        app, counting = self.app({SET_NAME: MARKER, "PATH": "/usr/bin:/bin"}, log=log)
        lv = self.live(app)
        body = {"level": LEVEL, "as_of": plan["as_of"],
                "rows": [_row(SET_NAME, True), _row(OTHER_NAME, True), _row(THIRD_NAME, False)]}
        st, hd, raw = self.reach(lv, body)
        self.assertEqual((st, hd[HEADER]), (200, "swn"))
        args = counting.runs[-1]["args"]
        self.assertEqual(args[args.index("--keys") + 1], "1,2")
        doc = json.loads(raw.decode("utf-8"))
        self.assertEqual([r["key_set"] for r in doc["rows"]], [True, True, False])
        for one, letters, keys in (([_row(SET_NAME, True)], "s", "1"), ([_row(THIRD_NAME, False)], "n", "none"),
                                   ([_row(OTHER_NAME, True)], "w", "1")):
            st, hd, raw = self.reach(lv, dict(body, rows=one))
            self.assertEqual((st, hd[HEADER]), (200, letters))
            args = counting.runs[-1]["args"]
            self.assertEqual(args[args.index("--keys") + 1], keys)
        for answer in lv.bodies:
            self.assertNotIn(MARKER.encode("utf-8"), answer)
        self.assertNotIn(MARKER, "\n".join(log))
        for run in counting.runs:
            self.assertNotIn(MARKER, json.dumps(run["args"]) + json.dumps(run["env"]))
            self.assertNotIn(MARKER.encode("utf-8"), run["stdin"])
        self.assertEqual(access.presence([SET_NAME, OTHER_NAME], NoValues([SET_NAME])), (True, False))
        self.assertEqual(access.letters((True, False, False), (False, True, False)), "swn")
        self.assertEqual(access.keys_flag((False,), (False,)), "none")
        js = ACCESS_JS.read_text(encoding="utf-8")
        presence = TS._function(js, "showPresence")
        branch = TS._block(presence, presence.index('if (letter === "s")'))
        self.assertIn("out.textContent = fill(L.access_set, { variable: A.sent[i] });", branch)
        self.assertIn("box.checked = false;", branch)
        self.assertIn("box.disabled = true;", branch)
        self.assertIn('} else if (letter === "w") {\n        out.textContent = fill(L.access_counted, { row: i + 1 });',
                      presence)
        self.assertIn('} else if (letter === "n") {\n        out.textContent = fill(L.access_not_set, { variable: A.sent[i] });',
                      presence)
        # Row i reads the letter at position i of the header and the variable name at position i of the request.
        self.assertIn("rowsOf().forEach(function (tr, i) {\n      var letter = letters.charAt(i);\n"
                      '      var out = field(tr, "presence");\n      var box = field(tr, "box");', presence)
        self.assertEqual(presence.count("charAt("), 1)
        self.assertEqual(re.findall(r"A\.sent\[[^\]]*\]", presence), ["A.sent[i]", "A.sent[i]"])
        ask = TS._function(js, "askReach")
        kept = "A.sent = request.rows.map(function (row) { return row.key_variable; });"
        self.assertIn(kept, ask)
        self.assertLess(ask.index("var request = buildRequest();"), ask.index(kept))
        self.assertLess(ask.index(kept), ask.index('call("POST", "%s", request)' % REACH))
        self.assertEqual(sorted(re.findall(r"A\.sent = .*", js)), sorted(["A.sent = [st.data.first_variable];", kept]))
        status = TS._block(js, js.index('call("GET", "%s").then(function (st) {' % STATUS))
        self.assertLess(status.index("A.sent = [st.data.first_variable];"),
                        status.index('showPresence(st.data.first_set === true ? "s" : "n");'))
        self.assertIn('showPresence(st.data.first_set === true ? "s" : "n");', js)
        self.assertIn("showPresence(res.presence || \"\");", ask)
        self.assertLess(ask.index("showPresence(res.presence"), ask.index("showDocument(res.data);"))
        self.assertIn("res.presence = resp.headers.get(\"X-AIM-Presence\");",
                      TS._function(TS.APP_JS.read_text(encoding="utf-8"), "call"))

    def test_row_names_are_built_from_the_row_number(self):
        plan = _plan()
        long_name = _aim("LONG" * 12)
        self.assertGreater(len(long_name), 40)
        app, counting = self.app(_environ())
        lv = self.live(app)
        body = {"level": LEVEL, "as_of": plan["as_of"],
                "rows": [_row(SET_NAME, judges=[plan["first"].identity]), _row(SET_NAME), _row(long_name)]}
        st, hd, raw = self.reach(lv, body)
        self.assertEqual(st, 200)
        sent = json.loads(counting.runs[0]["stdin"].decode("utf-8"))
        names = ["row-1", "row-2", "row-3"]
        self.assertEqual([r["name"] for r in sent["rows"]], names)
        doc = json.loads(raw.decode("utf-8"))
        self.assertEqual([r["name"] for r in doc["rows"]], names)
        self.assertNotIn(access.REFUSED, raw.decode("utf-8"))
        js = ACCESS_JS.read_text(encoding="utf-8")
        build = TS._function(js, "buildRequest")
        self.assertEqual(TS._first_statement(build), "pruneRows();")
        prune = TS._function(js, "pruneRows")
        self.assertIn('if (i > 0 && field(tr, "name").value === "" && field(tr, "list").value === "" && '
                      '!field(tr, "box").checked) {', prune)
        self.assertIn('rowsOf().forEach(function (tr, i) { field(tr, "number").textContent = String(i + 1); });', prune)
        self.assertLess(prune.index("removeChild"), prune.index("String(i + 1)"))
        self.assertIn('byId("accessAddRow").disabled = rowsOf().length >= MAX_ROWS;', prune)
        handler = TS._block(js, js.index('byId("accessAddRow").addEventListener("click", function () {'))
        self.assertIn('if (rowsOf().length >= MAX_ROWS) { byId("accessAddRow").disabled = true; }', handler)
        self.assertIn("var MAX_ROWS = %d;" % _base({"names": [], "env": {}})["max_rows"], js)
        self.assertNotIn("remove", handler.lower())

    def test_access_routes_refuse_a_foreign_host_and_origin(self):
        spy = SpyEnviron()
        app, counting = self.app(spy, keyholder=KeyHolder(environ={}))
        lv = self.live(app)
        body = _states(_plan())[1][1]
        st, err = lv.j("GET", STATUS, headers={"Host": "evil.example"})
        self.assertEqual((st, err["error"]["code"]), (403, "FORBIDDEN"))
        st, err = lv.j("POST", REACH, body, headers={"Origin": "http://evil.example"})
        self.assertEqual((st, err["error"]["code"]), (403, "FORBIDDEN"))
        st, err = lv.j("POST", REACH, body, headers={"Host": "evil.example"})
        self.assertEqual((st, err["error"]["code"]), (403, "FORBIDDEN"))
        self.assertEqual(counting.runs, [])
        self.assertEqual(spy.used, [])

    def test_access_screen_sentences_equal_the_planned_text(self):
        for word, text in PLANNED.items():
            if word in README_KEYS:
                continue
            self.assertEqual(TS._fill(_label(word), EXAMPLE_FILL.get(word, {})), text, word)
        readme = TS.README.read_text(encoding="utf-8").split("\n")
        for word in README_KEYS:
            line = ("    " if word in README_COMMANDS else "") + PLANNED[word]
            self.assertEqual(readme.count(line), 1, word)
        self.assertLess(readme.index("## Keys"), readme.index(PLANNED["readme_screen"]))
        self.assertEqual(readme.index(PLANNED["readme_screen"]) + 2, readme.index(PLANNED["readme_help"]))
        commands = ["    " + PLANNED[word] for word in README_COMMANDS]
        self.assertEqual([line for line in readme if "tests/run_all.py" in line], commands)
        self.assertEqual(readme.index(commands[1]) + 2, readme.index(PLANNED["readme_numpy"]))
        for word in README_COMMANDS:
            self.assertEqual(re.findall(r"\b([A-Z][A-Z_]*)=/path/to/python3 ", PLANNED[word]), [seats.SCORER_VARIABLE])
        self.assertIn("`/path/to/python3`", PLANNED["readme_numpy"])
        command = re.search(r"`(python3 [^`]*)`", PLANNED["readme_help"]).group(1).split(" ")
        out = subprocess.run([sys.executable] + command[1:], capture_output=True, cwd=str(TREE),
                             env=dict(TS.CHILD_ENV), timeout=120)
        self.assertEqual(out.returncode, 0)
        length, digest = LISTING_HELP_SHA256
        found = [line for line in out.stdout.decode("utf-8").split("\n")
                 if len(line.encode("utf-8")) == length and hashlib.sha256(line.encode("utf-8")).hexdigest() == digest]
        self.assertEqual(len(found), 1)
        html = TS.INDEX_HTML.read_text(encoding="utf-8")
        wizard = html[html.index('<section class="screen" data-screen="0"'):]
        self.assertIn('<p data-label="key_screen_note"></p>\n    <p id="accessPointer" data-label="access_pointer" hidden></p>',
                      wizard)
        screen = _screen(html)
        self.assertEqual(re.findall(r'data-label="access_(\w+)"', screen),
                         ["heading", "not_ready", "intro", "ways", "way_one", "service", "way_one_note", "way_more",
                          "way_more_note", "way_none", "way_none_note", "way_none_off", "choose_level", "as_of",
                          "list_help", "listing_note", "add_row", "show", "cannot_tell"])
        placed = ("accessLevel", "accessAsOf", "accessRows", "accessShow", "accessFormMsg", "accessResult", "accessJudges",
                  "accessMcpkNote", "accessCannotTell")
        self.assertEqual([i for i in re.findall(r'id="(\w+)"', screen) if i in placed], list(placed))
        self.assertIn('head(byId("accessRowsHead"), A.labels.access_rows_head);', ACCESS_JS.read_text(encoding="utf-8"))
        plan = _plan()
        app, counting = self.app(_environ())
        lv = self.live(app)
        body = {"level": LEVEL, "as_of": plan["as_of"], "rows": [_row(SET_NAME), _row(MARKER)]}
        err = self.refused(self.reach(lv, body))
        self.assertEqual((err["message"], err["row"]), (PLANNED["bad_name"], 2))
        err = self.refused(self.reach(lv, dict(body, rows=[_row(SET_NAME)], as_of=MARKER)))
        self.assertEqual(err["message"], PLANNED["bad_time"])
        st, cfg = lv.j("GET", "/api/config")
        for word in PLANNED:
            if word not in README_KEYS and word not in REFUSAL_KEYS:
                self.assertEqual(TS._fill(cfg["labels"]["access_" + word], EXAMPLE_FILL.get(word, {})), PLANNED[word])
        self.assertEqual(counting.runs, [])

    def test_access_levels_come_from_the_status_route(self):
        app, counting = self.app({})
        self.assertEqual(app.access_status()["levels"], list(seats.LEVEL_TEXTS))
        self.assertEqual(SERVER_PY.read_text(encoding="utf-8").count("LEVEL_TEXTS, self.seats.root())"), 1)
        lv = self.live(app)
        body = _states(_plan())[1][1]
        for value in ("", "L" + LEVEL, LEVEL + ".0", " " + LEVEL, 8):
            st, err = lv.j("POST", REACH, dict(body, level=value))
            self.assertEqual((st, err["error"]["code"]), (400, "BAD_REQUEST"), value)
        self.assertEqual(counting.runs, [])
        html = TS.INDEX_HTML.read_text(encoding="utf-8")
        select = _screen(html)[_screen(html).index('<select id="accessLevel"'):]
        select = select[:select.index("</select>")]
        self.assertEqual(re.findall(r"<option[^>]*>", select), ['<option value="" data-label="access_choose_level">'])
        js = ACCESS_JS.read_text(encoding="utf-8")
        self.assertIn("fillLevels(st.data.levels);", js)
        fill = TS._function(js, "fillLevels")
        self.assertIn('var option = make("option", "L" + text);', fill)
        self.assertIn("option.value = text;", fill)
        self.assertIsNone(re.search(r"\b8\b\D{1,12}\b9\b\D{1,12}\b10\b", js + ACCESS_PY.read_text(encoding="utf-8")))

    def test_one_line_that_ends_in_json_is_sent_as_a_listing(self):
        js = ACCESS_JS.read_text(encoding="utf-8")
        self.assertEqual(js.count("/\\.json$/"), 1)
        rule = TS._function(js, "listOf")
        self.assertIn('var lines = text.split("\\n").filter(function (one) { return one !== ""; });', rule)
        self.assertIn("if (lines.length === 0) { return {}; }", rule)
        self.assertIn("if (lines.length === 1 && /\\.json$/.test(lines[0])) { return { listing: lines[0] }; }", rule)
        self.assertIn("return { judges: lines };", rule)
        self.assertIn("var list = listOf(field(tr, \"list\").value);", TS._function(js, "buildRequest"))
        table = json.loads(TABLE.read_text(encoding="utf-8"))
        identities = [row["identity"] for release in table["calibrations"]["releases"] for row in release.get("rows", [])]
        self.assertGreater(len(identities), 15)
        self.assertEqual([i for i in identities if i.endswith(".json")], [])
        plan = _plan()
        folder = Path(self.scratch())
        listing = folder / "listing.json"
        listing.write_text(json.dumps({"data": [{"id": _model_id(plan["second"].identity)}]}), encoding="utf-8")
        app, counting = self.app({SET_NAME: MARKER, OTHER_NAME: MARKER})
        lv = self.live(app)
        body = {"level": LEVEL, "as_of": plan["as_of"],
                "rows": [_row(SET_NAME, judges=[plan["first"].identity]), _row(OTHER_NAME, listing=str(listing))]}
        st, hd, raw = self.reach(lv, body)
        self.assertEqual(st, 200)
        sent = json.loads(counting.runs[0]["stdin"].decode("utf-8"))["rows"]
        self.assertEqual((sent[0]["judges"], sent[1]["listing"]), ([plan["first"].identity], str(listing)))
        self.assertEqual([sorted(r) for r in sent], [["judges", "key_variable", "name"], ["key_variable", "listing", "name"]])
        doc = json.loads(raw.decode("utf-8"))
        self.assertEqual([r["list_form"] for r in doc["rows"]], ["judges", "listing"])
        st, err = lv.j("POST", REACH, dict(body, rows=[_row(SET_NAME, judges=[], listing=str(listing))]))
        self.assertEqual((st, err["error"]["code"]), (400, access.REFUSED))
        self.assertEqual(len(counting.runs), 1)

    def test_instant_rule_equals_the_command_rule(self):
        plan = _plan()
        z_text = plan["as_of"]
        offset = _instant(z_text).astimezone(timezone(timedelta(hours=8))).isoformat()
        no_zone = _instant(z_text).replace(tzinfo=None).isoformat()
        texts = [z_text, offset, no_zone, z_text[:10], "", MARKER]
        ui = [access.instant_ok(t) for t in texts]
        self.assertEqual(ui, [True, True, False, False, False, False])
        for text, ok in zip(texts, ui):
            rc, out, err = _command(["--level", LEVEL, "--as-of", text, "--keys", "none", "--format", "json"])
            self.assertNotEqual(rc, access.NO_NUMPY_EXIT, "the scorer interpreter has no numpy")
            self.assertEqual(rc != access.ARGS_EXIT, ok, text)
            self.assertNotIn(MARKER.encode("utf-8"), err)
        app, counting = self.app(_environ())
        lv = self.live(app)
        for text in [t for t, ok in zip(texts, ui) if not ok]:
            answer = self.reach(lv, {"level": LEVEL, "as_of": text, "rows": [_row(SET_NAME)]})
            err = self.refused(answer)
            self.assertEqual(err["message"], PLANNED["bad_time"])
            if text:
                self.assertNotIn(text, answer[2].decode("utf-8"))
        self.assertEqual(counting.runs, [])
        self.assertNotIn("Date", ACCESS_JS.read_text(encoding="utf-8"))
        self.assertNotIn("performance.now", ACCESS_JS.read_text(encoding="utf-8"))
        tree = ast.parse(ACCESS_PY.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        imported = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        for word in ("time", "date"):
            self.assertNotIn(word, names | imported)
        for word in ("now", "today", "utcnow", "monotonic", "perf_counter", "time"):
            self.assertNotIn(word, attrs)
        self.assertEqual([n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                          and isinstance(n.value, ast.Name) and n.value.id == "datetime"], ["fromisoformat"])


if __name__ == "__main__":
    unittest.main()
