# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the start-up messages and of the words of the mock wizard. Run them with the command in
ui/README.md (Tests). The suite has no browser: where a test reads the source of the page script, what a browser
shows is inferred from that source."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import contextlib
import errno
import hashlib
import http.client
import json
import io
import os
import re
import selectors
import socket
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aimui import keystore, labels  # noqa: E402
from aimui import __main__ as start  # noqa: E402
from aimui.adapter import MockProvider  # noqa: E402
from aimui.judges import OPEN_JUDGES  # noqa: E402
from aimui.server import App  # noqa: E402

APP_JS = ROOT / "static" / "app.js"
INDEX_HTML = ROOT / "static" / "index.html"
CHILD_ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY}
ENV_VALUE = "placeholder_env_text"
PASTED_TEXT = "placeholder_pasted_text"
SECOND_NAME = "AIM_EXAMPLE_API_KEY"
RANGE_SIZE = 21
MOVED_RANGE = ("import sys; from aimui import __main__ as m; m.DEFAULT_PORT = int(sys.argv[1]); "
               "m.LAST_PORT = int(sys.argv[2]); sys.exit(m.main([]))")

PLANNED = {
    "port_moved": "Port 8765 is in use, so this app started on port 8766. Open the address shown on the next line.",
    "app_gone": "This page cannot reach the app. It may have stopped. Start it again, then open the address it prints.",
    "port_taken": "Port 9000 is in use. Start the app again with another port, for example --port 9001.",
    "start_line": "XLNC AIM Deploy local app. Open http://127.0.0.1:8765/#token=TOKEN Live mode: when you start a run, the text you enter is sent to the judge provider you choose, using your key.",
    "start_line_mock": "XLNC AIM Deploy local app. Open http://127.0.0.1:8765/#token=TOKEN Demo mode: nothing leaves this computer.",
    "description": "XLNC AIM Deploy local app (early preview)",
    "key_heading": "Mock wizard: the key is not used",
    "key_note": "This wizard uses made-up replies. It asks for a key only to show where one would go. You do not need a real key here: any text of 8 to 512 printable characters with no spaces is accepted. Only its length and characters are checked. It is not tested with any service and it does not leave this computer. What you enter is held in memory only, is never saved to disk, and is never shown again.",
    "judge_caption": "The three judges of this mock wizard",
    "judge_not_offered": "That judge is not offered by this mock wizard right now.",
    "variable_unusable": "No usable key was found in that variable. The variable must be set before this app starts, and must hold 8 to 512 printable characters with no spaces. Nothing was changed.",
    "key_unusable": "That text cannot be used as a key. A key here is 8 to 512 printable characters with no spaces.",
    "calls_note": "4 mock reads will be made. Nothing leaves this computer and nothing is billed.",
    "reads_note": "Default 4, up to 40. Mock reads that fail are shown and counted toward the cap.",
    "failed_reads_note": "Failed, truncated, timed-out, or unavailable reads are logged transparently and do not count toward the usable-reads cap.",
    "run_canceled": "Run canceled after 2 mock reads. Nothing left this computer.",
    "key_in_memory": "Key held in memory (not tested)",
    "key_in_variable": "Key found in the variable AIM_EXAMPLE_API_KEY. This mock wizard sends it nowhere and does not test it.",
    "made_up_button": "Use a made-up key",
    "made_up_set": "Made-up key set (this session)",
    "pasted_forgotten": "Pasted key forgotten.",
    "variable_still_set": "The key in AIM_EXAMPLE_API_KEY is still available to this app. To remove it, unset that variable in your terminal and restart the app.",
    "why_key": "Set a key to continue. A made-up key works: this wizard is a mock.",
    "why_choices": "Pick a level, a judge and a severity to continue.",
    "why_text": "Add a text to continue.",
    "no_key": "Set a key first. A made-up key works: this wizard is a mock. The key is never shown.",
    "listing_failed": "The mock list of judges couldn't be read. Nothing was run. Try again in a moment.",
}
EXAMPLE_VALUES = {
    "port_moved": ("8765", "8766"),
    "port_taken": ("9000", "9001"),
    "start_line": ("8765",),
    "start_line_mock": ("8765",),
    "calls_note": ("4",),
    "reads_note": ("4", "40"),
    "run_canceled": ("2",),
    "key_in_variable": ("AIM_EXAMPLE_API_KEY",),
    "variable_still_set": ("AIM_EXAMPLE_API_KEY",),
}
MADE_UP_SHA256 = "0723afe3cd5ebe5dca12363005b33b99a46c0d81b3a551c8c11b5a169e66dc7b"
OLD_TEXT_SHA256 = (
    (45, "8155fae7a0094d7c8ef180a4ac3bc382e075daea985157d7338415846784ae1e"),
    (87, "e91c45591427ef0a78d640a78aa7ffe5ecef871b9fcf02dcbee0f1519499c018"),
    (31, "c8ee774709c19a44237d39a21c1f835c3fbbde8a94d0fd6c994d0c3b7bf3aad9"),
    (97, "2a5fa3432e8f88de7726ebaac5c5dbf5fbe3bdcdff635cb9636cddc7458ef3bb"),
    (48, "1017700e9e1262ecb1e38b52632f930214093297d19536a94ae9d75291e661c3"),
    (68, "d1741ff31d897602fa56129a4257b97d0bafcdb6d0217848d905482f5773ab8c"),
    (53, "e84cd9e6d5cc657704e1f25627c72b07b91f8028cddbb97832f00fdfe8e55148"),
    (34, "ce1693df8371f78d08ad93fc67e27fbac89653b2f2618f3c7ed0d066966ac73b"),
    (62, "f6d3aa08b7da6e8a62b2e9fd964dfa7e9525c447825f0e0a680668a964464b15"),
    (86, "c107f66ed818297a450ea914374d40b38f8c38f74d162845e34bd0a3d76f4994"),
    (34, "434b12e7f833787050243350dc17d59b4ef6b1204bc56c9704fb88bcdc4b7e9e"),
    (60, "872d47b6b46ec8223b39c430f5655538c8ceb5edc46d6135f3a700e66c5e0898"),
    (63, "984c95a3001ad05f887a21401219be73df0f8b53f47c18634e9986d75ec52fcc"),
    (44, "245c81e52a60507f5fdf52dad71b8779c0142a99c93d8811baa0b9bce9193b61"),
)
PROSE_SHA256 = (
    ("static/index.html", 543, "8e457f6fa6da24df1b8860ae7985344bb024c23a3d0822b6ca6ad176edb0972f"),
    ("static/index.html", 50, "949c6f3d4ff9d45e058b648d07974bbb7bf8cfecde994d9284f2b9dee30e191d"),
    ("aimui/labels.py", 67, "b933e55a003b3bebbd9a10cdcff1771662953a1b6f4086ac1222687367c61ff6"),
    ("aimui/labels.py", 18, "769f812f1f6f88eac736048da31bd65a59ca303fc230cf9cb1f04eac32c5bc33"),
    ("README.md", 321, "9e591c1b3f3e88cc939e94cb009d84a08f065fae688dfa2a007d0bac4912b91a"),
    ("README.md", 68, "c746c7ba9670d37816b9906c5d2bb7c6c65d9a8594ee09997bf6ff07e4b068a4"),
    ("README.md", 65, "49b3aa9bf73b7a64cac95fc733cd8ba4de61a7677312a4e185ad9ac67f406a3a"),
    ("README.md", 99, "499867a1a5df1a2ed76449b876c71283b0d9783547b33d0cb4c864473dc83bb4"),
)


