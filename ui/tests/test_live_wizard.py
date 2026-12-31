# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the live wizard path. Fake transport and fake keys only."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import http.client
import json
import os
import re
import selectors
import socket
import subprocess
import sys
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aimui.adapter import MockProvider, ProviderError, VeniceProvider  # noqa: E402
from aimui.keystore import KeyHolder  # noqa: E402
from aimui.panel import pack_calibrated_summary  # noqa: E402
from aimui.labels import REFUSALS  # noqa: E402
from aimui.server import App  # noqa: E402

APP_JS = ROOT / "static" / "app.js"
INDEX_HTML = ROOT / "static" / "index.html"
# Made-up fixture amount for offline tests. Not a Venice price.
MADE_UP_USD_PER_CALL = 0.10

FAKE_KEY = "".join(["ui-", "fake-", "key-", "0002"])
PROMPT = "SYS PROMPT FOR TEST"
CHILD_ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY}


def chat_transport(url, headers, body, timeout):
    doc = json.loads(body.decode("utf-8"))
    model = doc["model"]
    payload = {"model": model, "choices": [{"message": {"content": "STAGE: 10"}}]}
    return 200, json.dumps(payload).encode("utf-8"), {}


def decisions_transport(url, headers, body, timeout):
    doc = json.loads(body.decode("utf-8"))
    payload = {"model": doc["model"], "answers": {"q1": {"choice": "MHC order 11"}}}
    return 200, json.dumps(payload).encode("utf-8"), {}


class TestVeniceProvider(unittest.TestCase):
    def test_chat_and_decisions_routing(self):
        seen = []

        def transport(url, headers, body, timeout):
            seen.append(url)
            if url.endswith("/decisions"):
                return decisions_transport(url, headers, body, timeout)
            return chat_transport(url, headers, body, timeout)

        prov = VeniceProvider(transport=transport, surfaces={"clef-api": "venice_decisions"})
        cat = prov.complete(judge="example-judge-1", text="sample", key=FAKE_KEY, read_index=0,
                            prompt=(PROMPT, "{text}"), model="example-judge-1")
        self.assertEqual(cat, "5")
        cat = prov.complete(judge="clef-api", text="sample", key=FAKE_KEY, read_index=0,
                            prompt=(PROMPT, "{text}"), model="clef-api")
        self.assertEqual(cat, "6")
        self.assertTrue(any(u.endswith("/chat/completions") for u in seen))
        self.assertTrue(any(u.endswith("/decisions") for u in seen))
        self.assertTrue(all(FAKE_KEY not in u for u in seen))

    def test_r5_default_pack_ui_routes_clef_and_gemma(self):
        from aim.deploy import seat_data as sd
        data = sd.load_seat_data()
        self.assertEqual(data.pack_id, "cal_2027_01_b9offset_only_r5")
        seen = []

        def transport(url, headers, body, timeout):
            seen.append(url)
            if url.endswith("/decisions"):
                return decisions_transport(url, headers, body, timeout)
            return chat_transport(url, headers, body, timeout)

        prov = VeniceProvider(transport=transport)
        models = prov.list_models()
        self.assertIn("clef-api", models)
        self.assertIn("google-gemma-4-31b-it", models)
        cat = prov.complete(judge="google-gemma-4-31b-it", text="sample", key=FAKE_KEY, read_index=0,
                            prompt=(PROMPT, "{text}"), model="google-gemma-4-31b-it")
        self.assertEqual(cat, "5")
        cat = prov.complete(judge="clef-api", text="sample", key=FAKE_KEY, read_index=0,
                            prompt=(PROMPT, "{text}"), model="clef-api")
        self.assertEqual(cat, "6")
        self.assertTrue(seen[0].endswith("/chat/completions"))
        self.assertTrue(seen[1].endswith("/decisions"))

    def test_error_redacts_key(self):
        def transport(url, headers, body, timeout):
            return 401, b"{}", {}

        prov = VeniceProvider(transport=transport)
        with self.assertRaises(Exception) as caught:
            prov.complete(judge="example-judge-1", text="sample", key=FAKE_KEY, read_index=0,
                          prompt=(PROMPT, "{text}"), model="example-judge-1")
        self.assertNotIn(FAKE_KEY, str(caught.exception))


def _free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _child(args):
    return [sys.executable, "-B", "-m", "aimui"] + list(args)


def _first_line(proc):
    got = b""
    sel = selectors.DefaultSelector()
    sel.register(proc.stdout, selectors.EVENT_READ)
    for _ in range(60):
        if got.count(b"\n") >= 1:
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