def _fill(name, values):
    """The planned text of name with its example values replaced by the given values, in one pass."""
    mapping = dict(zip(EXAMPLE_VALUES[name], values))
    pattern = "|".join(r"\b%s\b" % re.escape(v) for v in sorted(mapping, key=len, reverse=True))
    return re.sub(pattern, lambda m: mapping[m.group(0)], PLANNED[name])


def _fixed_parts(name):
    """The parts of the planned text that stand between its example values."""
    if name not in EXAMPLE_VALUES:
        return [PLANNED[name]]
    pattern = "|".join(r"\b%s\b" % re.escape(v) for v in EXAMPLE_VALUES[name])
    return [p for p in re.split(pattern, PLANNED[name]) if p]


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
    raise AssertionError("no matching brace")


def _handler(src, element):
    """The body of the click handler of the page element with this id."""
    return _block(src, src.index('byId("%s").addEventListener' % element))


def _made_up_text():
    found = re.findall(r'var MADE_UP_KEY = "([^"]*)";', APP_JS.read_text(encoding="utf-8"))
    if len(found) != 1:
        raise AssertionError("the page script must set the made-up key once")
    return found[0]


def _free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _hold_ports(count):
    """Hold count ports in a row on 127.0.0.1; the first is one the system gives as free."""
    for _ in range(30):
        first = _free_port()
        if first + count > 65535:
            continue
        held = []
        try:
            for port in range(first, first + count):
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                held.append(s)
                s.bind(("127.0.0.1", port))
                s.listen(1)
            return first, held
        except OSError:
            for s in held:
                s.close()
    raise AssertionError("no free ports in a row")