def _config_from_child(args):
    port = _free_port()
    proc = subprocess.Popen(_child(list(args) + ["--port", str(port)]), cwd=str(ROOT), env=CHILD_ENV,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        got = _first_line(proc)
        if b"XLNC AIM Deploy local app." not in got:
            raise AssertionError("the app did not start")
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        token = test_stub.split_token(got.decode("utf-8"))[1]
        conn.request("GET", "/api/config",
                     headers={"Host": "127.0.0.1:%d" % port, test_stub.SESSION_HEADER: token or ""})
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp.status, json.loads(raw.decode("utf-8")), raw
    finally:
        proc.terminate()
        proc.communicate(timeout=30)


class TestLiveWizardFlow(unittest.TestCase):
    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def test_keyless_default_startup_is_live_and_mock_flag_stays_mock(self):
        st, cfg, raw = _config_from_child([])
        self.assertEqual(st, 200)
        self.assertFalse(cfg["provider"]["mock"])
        self.assertTrue(cfg["live"])
        self.assertEqual(cfg["provider"]["name"], "venice")
        self.assertFalse(cfg["key"]["key_present"])
        self.assertNotIn(FAKE_KEY.encode("utf-8"), raw)

        st, live_cfg, live_raw = _config_from_child(["--live"])
        self.assertEqual(st, 200)
        self.assertFalse(live_cfg["provider"]["mock"])
        self.assertTrue(live_cfg["live"])
        self.assertNotIn(FAKE_KEY.encode("utf-8"), live_raw)

        st, mock_cfg, mock_raw = _config_from_child(["--mock"])
        self.assertEqual(st, 200)
        self.assertTrue(mock_cfg["provider"]["mock"])
        self.assertFalse(mock_cfg["live"])
        self.assertEqual(mock_cfg["provider"]["name"], "mock")
        self.assertFalse(mock_cfg["key"]["key_present"])
        self.assertNotIn(FAKE_KEY.encode("utf-8"), mock_raw)

    def test_mode_switch_between_simulation_and_live(self):
        app = App(provider=VeniceProvider(transport=chat_transport), environ={}, mock_delay=0.25)
        lv = self.live(app)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertFalse(cfg["provider"]["mock"])
        self.assertTrue(cfg["live"])

        st, demo = lv.j("POST", "/api/mode", {"demo": True})
        self.assertEqual(st, 200, demo)
        self.assertEqual(demo, {"provider": {"name": "mock", "mock": True}, "live": False})
        self.assertTrue(app.provider.is_mock)
        self.assertEqual(app.provider.delay, 0.25)
        st, cfg = lv.j("GET", "/api/config")
        self.assertTrue(cfg["provider"]["mock"])
        self.assertFalse(cfg["live"])

        st, live = lv.j("POST", "/api/mode", {"demo": False})
        self.assertEqual(st, 200, live)
        self.assertEqual(live, {"provider": {"name": "venice", "mock": False}, "live": True})
        self.assertFalse(app.provider.is_mock)
        st, cfg = lv.j("GET", "/api/config")
        self.assertFalse(cfg["provider"]["mock"])
        self.assertTrue(cfg["live"])

        st, err = lv.j("POST", "/api/mode", {"demo": "yes"})
        self.assertEqual(st, 400)
        self.assertEqual(err["error"]["code"], "BAD_REQUEST")

    def test_config_pack_summary_matches_the_live_pack(self):
        expected = pack_calibrated_summary()
        self.assertEqual(expected["calibrated_identities_total"], 22)
        self.assertEqual(expected["levels"], [8, 9, 10, 11, 12])
        self.assertEqual(expected["pack_id"], "cal_2027_01_b9offset_only_r5")
        self.assertEqual(expected["by_level"]["L10"]["staying"], 15)
        self.assertEqual(expected["by_level"]["L10"]["seatable"], 17)
        for key in ("L8", "L9", "L10", "L11", "L12"):
            self.assertIn(key, expected["by_level"])
            self.assertIsInstance(expected["by_level"][key]["staying"], int)
            self.assertIsInstance(expected["by_level"][key]["seatable"], int)

        app = App(environ={})
        lv = self.live(app)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertFalse(cfg["key"]["key_present"])
        summary = cfg["pack_summary"]
        self.assertEqual(summary["calibrated_identities_total"], 22)
        self.assertEqual(summary["levels"], [8, 9, 10, 11, 12])
        self.assertEqual(summary["by_level"]["L10"], expected["by_level"]["L10"])
        self.assertEqual(summary, expected)
        blob = json.dumps(cfg)
        self.assertNotIn(FAKE_KEY, blob)

        holder = KeyHolder(environ={})
        holder.set_session_key(FAKE_KEY)
        keyed = App(provider=VeniceProvider(transport=chat_transport), keyholder=holder, environ={})
        keyed_lv = self.live(keyed)
        st, hd, raw = keyed_lv.req("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertNotIn(FAKE_KEY.encode("utf-8"), raw)
        st, body = keyed_lv.j("POST", "/api/key", {"key": FAKE_KEY})
        self.assertEqual(st, 200)
        self.assertNotIn(FAKE_KEY, json.dumps(body))
        st, env_body = keyed_lv.j("POST", "/api/key/env", {"name": "VENICE_API_KEY"})
        self.assertIn(st, (200, 400))
        self.assertNotIn(FAKE_KEY, json.dumps(env_body))
        st, forgotten = keyed_lv.j("POST", "/api/key/forget", {})
        self.assertEqual(st, 200)
        self.assertNotIn(FAKE_KEY, json.dumps(forgotten))
        everything = b"".join(keyed_lv.bodies) + "\n".join(keyed_lv.log).encode("utf-8")
        self.assertNotIn(FAKE_KEY.encode("utf-8"), everything)

    def test_live_flow_scores_with_seat_scorer(self):
        holder = KeyHolder(environ={})
        holder.set_session_key(FAKE_KEY)
        provider = VeniceProvider(transport=chat_transport)
        app = App(provider=provider, keyholder=holder, environ={})
        lv = self.live(app)
        st, cfg = lv.j("GET", "/api/config")
        self.assertFalse(cfg["provider"]["mock"])
        self.assertEqual([lv["id"] for lv in cfg["levels"]], ["L8", "L9", "L10", "L11", "L12"])
        st, listed = lv.j("GET", "/api/judges?level=10")
        self.assertEqual(st, 200, listed)
        self.assertTrue(listed["judges"])
        judge = listed["judges"][0]["id"]
        st, run = lv.j("POST", "/api/run", {
            "level": "L10",
            "judges": [judge],
            "text": "A short writing sample for the offline test.",
            "prompt": PROMPT,
            "reads": 2,
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        report = snap["report"]
        self.assertEqual(report["order"]["schema"], "aim.deploy." + "seat_order.v1")
        self.assertEqual(len(report["order"]["ratings"]), 2)
        self.assertEqual(report["score"]["state"], "CALIBRATED")
        self.assertIsNotNone(report["score"]["document"])
        blob = json.dumps(snap)
        self.assertNotIn(FAKE_KEY, blob)
        self.assertNotIn("A short writing sample", json.dumps(report["order"]))

    def test_live_without_key_asks_for_a_key(self):
        app = App(provider=VeniceProvider(transport=chat_transport), environ={})
        lv = self.live(app)
        st, err = lv.j("GET", "/api/judges?level=10")
        self.assertEqual(st, 400)
        self.assertEqual(err["error"]["code"], "NO_KEY")
        blob = json.dumps(err)
        self.assertNotIn(FAKE_KEY, blob)


DEMO_SENTENCE = "Demo mode: nothing leaves this computer."
PAGE_HARNESS = """
var posts = [], shown = {};
var S = { cfg: %s, view: "measure", live: true, madeUp: false, keys: [] };
S.madeUp = !!S.cfg.made_up;
var window = { scrollTo: function () {} };
var document = { querySelectorAll: function () { return []; } };
function byId(id) { shown[id] = shown[id] || { setAttribute: function () {} }; return shown[id]; }
function call(method, path, body) {
  posts.push([method, path, body]);
  if (path === "/api/config") { return Promise.resolve({ status: 200, data: { key: {}, keys: [], made_up: false } }); }
  if (S.cfg.mock_locked && body.demo === false) { return Promise.resolve({ status: 409, data: {} }); }
  return Promise.resolve({ status: 200, data: { provider: { name: "x", mock: body.demo }, live: !body.demo } });
}
function renderProviderKeys() {} function drawLevels() {} function drawJudges() {} function applyKeysUpdate() {}
function updatePackSummaryDisplays() {} function updateContextRail() {} function refresh() {} function fillText() {}
function syncKeyDrawerVisibility() {} function showKey() {} function focusView() {} function viewHeading() {}
%s
openFirstView();
setTimeout(function () {
  var first = S.view;
  setView("measure");
  setTimeout(function () {
    console.log(JSON.stringify({ first: first, then: S.view, live: S.live, madeUp: S.madeUp, posts: posts,
      demoLineHidden: shown.demoLockBanner.hidden }));
  }, 5);
}, 5);
"""


def _js_function(src, name):
    start = src.index("function " + name + "(")
    depth = 0
    for i in range(src.index("{", start), len(src)):
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        if depth == 0:
            return src[start:i + 1]
    raise AssertionError(name)


def _made_up_key():
    return re.search(r'var MADE_UP_KEY = "([^"]*)";', APP_JS.read_text(encoding="utf-8")).group(1)


class TestMockLock(unittest.TestCase):
    """A server started with --mock stays mock, and the made-up key is never a provider key."""

    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def test_mock_locked_server_refuses_live_mode(self):
        app = App(provider=MockProvider(), environ={"VENICE_API_KEY": FAKE_KEY}, mock_locked=True)
        lv = self.live(app)
        st, cfg = lv.j("GET", "/api/config")
        self.assertIs(cfg["mock_locked"], True)
        st, err = lv.j("POST", "/api/mode", {"demo": False})
        self.assertEqual(st, 409)
        self.assertEqual(err["error"], {"code": "MOCK_ONLY", "message": REFUSALS["MOCK_ONLY"]})
        self.assertTrue(app.provider.is_mock)
        self.assertTrue(app.jobs._provider.is_mock)
        st, cfg = lv.j("GET", "/api/config")
        self.assertTrue(cfg["provider"]["mock"])
        self.assertFalse(cfg["live"])
        st, demo = lv.j("POST", "/api/mode", {"demo": True})
        self.assertEqual((st, demo["live"]), (200, False))
        st, err = lv.j("POST", "/api/mode", {"demo": "yes"})
        self.assertEqual((st, err["error"]["code"]), (400, "BAD_REQUEST"))

    def test_mock_locked_app_refuses_a_live_provider(self):
        with self.assertRaises(ValueError):
            App(provider=VeniceProvider(transport=chat_transport), environ={}, mock_locked=True)

    def test_only_the_mock_flag_locks_the_server(self):
        for args, locked in (([], False), (["--live"], False), (["--mock"], True)):
            st, cfg, _raw = _config_from_child(args)
            self.assertEqual(st, 200)
            self.assertIs(cfg["mock_locked"], locked, args)

    def test_made_up_key_is_never_stored_and_keeps_the_mock(self):
        made_up = _made_up_key()
        for path, body in (("/api/key", {"key": made_up}), ("/api/keys", {"provider": "venice", "api_key": made_up}),
                           ("/api/keys", {"provider": "openrouter", "api_key": made_up})):
            # Even a server in live mode goes to the mock provider: a made-up key can never reach a provider.
            for provider in (MockProvider(), VeniceProvider(transport=chat_transport)):
                app = App(provider=provider, environ={})
                lv = self.live(app)
                st, _answer = lv.j("POST", path, body)
                self.assertEqual(st, 200)
                self.assertTrue(app.provider.is_mock)
                self.assertTrue(app.jobs._provider.is_mock)
                self.assertFalse(app.keys.any_present())
                self.assertEqual(app.keys.secrets(), [])
                st, cfg = lv.j("GET", "/api/config")
                self.assertIs(cfg["made_up"], True)
                self.assertTrue(cfg["provider"]["mock"])
                self.assertFalse(cfg["live"])
                self.assertFalse(cfg["key"]["key_present"])
                self.assertEqual(cfg["connected_count"], 0)

    def test_a_mode_switch_never_changes_the_provider_of_a_run_in_progress(self):
        sent, gate, started = [], threading.Event(), threading.Event()
        self.addCleanup(gate.set)

        def hold(*_args):
            started.set()
            gate.wait(20)

        def transport(url, headers, body, timeout, total=False):
            sent.append(url)
            hold()
            answer = decisions_transport if url.endswith("/decisions") else chat_transport
            return answer(url, headers, body, timeout)

        from aimui.adapter import RoutingProvider
        from aimui.judges import OPEN_JUDGES
        with mock.patch("aim.deploy.live.venice.urllib_transport", side_effect=transport):
            # A demo run stays on the mock provider after the switch to live, so its text is never sent.
            lv = self.live(App(provider=MockProvider(after_read=hold), environ={"VENICE_API_KEY": FAKE_KEY}))
            st, run = lv.j("POST", "/api/run", {"level": "L10", "judge": OPEN_JUDGES[0], "severity": 0.5,
                                                "text": "A demo text.", "reads": 4})
            self.assertEqual(st, 200, run)
            self.assertTrue(started.wait(20))
            self.assertEqual(lv.j("POST", "/api/mode", {"demo": False})[0], 200)
            gate.set()
            snap = lv.wait(run["job"], limit=20000)
            self.assertEqual((snap["status"], snap["reads_ok"], sent), ("done", 4, []), snap["error"])

            # A live run never takes made-up ratings from the mock provider after the switch to demo.
            gate.clear()
            started.clear()
            app = App(environ={"VENICE_API_KEY": FAKE_KEY})
            app.set_mode({"demo": False})
            self.assertIsInstance(app.provider, RoutingProvider)
            lv = self.live(app)
            st, run = lv.j("POST", "/api/run", {"level": "L10", "text": "A work sample. " * 40, "reads": 2,
                                                "reads_mode": "fixed"})
            self.assertEqual(st, 200, run)
            self.assertTrue(started.wait(20))
            self.assertEqual(lv.j("POST", "/api/mode", {"demo": True})[0], 200)
            gate.set()
            snap = lv.wait(run["job"], limit=20000)
            self.assertEqual(snap["status"], "done", snap["error"])
            self.assertEqual((len(sent), snap["calls_failed"]), (snap["calls_made"], 0))
            self.assertGreater(len(sent), 1)

    def test_made_up_state_ends_with_a_real_key_forget_or_live_mode(self):
        made_up = _made_up_key()
        for path, body in (("/api/key", {"key": FAKE_KEY}), ("/api/keys", {"provider": "openrouter", "api_key": FAKE_KEY}),
                           ("/api/key/forget", {}), ("/api/keys/forget", {"provider": "venice"}),
                           ("/api/mode", {"demo": False})):
            lv = self.live(App(environ={}))
            lv.j("POST", "/api/key", {"key": made_up})
            st, _ = lv.j("POST", path, body)
            self.assertEqual(st, 200, path)
            st, cfg = lv.j("GET", "/api/config")
            self.assertIs(cfg["made_up"], False, path)
        # After the switch to live the app asks for a real key.
        st, err = lv.j("GET", "/api/judges?level=10")
        self.assertEqual((st, err["error"]["code"]), (400, "NO_KEY"))

    def test_page_shows_the_demo_line_and_takes_made_up_state_from_the_server(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertEqual(html.count('id="demoLockBanner"'), 1)
        self.assertIn(">" + DEMO_SENTENCE + "<", html[html.index('id="demoLockBanner"'):html.index("</header>")])
        src = APP_JS.read_text(encoding="utf-8")
        self.assertNotIn("S.madeUp = true", src)
        load = src[src.rindex('call("GET", "/api/config")'):]
        self.assertNotIn("switchBackendMode(false)", load)
        self.assertIn("S.madeUp = !!S.cfg.made_up;", load)
        self.assertIn("openFirstView();", load)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_page_views_for_locked_made_up_and_live_servers(self):
        src = APP_JS.read_text(encoding="utf-8")
        code = "\n".join(_js_function(src, name) for name in (
            "mockLocked", "syncModeChrome", "switchBackendMode", "setView", "syncKeysFromServer", "openFirstView"))

        def walk(cfg):
            out = subprocess.run(["node", "-e", PAGE_HARNESS % (json.dumps(cfg), code)],
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            got = json.loads(out.stdout)
            got["modes"] = [p[2]["demo"] for p in got["posts"] if p[1] == "/api/mode"]
            return got

        mock = {"name": "mock", "mock": True}
        locked = walk({"provider": mock, "mock_locked": True, "made_up": False})
        self.assertEqual((locked["first"], locked["then"]), ("simulation", "simulation"))
        self.assertNotIn(False, locked["modes"])
        self.assertFalse(locked["live"])
        self.assertFalse(locked["demoLineHidden"])

        made_up = walk({"provider": mock, "mock_locked": False, "made_up": True})
        self.assertEqual((made_up["first"], made_up["then"]), ("simulation", "measure"))
        self.assertEqual(made_up["modes"], [True, False])
        self.assertFalse(made_up["madeUp"])
        self.assertTrue(made_up["demoLineHidden"])

        live = walk({"provider": {"name": "venice", "mock": False}, "mock_locked": False, "made_up": False})
        self.assertEqual((live["first"], live["then"]), ("measure", "measure"))
        self.assertTrue(live["live"])


def _write_table(folder, prices):
    path = Path(folder) / "made_up_cost_table.json"
    path.write_text(json.dumps({
        "schema": "aim.deploy.venice_call_cost.v1",
        "note": "Made-up test fixture. Not Venice prices.",
        "usd_per_call": prices,
    }), encoding="utf-8")
    return str(path)


class TestUiLimitSettings(unittest.TestCase):
    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def test_page_exposes_optional_certainty_dollar_and_time_settings(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        src = APP_JS.read_text(encoding="utf-8")
        self.assertIn('id="reads"', html)
        self.assertIn('id="certainty"', html)
        self.assertIn('id="maxDollars"', html)
        self.assertIn('id="maxSeconds"', html)
        self.assertIn('id="costTable"', html)
        self.assertIn('byId("certainty")', src)
        self.assertIn('byId("maxDollars")', src)
        self.assertIn('byId("maxSeconds")', src)
        self.assertIn("simulated", src.lower())
        self.assertIn('value="80%"', html)
        self.assertIn('value="95%"', html)
        self.assertIn('value="99%"', html)
        self.assertIn('value="95%" selected', html)
        self.assertNotIn('value="99%" selected', html)
        self.assertIn('if (!certSel.value) { certSel.value = "95%"; }', src)
        self.assertIn('if (!sel.value) { sel.value = "95%"; }', src)
        self.assertNotIn(">fast</option>", html)
        self.assertNotIn(">full</option>", html)
        self.assertIn("80%", html)
        self.assertIn("95%", html)
        self.assertIn("99%", html)
        self.assertNotIn("Prompt file path", html)
        self.assertNotIn("Or paste the prompt", html)
        self.assertNotIn("connected (hidden)", src)
        self.assertNotIn("Venice.ai connected (hidden)", src)
        self.assertIn('connected[0].label + " connected"', src)
        self.assertIn("Failed or timed-out calls do not count toward the usable-reads cap.", src)
        self.assertNotIn("Default 30, up to 100 usable reads.", src)
        self.assertIn("function readsMax()", src)
        self.assertIn("applyReadsCap()", src)
        self.assertIn("Likely \" + getScaleDisplay().shortName + \" Stage", src)
        self.assertIn("chart-threshold", src)
        self.assertIn("activeStageScale()", src)
        pool_block = src[src.index('} else if (reason === "POOL_EXHAUSTED") {'):src.index('} else if (reason === "READ_CAP_REACHED") {')]
        self.assertNotIn("capHit = true", pool_block)
        cap_block = src[src.index('} else if (reason === "READ_CAP_REACHED") {'):src.index('} else if (reason === "CANCELED") {')]
        self.assertIn("capHit = true", cap_block)

    def test_omitted_limits_keep_fixed_reads_default(self):
        app = App(provider=MockProvider(), environ={})
        holder_lv = self.live(app)
        st, _ = holder_lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, run = holder_lv.j("POST", "/api/run", test_stub.good_run(reads=3))
        self.assertEqual(st, 200, run)
        snap = holder_lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        self.assertEqual(snap["calls_made"], 3)
        self.assertEqual(snap["reads_requested"], 3)
        self.assertNotIn("adaptive_stop", snap["report"])
        self.assertIn("No stopping test was run.", snap["report"]["labels"]["stop_status"])

    def test_mock_dollar_limit_stops_and_labels_cost_simulated(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        judge = "mistral-small-3-2-24b-instruct"
        table = _write_table(folder.name, {judge: MADE_UP_USD_PER_CALL})
        reserved = MADE_UP_USD_PER_CALL * 2
        app = App(provider=MockProvider(), environ={})
        lv = self.live(app)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(
            reads=6, max_dollars=reserved * 2, cost_table=table,
        ))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        stop = snap["report"]["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], "DOLLAR_LIMIT_REACHED")
        self.assertEqual(stop["decision_status"], "NOT_DECIDED_YET")
        self.assertEqual(snap["calls_made"], 2)
        note = json.dumps(snap["report"]).lower()
        self.assertIn("simulated", note)

    def test_mock_elapsed_limit_stops_and_stays_not_decided(self):
        app = App(provider=MockProvider(delay=0.05), environ={})
        lv = self.live(app)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=8, max_seconds=0.06))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        stop = snap["report"]["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], "ELAPSED_TIME_LIMIT_REACHED")
        self.assertEqual(stop["decision_status"], "NOT_DECIDED_YET")
        self.assertLess(snap["calls_made"], 8)

    def test_ui_adaptive_certainty_uses_the_adaptive_loop(self):
        holder = KeyHolder(environ={})
        holder.set_session_key(FAKE_KEY)
        provider = VeniceProvider(transport=chat_transport)
        app = App(provider=provider, keyholder=holder, environ={})
        lv = self.live(app)
        st, listed = lv.j("GET", "/api/judges?level=10")
        self.assertEqual(st, 200, listed)
        judge = listed["judges"][0]["id"]
        st, run = lv.j("POST", "/api/run", {
            "level": "L10",
            "judges": [judge],
            "text": "A short writing sample for the offline test.",
            "prompt": PROMPT,
            "certainty": "fast",
            "has_target": True,
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        stop = snap["report"]["adaptive_stop"]
        self.assertEqual(stop["mode"], "fast")
        self.assertEqual(stop["stop_reason"], "ONE_SIDED_BOUNDARY_CROSSED")
        self.assertEqual(stop["calls_made"], 4)
        self.assertEqual(len(snap["report"]["order"]["ratings"]), 4)

    def test_mock_adaptive_certainty_tolerates_unusable_canned_reply(self):
        app = App(provider=MockProvider(), environ={})
        lv = self.live(app)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(certainty="fast"))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        self.assertIsNone(snap["error"])
        self.assertGreaterEqual(snap["calls_made"], 4)
        self.assertGreaterEqual(snap["reads_failed"], 1)
        self.assertIn("adaptive_stop", snap["report"])
        self.assertNotEqual(snap["report"]["adaptive_stop"]["decision_status"], "failed")

    def test_cancel_stops_adaptive_ui_run_before_the_next_call(self):
        reached = threading.Event()
        release = threading.Event()

        def hook(i):
            if i == 0:
                reached.set()
                release.wait(10)

        app = App(provider=MockProvider(after_read=hook), environ={})
        lv = self.live(app)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(certainty="full"))
        self.assertEqual(st, 200, run)
        self.assertTrue(reached.wait(10))
        st, snap = lv.j("GET", "/api/status?job=" + run["job"])
        self.assertEqual(snap["status"], "running")
        lv.j("POST", "/api/cancel", {"job": run["job"]})
        release.set()
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "canceled")
        self.assertEqual(snap["calls_made"], 1)
        self.assertEqual(snap["report"]["result_label"], "Partial result")  # the read made before Cancel is kept

    def test_failed_ui_call_counts_reserved_dollars(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        judge = "mistral-small-3-2-24b-instruct"
        table = _write_table(folder.name, {judge: MADE_UP_USD_PER_CALL})
        reserved = MADE_UP_USD_PER_CALL * 2

        class FailingOnce(MockProvider):
            def complete(self, *, judge, text, key, read_index):
                if read_index == 0:
                    raise ProviderError("The mock read failed.")
                return super().complete(judge=judge, text=text, key=key, read_index=read_index)

        app = App(provider=FailingOnce(), environ={})
        lv = self.live(app)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(
            reads=6, max_dollars=reserved * 2, cost_table=table,
        ))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        stop = snap["report"]["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], "DOLLAR_LIMIT_REACHED")
        self.assertEqual(stop["decision_status"], "NOT_DECIDED_YET")
        self.assertEqual(snap["calls_made"], 2)
        self.assertEqual(snap["reads_failed"], 1)
        self.assertAlmostEqual(stop["dollars_counted"], reserved * 2)


COUNT_FUNCTIONS = (
    "validateCostInput", "timeLimitUsable", "validateTimeInput", "syncStoppingControls", "stoppingSummaryText",
    "certaintyOff", "fixedJudgeCount", "fixedCallsText", "upToReadsText", "judgeCountsText", "positiveCount",
    "readsDimensions", "readsMax", "applyReadsCap", "updateReadsNote", "costEstimateText", "updateCostEstimate",
    "drawReview", "cmpCertaintyOff", "cmpReadsManual", "cmpReadsDefault", "cmpCallsText", "limitsText", "drawCompareReview",
)
COUNT_HARNESS = r"""
const assert = require('assert');
const nodes = {}, posts = [];
function node(value) {
  return { value: value || '', checked: false, hidden: false, disabled: false, textContent: '', attrs: {}, rows: [],
    setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    appendChild(c) { this.rows.push(c.textContent); } };
}
function byId(id) { return nodes[id] || (nodes[id] = node()); }
function make(tag, text) { const n = node(); n.textContent = String(text); return n; }
function empty(n) { n.rows = []; return n; }
function say(id, text) { byId(id).textContent = text || ''; }
const S = { cfg: CFG, live: true, level: 'L10', picked: PICKED, disabledJudges: {}, measureMode: 'standard' };
function isJudgeDisabled(id) { return !!S.disabledJudges[id]; }
function disabledJudgeList() { return Object.keys(S.disabledJudges); }
function isPortfolioMode() { return false; }
function portfolioSampleCount() { return 1; }
function getScaleDisplay() { return { fullName: 'MHC', shortName: 'MHC' }; }
function ciSpec(v) { return { level: v }; }
function panelDisableWarning() { return { text: '', blocking: false }; }
function hasAnyLiveKey() { return true; }
function updateContextRail() {}
function cmpPoolCap() { return 418; }
let compareModels = [{ name: 'A', samples: ['one', 'two'] }];
function getValidCompareModels() { return compareModels; }
function message(res) { return res.data.error.message; }
let prices = { status: 200, data: { judges: 9, missing: 0, highest_per_read: 0.5, one_read_each: 1.8 } };
function call(method, path, body) { posts.push([method, path, body]); return Promise.resolve(prices); }
byId('certainty').value = '95%'; byId('stopCertaintyCheck').checked = true; byId('cmpCertainty').value = '95%';
"""


class TestCallCountsAndLimits(unittest.TestCase):
    """The page and the report give the true number of calls (RT-B-13, RT-D-14). A limit is never lost (RT-B-04)."""

    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def live_app(self):
        holder = KeyHolder(environ={})
        holder.set_session_key(FAKE_KEY)
        self.calls = []

        def transport(url, headers, body, timeout):
            self.calls.append(json.loads(body.decode("utf-8"))["model"])
            reply = decisions_transport if url.endswith("/decisions") else chat_transport
            return reply(url, headers, body, timeout)

        return self.live(App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={}))

    def mock_app(self):
        lv = self.live(App(provider=MockProvider(), environ={}))
        lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        return lv

    def page(self, body):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        st, cfg = self.live_app().j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(len(cfg["fixed_panels"]["L10"]), 9)
        # 15 staying judges at L10. The first nine are the ones a run with certainty Off uses.
        picked = cfg["fixed_panels"]["L10"] + ["other-%d" % i for i in range(6)]
        src = APP_JS.read_text(encoding="utf-8")
        script = COUNT_HARNESS.replace("CFG", json.dumps(cfg)).replace("PICKED", json.dumps(picked))
        script += "\n".join(_js_function(src, name) for name in COUNT_FUNCTIONS) + "\n" + body
        out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_server_refuses_a_null_or_empty_limit(self):
        lv = self.mock_app()
        for name in ("max_seconds", "max_dollars"):
            for value in (None, "", "5 min", "1,000"):
                st, err = lv.j("POST", "/api/run", test_stub.good_run(reads=1, **{name: value}))
                self.assertEqual((st, err.get("error")), (400, {
                    "code": "LIMIT_NOT_NUMBER", "message": REFUSALS["LIMIT_NOT_NUMBER"]}), (name, value))
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=1))
        self.assertEqual(st, 200, run)
        self.assertEqual(lv.wait(run["job"])["status"], "done")

    def test_live_report_denominator_is_judges_times_reads(self):
        lv = self.live_app()
        st, run = lv.j("POST", "/api/run", {"level": "L10", "text": "A short text.", "reads": 6, "has_target": False})
        self.assertEqual(st, 200, run)
        self.assertEqual(run["reads_planned"], 54)
        self.assertEqual(run["calls_note"], "9 judges x 6 reads = 54 calls will be made with your key.")
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap["error"])
        self.assertEqual(len(self.calls), 54)  # the number of calls is unchanged by this fix
        self.assertEqual(snap["reads_requested"], 6)
        self.assertEqual(snap["reads_planned"], 54)
        reads = snap["report"]["reads"]
        self.assertEqual((reads["requested"], reads["per_judge"], reads["judges_planned"]), (54, 6, 9))
        self.assertEqual(reads["ok"], 54)

    def test_mock_panel_and_adaptive_denominators(self):
        lv = self.mock_app()
        panel = ["mistral-small-3-2-24b-instruct"] + lv.j("GET", "/api/config")[1]["fixed_panels"]["L10"][:1]
        self.assertEqual(len(set(panel)), 2)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(judges=panel, reads=2))
        self.assertEqual(st, 200, run)
        self.assertEqual(lv.wait(run["job"])["report"]["reads"]["requested"], 4)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(judges=panel, reads=5, certainty="95%"))
        reads = lv.wait(run["job"])["report"]["reads"]
        self.assertEqual(reads["requested"], 5)
        self.assertNotIn("per_judge", reads)

    def test_review_line_gives_the_total_before_the_run(self):
        self.page(r"""
applyReadsCap(); drawReview();
assert.strictEqual(byId('runMsg').textContent, 'Up to 418 reads. The run stops earlier if the selected stopping rule is met.');
assert.strictEqual(byId('readsLabel').textContent, 'Maximum reads');
assert.ok(byId('readsNote').textContent.includes('19 items x 22 judges = 418') ||
          byId('readsNote').textContent.includes('24 items x 22 judges = 528'), byId('readsNote').textContent);
assert.ok(byId('readsNote').textContent.includes('The 22 judges are all the calibrated judges in this pack. 15 of them are staying judges at L10.'),
  byId('readsNote').textContent);
byId('stopCertaintyCheck').checked = false; syncStoppingControls();
byId('reads').value = '6'; byId('reads').setAttribute('data-reads-manual', '1');
drawReview();
assert.strictEqual(byId('runMsg').textContent, '9 judges x 6 reads = 54 calls.');
assert.strictEqual(byId('readsLabel').textContent, 'Reads per judge');
assert.ok(byId('readsNote').textContent.includes('this run uses 9 of those'), byId('readsNote').textContent);
S.disabledJudges[S.cfg.fixed_panels.L10[0]] = true; drawReview();
assert.strictEqual(byId('runMsg').textContent, '8 judges x 6 reads = 48 calls.');
S.disabledJudges = {}; S.live = false; S.picked = ['a', 'b']; drawReview();
assert.strictEqual(byId('runMsg').textContent, '2 judges x 6 reads = 12 calls. ' +
  '12 mock reads will be made. Nothing leaves this computer and nothing is billed.');
""")

    def test_compare_screen_gives_the_same_sentence(self):
        self.page(r"""
byId('cmpReads').value = '418'; drawCompareReview();
assert.strictEqual(byId('cmpCallsLine').textContent,
  'For each sample: Up to 418 reads. The run stops earlier if the selected stopping rule is met.');
assert.strictEqual(byId('cmpReadsTitle').textContent, 'Maximum reads per sample');
byId('cmpCertainty').value = ''; byId('cmpReads').value = String(cmpReadsDefault()); drawCompareReview();
assert.strictEqual(byId('cmpCallsLine').textContent, '9 judges x 6 reads = 54 calls for each sample, 108 calls in all.');
assert.strictEqual(byId('cmpReadsTitle').textContent, 'Reads per judge for each sample');
assert.ok(byId('cmpReviewSummary').rows.some(t => t.includes('9 judges x 6 reads = 54 calls')));
""")
        html = INDEX_HTML.read_text(encoding="utf-8")
        for name in ("readsLabel", "cmpReadsTitle", "cmpReadsSrLabel", "cmpCallsLine", "stopTimeError", "costEstimate", "costSuggest"):
            self.assertEqual(html.count('id="%s"' % name), 1, name)

    def test_custom_time_limit_is_checked_before_a_run(self):
        self.page(r"""
byId('stopTimeCheck').checked = true; byId('stopTimeSelect').value = 'custom';
for (const bad of ['', '5 min', '1,000', '0', '-5', '1e3', '9'.repeat(400)]) {
  byId('maxSeconds').value = bad; syncStoppingControls(); drawReview();
  assert.strictEqual(validateTimeInput(), false, bad);
  assert.strictEqual(byId('stopTimeError').textContent, 'Enter a positive number of seconds, such as 300.');
  assert.strictEqual(byId('runBtn').disabled, true, bad);
  assert.ok(!stoppingSummaryText().includes('max'), stoppingSummaryText());
}
for (const good of ['300', '0.5']) {
  byId('maxSeconds').value = good; drawReview();
  assert.strictEqual(byId('runBtn').disabled, false, good);
  assert.strictEqual(byId('stopTimeError').textContent, '');
}
byId('maxSeconds').value = '5 min'; byId('stopTimeCheck').checked = false; syncStoppingControls(); drawReview();
assert.strictEqual(byId('runBtn').disabled, false);
""")
        src = APP_JS.read_text(encoding="utf-8")
        start = src.index('byId("runBtn").addEventListener("click"')
        handler = src[start:src.index('call("POST", "/api/run", body)', start)]
        self.assertIn("if (!validateCostInput() || !validateTimeInput()) { return; }", handler)

    def test_first_live_run_suggests_a_cost_limit_and_estimates_the_cost(self):
        self.page(r"""
applyReadsCap(); byId('reads').value = '10'; byId('reads').setAttribute('data-reads-manual', '1');
drawReview();
assert.strictEqual(byId('costSuggest').hidden, false);
assert.strictEqual(posts.length, 0);
S.liveRunStarted = true; drawReview();
assert.strictEqual(byId('costSuggest').hidden, true);
S.liveRunStarted = false; byId('stopCostCheck').checked = true; byId('stopCostSelect').value = '5';
byId('costTable').value = '/made/up/table.json'; drawReview();
assert.strictEqual(byId('costSuggest').hidden, true);
const tick = () => new Promise(r => setTimeout(r, 1));
(async () => {
  await tick();
  assert.ok(byId('costEstimate').textContent.startsWith('Estimated cost: up to $5.00 for up to 10 reads'), byId('costEstimate').textContent);
  drawReview(); assert.strictEqual(posts.length, 1);
  byId('stopCertaintyCheck').checked = false; syncStoppingControls(); byId('reads').value = '6'; drawReview(); await tick();
  assert.ok(byId('costEstimate').textContent.startsWith('Estimated cost: up to $10.80 for 9 judges x 6 reads = 54 calls.'), byId('costEstimate').textContent);
  prices = { status: 200, data: { judges: 9, missing: 2, highest_per_read: 0.5, one_read_each: 1.8 } };
  byId('costTable').value = '/other.json'; drawReview(); await tick();
  assert.strictEqual(byId('costEstimate').textContent, 'Cost unknown: 2 of 9 judges are missing from this cost table.');
  prices = { status: 400, data: { error: { message: 'The local cost table could not be read.' } } };
  byId('costTable').value = '/bad.json'; drawReview(); await tick();
  assert.strictEqual(byId('costEstimate').textContent, 'The local cost table could not be read.');
})().catch(e => { console.error(e); process.exit(1); });
""")

    def test_cost_estimate_endpoint_prices_the_run_without_a_call(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        lv = self.live_app()
        st, run = lv.j("POST", "/api/run", {"level": "L10", "text": "A short text.", "reads": 1})
        lv.wait(run["job"])
        models = sorted(set(self.calls))
        self.assertEqual(len(models), 9)
        del self.calls[:]
        table = _write_table(folder.name, {model: MADE_UP_USD_PER_CALL for model in models})
        st, got = lv.j("POST", "/api/cost-estimate", {"level": "L10", "cost_table": table})
        self.assertEqual(st, 200, got)
        self.assertEqual((got["judges"], got["missing"]), (9, 0))
        self.assertAlmostEqual(got["highest_per_read"], MADE_UP_USD_PER_CALL * 2)
        self.assertAlmostEqual(got["one_read_each"], MADE_UP_USD_PER_CALL * 2 * 9)
        st, got = lv.j("POST", "/api/cost-estimate", {"level": "L10", "cost_table": table, "certainty": "95%"})
        self.assertEqual(got["judges"] - got["missing"], 9)
        self.assertGreater(got["missing"], 0)
        for body, code in (({"cost_table": folder.name + "/none.json"}, "COST_TABLE"), ({}, "COST_TABLE"),
                           ({"level": "L99", "cost_table": table}, "LEVEL_UNKNOWN"),
                           ({"cost_table": table, "disabled_judges": 3}, "DISABLED_JUDGES_INVALID")):
            st, err = lv.j("POST", "/api/cost-estimate", body)
            self.assertEqual((st, err["error"]["code"]), (400, code))
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