def _child(args):
    return [sys.executable, "-B", "-m", "aimui"] + list(args)


def _first_two_lines(proc, count=2):
    """The first two lines the child writes on standard output (count lines when count is given), read without a
    clock."""
    got = b""
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    for _ in range(60):
        if got.count(b"\n") >= count:
            break
        if sel.select(timeout=1.0):
            chunk = os.read(proc.stdout.fileno(), 4096)
            if not chunk:
                break
            got += chunk
        elif proc.poll() is not None:
            break
    sel.close()
    return got


def _wait_done(app, job_id):
    job = app.jobs.get(job_id)
    job.thread.join(30)
    return job.snapshot()


def _good_run(**over):
    body = {"level": "L10", "judge": OPEN_JUDGES[0], "severity": 0.5, "text": "A short text to rate.", "reads": 3}
    body.update(over)
    return body


class TestWizardText(unittest.TestCase):
    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def test_taken_port_prints_one_sentence_and_no_traceback(self):
        held = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(held.close)
        held.bind(("127.0.0.1", 0))
        held.listen(1)
        port = held.getsockname()[1]
        out = subprocess.run(_child(["--port", str(port)]), cwd=str(ROOT), env=CHILD_ENV, capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(out.stderr, _fill("port_taken", (str(port), str(port + 1))) + "\n")
        self.assertEqual(out.stdout, "")
        self.assertNotIn("Traceback", out.stdout + out.stderr)

        out = subprocess.run(_child(["--port", "70000"]), cwd=str(ROOT), env=CHILD_ENV, capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(out.returncode, 2)
        self.assertEqual(out.stdout, "")
        self.assertNotIn("Traceback", out.stderr)

        default = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.addCleanup(default.close)
        default.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            default.bind(("127.0.0.1", start.DEFAULT_PORT))
            default.listen(1)
        except OSError:
            pass  # another program holds the default port already, which is the case under test
        proc = subprocess.Popen(_child([]), cwd=str(ROOT), env=CHILD_ENV, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        got = b""
        try:
            got = _first_two_lines(proc)
            shown, token = test_stub.split_token(got.decode("utf-8"))
            lines = shown.split("\n")[:2]
            self.assertEqual(got.count(b"\n"), 2, lines)
            found = lines[1].partition("http://127.0.0.1:")[2].split("/", 1)[0]
            self.assertTrue(found.isdigit(), lines)
            used = int(found)
            self.assertNotEqual(used, start.DEFAULT_PORT)
            self.assertEqual(lines[0], _fill("port_moved", (str(start.DEFAULT_PORT), str(used))))
            self.assertEqual(lines[1], _fill("start_line", (str(used),)))
            conn = http.client.HTTPConnection("127.0.0.1", used, timeout=10)
            conn.request("GET", "/api/config", headers={"Host": "127.0.0.1:%d" % used,
                                                   test_stub.SESSION_HEADER: token or ""})
            resp = conn.getresponse()
            resp.read()
            conn.close()
            self.assertEqual(resp.status, 200)
        finally:
            proc.terminate()
            rest_out, rest_err = proc.communicate(timeout=30)
        self.assertNotIn(b"Traceback", got + rest_out + rest_err)

        self.assertEqual((start.DEFAULT_PORT, start.LAST_PORT - start.DEFAULT_PORT + 1), (8765, RANGE_SIZE))
        first, block = _hold_ports(RANGE_SIZE)
        for s in block:
            self.addCleanup(s.close)
        last = first + RANGE_SIZE - 1
        moved = [sys.executable, "-B", "-c", MOVED_RANGE, str(first), str(last)]
        out = subprocess.run(moved, cwd=str(ROOT), env=CHILD_ENV, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 1)
        self.assertEqual(out.stderr, _fill("port_taken", (str(first), str(last + 1))) + "\n")
        self.assertEqual(out.stdout, "")
        self.assertNotIn("Traceback", out.stdout + out.stderr)

        block[-1].close()
        proc = subprocess.Popen(moved, cwd=str(ROOT), env=CHILD_ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        got = b""
        try:
            got = _first_two_lines(proc)
            shown, token = test_stub.split_token(got.decode("utf-8"))
            lines = shown.split("\n")[:2]
            self.assertEqual(lines, [_fill("port_moved", (str(first), str(last))),
                                     _fill("start_line", (str(last),))])
        finally:
            proc.terminate()
            rest_out, rest_err = proc.communicate(timeout=30)
        self.assertNotIn(b"Traceback", got + rest_out + rest_err)

        block[0].close()
        proc = subprocess.Popen(moved, cwd=str(ROOT), env=CHILD_ENV, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        got = b""
        try:
            got = _first_two_lines(proc, 1)
            self.assertEqual(test_stub.split_token(got.decode("utf-8"))[0], _fill("start_line", (str(first),)) + "\n")
        finally:
            proc.terminate()
            rest_out, rest_err = proc.communicate(timeout=30)
        self.assertEqual(rest_out, b"")
        self.assertNotIn(b"Traceback", got + rest_out + rest_err)

        bind_errors = [OSError(errno.EACCES, os.strerror(errno.EACCES))]
        orig_make_server = start.make_server
        orig_bind = start._bind

        def refuse(**kw):
            raise bind_errors[0]

        start.make_server = refuse
        try:
            with self.assertRaises(OSError) as caught:
                start._bind(65535, None)
            self.assertIs(caught.exception, bind_errors[0])
            bind_errors[0] = OSError(errno.EADDRINUSE, os.strerror(errno.EADDRINUSE))
            self.assertIsNone(start._bind(65535, None))
            start._bind = lambda port, app: None
            for port, other in ((65535, 65534), (65534, 65535), (1024, 1025)):
                err = io.StringIO()
                with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()) as out_text:
                    self.assertEqual(start.main(["--port", str(port)]), 1)
                self.assertEqual(err.getvalue(), _fill("port_taken", (str(port), str(other))) + "\n")
                self.assertEqual(out_text.getvalue(), "")
        finally:
            start.make_server = orig_make_server
            start._bind = orig_bind

    def test_page_shows_plain_sentence_when_the_app_is_gone(self):
        src = APP_JS.read_text(encoding="utf-8")
        self.assertEqual(src.count(PLANNED["app_gone"]), 1)
        helper = _block(src, src.index("function call(method, path, body)"))
        self.assertEqual(helper.count("fetch("), 1)
        failure = helper[helper.index("}).then(null, function () {"):]
        self.assertIn('byId("pageMsg").textContent = "' + PLANNED["app_gone"] + '";', failure)
        self.assertIn('return { status: 0, data: null, text: "" };', failure)  # every caller gets an answer (RT-G-03)
        self.assertEqual(failure.count("return"), 1)
        self.assertNotIn(PLANNED["app_gone"], helper[:helper.index("}).then(null, function () {")])
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertEqual(html.count('id="pageMsg"'), 1)
        self.assertIn('<p id="pageMsg" role="alert"></p>', html)
        for path in sorted((ROOT / "static").glob("*.css")):
            self.assertNotIn("pageMsg", path.read_text(encoding="utf-8"), path.name)
        for path in sorted((ROOT / "static").glob("*.js")):
            text = path.read_text(encoding="utf-8")
            outside = text.replace(helper, "") if path == APP_JS else text
            self.assertNotIn("fetch(", outside, path.name)
            if path == APP_JS:
                self.assertEqual(outside.count('"pageMsg"'), 0)

    def test_old_key_and_billing_sentences_are_gone(self):
        wanted = {}
        for length, digest in OLD_TEXT_SHA256:
            wanted.setdefault(length, set()).add(digest)
        hits = []
        files = sorted(p for d in ("aimui", "static") for p in (ROOT / d).rglob("*") if p.is_file())
        self.assertTrue(files)
        for path in files:
            data = path.read_bytes()
            for length, digests in wanted.items():
                for i in range(0, max(0, len(data) - length + 1)):
                    if hashlib.sha256(data[i:i + length]).hexdigest() in digests:
                        hits.append((path.name, i))
        self.assertEqual(hits, [])
        for path in sorted((ROOT / "static").glob("*.js")):
            self.assertNotIn("Key set", path.read_text(encoding="utf-8"), path.name)

    def test_made_up_key_reaches_the_mock_result(self):
        made_up = _made_up_text()
        self.assertEqual(hashlib.sha256(made_up.encode("utf-8")).hexdigest(), MADE_UP_SHA256)
        self.assertTrue(keystore.looks_like_key(made_up))
        self.assertFalse(keystore.looks_like_key(PLANNED["made_up_button"]))
        src = APP_JS.read_text(encoding="utf-8")
        made = _handler(src, "keyMadeUp")
        self.assertIn('call("POST", "/api/key", { key: MADE_UP_KEY })', made)
        self.assertIn("if (res.status === 200) { S.madeUp = !!res.data.made_up; showKey(res.data); }", made)
        self.assertIn("S.madeUp = !!res.data.made_up; showKey(res.data);", _handler(src, "keyUse"))
        use = _handler(src, "keyUse")
        self.assertIn('var box = byId("keyPaste");\n    var typed = box.value;\n    box.value = "";',
                      use[:use.index("call(")])
        for element in ("keyMadeUp", "keyForget"):
            handler = _handler(src, element)
            self.assertIn('byId("keyPaste").value = "";', handler[:handler.index("call(")], element)
        for length, shaped in ((7, False), (8, True), (512, True), (513, False)):
            self.assertIs(keystore.looks_like_key("k" * length), shaped, length)
        lv = self.live(App(environ={}))
        for length, code in ((7, 400), (8, 200), (512, 200), (513, 400)):
            st, answer = lv.j("POST", "/api/key", {"key": "k" * length})
            self.assertEqual(st, code, length)
            if code == 400:
                self.assertEqual(answer["error"]["message"], PLANNED["key_unusable"], length)
        words = _block(src, src.index("function keyWords(st)"))
        self.assertIn('if (S.madeUp) { return "%s"; }' % PLANNED["made_up_set"], words)
        self.assertIn('return "%s";' % PLANNED["key_in_memory"], words)
        lv = self.live(App(environ={}))
        st, status = lv.j("POST", "/api/key", {"key": made_up})
        self.assertEqual(st, 200)
        self.assertEqual((status["key_present"], status["source"], status["made_up"]), (False, None, True))
        st, run = lv.j("POST", "/api/run", _good_run())
        self.assertEqual(st, 200)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        self.assertIsNotNone(snap["report"])
        self.assertIn("location", snap["report"]["score"])
        tree = ROOT.parent
        holders = []
        for path in tree.rglob("*"):
            if not path.is_file() or ".git" in path.parts or ".venv" in path.parts:
                continue
            if made_up.encode("utf-8") in path.read_bytes():
                holders.append(path.relative_to(tree).as_posix())
        self.assertEqual(sorted(holders), ["ui/aimui/server.py", "ui/static/app.js"])

    def test_mock_run_opens_no_socket(self):
        calls = []
        orig_connect = socket.socket.connect
        orig_connect_ex = socket.socket.connect_ex

        def spy(self_, *a, **k):
            calls.append(a)
            raise OSError("blocked in test")

        socket.socket.connect = spy
        socket.socket.connect_ex = spy
        try:
            app = App(provider=MockProvider(), environ={})
            app.set_key({"key": _made_up_text()})
            listed = app.judges()
            self.assertEqual([j["id"] for j in listed["judges"]], list(OPEN_JUDGES))
            started = app.run(_good_run())
            snap = _wait_done(app, started["job"])
        finally:
            socket.socket.connect = orig_connect
            socket.socket.connect_ex = orig_connect_ex
        self.assertEqual(snap["status"], "done")
        self.assertEqual(calls, [])

    def test_forget_leaves_env_key_and_says_so(self):
        name = keystore.DEFAULT_ENV_NAME
        lv = self.live(App(environ={name: ENV_VALUE}))
        st, status = lv.j("POST", "/api/key", {"key": PASTED_TEXT})
        self.assertEqual((st, status["source"]), (200, "session"))
        st, status = lv.j("POST", "/api/key/forget", {})
        self.assertEqual(st, 200)
        self.assertEqual(status, {"key_present": True, "source": "env", "env_name": name})
        self.assertNotIn(ENV_VALUE.encode("utf-8"), b"".join(lv.bodies))
        self.assertNotIn(PASTED_TEXT.encode("utf-8"), b"".join(lv.bodies))
        src = APP_JS.read_text(encoding="utf-8")
        handler = _handler(src, "keyForget")
        present = _block(handler, handler.index("if (res.data.key_present)"))
        self.assertIn(PLANNED["pasted_forgotten"], present)
        for part in _fixed_parts("variable_still_set"):
            self.assertIn(part, present)
        self.assertIn("res.data.env_name", present)
        self.assertIn('byId("keyStatus").textContent = shownBefore === "session" ? "%s " + still : still;'
                      % PLANNED["pasted_forgotten"], present)
        before_call = handler[:handler.index("call(")]
        self.assertIn("var shownBefore = S.madeUp ? null : S.keySource;", before_call)
        self.assertNotIn("S.madeUp =", before_call)
        self.assertIn("S.madeUp = false;", handler[handler.index("call("):handler.index("showKey(res.data);")])
        self.assertEqual(handler.count("shownBefore"), 2)
        self.assertIn("S.keySource = st.key_present ? st.source : null;",
                      _block(src, src.index("function showKey(st)")))
        lv = self.live(App(environ={name: ENV_VALUE}))
        st, status = lv.j("POST", "/api/key", {"key": _made_up_text()})
        self.assertEqual((st, status["source"], status["made_up"]), (200, "env", True))
        st, status = lv.j("POST", "/api/key/forget", {})
        self.assertEqual((st, status), (200, {"key_present": True, "source": "env", "env_name": name}))
        self.assertNotIn(ENV_VALUE.encode("utf-8"), b"".join(lv.bodies))
        after = handler[handler.index(present) + len(present):]
        self.assertNotIn("keyStatus", after)
        self.assertNotIn("showKey", after)
        self.assertNotIn("No key set", handler)
        self.assertEqual(src.count("No key set"), 1)
        words = _block(src, src.index("function keyWords(st)"))
        absent = _block(words, words.index("if (!st.key_present)"))
        self.assertIn('"No key set"', absent)

    def test_failed_variable_check_changes_nothing(self):
        name = keystore.DEFAULT_ENV_NAME
        for second in (None, ENV_VALUE[:7], ENV_VALUE.replace("_", " ")):
            environ = {name: ENV_VALUE}
            if second is not None:
                environ[SECOND_NAME] = second
            lv = self.live(App(environ=environ))
            st, cfg = lv.j("GET", "/api/config")
            before = cfg["key"]
            self.assertEqual(before, {"key_present": True, "source": "env", "env_name": name})
            st, err = lv.j("POST", "/api/key/env", {"name": SECOND_NAME})
            self.assertEqual(st, 400)
            self.assertEqual(err["error"]["code"], "ENV_NOT_SET")
            self.assertEqual(err["error"]["message"], PLANNED["variable_unusable"])
            st, cfg = lv.j("GET", "/api/config")
            self.assertEqual(cfg["key"], before)
            holder = keystore.KeyHolder(environ=environ)
            with self.assertRaises(keystore.KeyError_):
                holder.set_env_name(SECOND_NAME)
            self.assertEqual(holder.status(), before)
        src = APP_JS.read_text(encoding="utf-8")
        for element in ("envCheck", "keyUse", "keyMadeUp"):
            handler = _handler(src, element)
            failure = handler[handler.index("} else {"):]
            self.assertIn('byId("keyStatus").textContent = message(res);', failure, element)
            self.assertNotIn("keyOk", failure, element)
            self.assertNotIn("keySource", failure, element)
            self.assertNotIn("showKey", failure, element)

    def test_env_key_at_load_is_named_and_marked_unused(self):
        name = keystore.DEFAULT_ENV_NAME
        lv = self.live(App(environ={name: ENV_VALUE}))
        st, hd, raw = lv.req("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertNotIn(ENV_VALUE.encode("utf-8"), raw)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(cfg["key"], {"key_present": True, "source": "env", "env_name": name})
        src = APP_JS.read_text(encoding="utf-8")
        words = _block(src, src.index("function keyWords(st)"))
        env_branch = _block(words, words.index('if (st.source === "env")'))
        first, last = _fixed_parts("key_in_variable")
        self.assertIn('"' + first + '" + st.env_name + "' + last + '"', env_branch)
        self.assertIn("showKey(S.cfg.key);", src)
        self.assertIn("out.textContent = keyWords(st);", src)

    def test_wizard_sentences_equal_the_planned_text(self):
        self.assertEqual(start.PORT_MOVED % (start.DEFAULT_PORT, 8770), _fill("port_moved", ("8765", "8770")))
        self.assertEqual(start.PORT_TAKEN % (9100, 9101), _fill("port_taken", ("9100", "9101")))
        self.assertEqual(start.START_LINE_LIVE % (8780, "TOKEN"), _fill("start_line", ("8780",)))
        self.assertEqual(start.START_LINE_MOCK % (8780, "TOKEN"), _fill("start_line_mock", ("8780",)))
        self.assertEqual(start.DESCRIPTION, PLANNED["description"])
        self.assertEqual(start.build_parser().description, PLANNED["description"])
        self.assertEqual(labels.LABELS["key_screen_note"], PLANNED["key_note"])
        self.assertEqual(labels.LABELS["reachable"], PLANNED["judge_caption"])
        self.assertEqual(labels.REFUSALS["JUDGE_NOT_REACHABLE"], PLANNED["judge_not_offered"])
        self.assertEqual(labels.REFUSALS["ENV_NOT_SET"], PLANNED["variable_unusable"])
        self.assertEqual(labels.REFUSALS["KEY_INVALID"], PLANNED["key_unusable"])
        self.assertEqual(labels.REFUSALS["NO_KEY"], PLANNED["no_key"])
        self.assertEqual(labels.REFUSALS["LISTING_FAILED"], PLANNED["listing_failed"])
        lv = self.live(App(environ={}))
        lv.j("POST", "/api/key", {"key": PASTED_TEXT})
        st, run = lv.j("POST", "/api/run", _good_run(reads=3))
        self.assertEqual(run["calls_note"], _fill("calls_note", ("3",)))
        snap = lv.wait(run["job"])
        self.assertEqual(snap["report"]["reads"]["note"], PLANNED["failed_reads_note"])
        html = INDEX_HTML.read_text(encoding="utf-8")
        for name in ("key_heading", "made_up_button"):
            self.assertEqual(html.count(">" + PLANNED[name] + "<"), 1, name)
        src = APP_JS.read_text(encoding="utf-8")
        for name in ("app_gone", "calls_note", "reads_note", "run_canceled", "key_in_memory", "key_in_variable",
                     "made_up_set", "pasted_forgotten", "variable_still_set", "why_key", "why_choices", "why_text"):
            parts = _fixed_parts(name)
            lines = [ln for ln in src.splitlines() if parts[0] in ln]
            self.assertTrue(lines, name)
            ordered = False
            for ln in lines:
                pos, ok = 0, True
                for part in parts:
                    pos = ln.find(part, pos)
                    if pos < 0:
                        ok = False
                        break
                    pos += len(part)
                ordered = ordered or ok
            self.assertTrue(ordered, name)
        why = _block(src, src.index("function notReadyWords()"))
        self.assertIn(PLANNED["why_key"], why)
        self.assertIn('if (S.screen === 1) { return "Pick a level, a judge and a severity to continue."; }', why)
        self.assertIn('if (S.screen === 2) { return "Add a text to continue."; }', why)
        self.assertIn('byId("nextWhy").textContent = byId("next").disabled && !byId("next").hidden ? '
                      'notReadyWords() : "";', src)
        review = _block(src, src.index("function drawReview()"))
        guard = 'if (entry !== "" && !/^[0-9]+$/.test(entry)) { byId("runMsg").textContent = ""; return; }'
        self.assertIn('var entry = byId("reads").value.trim();\n    ' + guard, review)
        self.assertLess(review.index(guard), review.index(_fixed_parts("calls_note")[0]))
        self.assertIn('var n = entry === "" ? readsMax() : parseInt(entry, 10);', review)
        self.assertGreaterEqual(review.count('byId("runMsg").textContent'), 2)
        self.assertIn('var reads = byId("reads").value.trim();', _handler(src, "runBtn"))
        for entry in ("3", "007", "40", "41", "0", "+3", "-1", "3.0", "1e2", "3 4", "x", "\u0663"):
            shown = re.fullmatch(r"[0-9]+", entry) is not None
            st, answer = lv.j("POST", "/api/run", _good_run(reads=entry))
            self.assertEqual(st == 200, shown, entry)
            if not shown:
                self.assertEqual(answer["error"]["code"], "READS_NOT_NUMBER", entry)
            else:
                lv.wait(answer["job"])
        self.assertEqual(html.count('<span id="nextWhy" aria-live="polite"></span>'), 1)
        self.assertEqual(hashlib.sha256(_made_up_text().encode("utf-8")).hexdigest(), MADE_UP_SHA256)
        for rel, length, digest in PROSE_SHA256:
            data = (ROOT / rel).read_bytes()
            found = [i for i in range(0, max(0, len(data) - length + 1))
                     if hashlib.sha256(data[i:i + length]).hexdigest() == digest]
            self.assertEqual(len(found), 1, (rel, length))

    def test_live_note_is_not_shown_by_the_mock_app(self):
        app = App(provider=MockProvider(delay=0.25), environ={})
        self.assertIs(app.config()["provider"]["mock"], True)
        src = APP_JS.read_text(encoding="utf-8")
        self.assertEqual(src.count("provider_note_live"), 1)
        self.assertEqual(src.count("provider_note_mock"), 1)
        self.assertIn('byId("providerNote").textContent = S.cfg.provider.mock ? l.provider_note_mock : '
                      'l.provider_note_live;', src)
        port = _free_port()
        proc = subprocess.Popen(_child(["--live", "--port", str(port)]), cwd=str(ROOT), env=CHILD_ENV,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            got = _first_two_lines(proc, count=1)
            self.assertIn(b"XLNC AIM Deploy local app.", got)
            self.assertNotIn(b"Traceback", got)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            token = test_stub.split_token(got.decode("utf-8"))[1]
            conn.request("GET", "/api/config", headers={"Host": "127.0.0.1:%d" % port,
                                                        test_stub.SESSION_HEADER: token or ""})
            resp = conn.getresponse()
            body = json.loads(resp.read().decode("utf-8"))
            conn.close()
            self.assertEqual(resp.status, 200)
            self.assertIs(body["provider"]["mock"], False)
            self.assertIs(body["live"], True)
        finally:
            proc.terminate()
            proc.communicate(timeout=30)


if __name__ == "__main__":
    unittest.main()
