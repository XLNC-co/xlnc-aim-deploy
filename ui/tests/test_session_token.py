# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Local-host hardening: the session token, the refused file-path fields, the variable names a key may come from and
random run ids. Everything runs offline. No assertion message holds a token of a started app."""
import contextlib
import hashlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_performer_measure_ui as PM  # noqa: E402
import test_stub  # noqa: E402
from aimui import __main__ as start  # noqa: E402
from aimui import labels, server  # noqa: E402
from aimui.adapter import VeniceProvider  # noqa: E402
from aimui.keystore import KeyError_, KeyStore  # noqa: E402
from aimui.server import App  # noqa: E402

HEADER = test_stub.SESSION_HEADER
NO_TOKEN = {HEADER: None}  # the shared client leaves out a header whose value is None
APP_JS = ROOT / "static" / "app.js"
FAKE_VALUE = "placeholder_env_text"
# These two files stay byte for byte as released: harbor/LAYER_MANIFEST.json lists these hashes.
UNCHANGED = ("static/access.js", "aimui/redact.py")

API_GETS = ("/api/active-pack", "/api/config", "/api/packs", "/api/judges", "/api/status?job=x", "/api/seats?level=9",
            "/api/seats/status", "/api/seats/example?level=9", "/api/seats/limits", "/api/access/status",
            "/api/diagnostics", "/api/telemetry", "/api/jobs", "/api/record?run=x")
API_POSTS = ("/api/key", "/api/key/env", "/api/key/forget", "/api/keys", "/api/keys/env", "/api/keys/forget",
             "/api/run", "/api/cancel", "/api/active/score", "/api/active/elicit", "/api/cost-estimate", "/api/mode",
             "/api/packs/verify", "/api/packs/install", "/api/packs/select", "/api/packs/remove", "/api/seats/score",
             "/api/seats/check", "/api/access/reach", "/api/journal/report", "/api/text-check", "/api/telemetry")


class TestSessionToken(test_stub.Base):
    def test_every_api_route_is_refused_without_the_token(self):
        self.assertEqual({p.split("?")[0] for p in API_GETS + API_POSTS},
                         {r for r in server.LOGGED_ROUTES if r.startswith("/api/")})
        lv = self.live(App(environ={}))
        for method, paths in (("GET", API_GETS + ("/api/nope",)), ("POST", API_POSTS + ("/api/nope",))):
            for path in paths:
                for sent in (NO_TOKEN, {HEADER: ""}, {HEADER: "wrong"}, {HEADER: "caf\xe9"}):
                    body = {} if method == "POST" else None
                    st, answer = lv.j(method, path, body, headers=sent)
                    self.assertEqual((st, answer["error"]["code"]), (401, "SESSION_TOKEN_REQUIRED"), (method, path))
                    self.assertEqual(answer["error"]["message"], labels.REFUSALS["SESSION_TOKEN_REQUIRED"])
        self.assertFalse(lv.app.keys.any_present())

    def test_the_token_opens_get_and_post_routes(self):
        lv = self.live(App(environ={}))
        self.assertEqual(lv.j("GET", "/api/config")[0], 200)
        self.assertEqual(lv.j("POST", "/api/key/forget", {})[0], 200)
        self.assertEqual(lv.j("GET", "/api/nope")[0], 404)

    def test_page_files_need_no_token_and_hold_none(self):
        lv = self.live(App(environ={}))
        for path in server.STATIC_FILES:
            st, _headers, raw = lv.req("GET", path, headers=NO_TOKEN)
            self.assertEqual(st, 200, path)
            self.assertNotIn(test_stub.TEST_TOKEN.encode(), raw, path)

    def test_the_token_reaches_no_answer_and_no_log_line(self):
        lv = self.live(App(environ={}))
        lv.j("GET", "/api/config")
        lv.j("GET", "/api/config?token=" + test_stub.TEST_TOKEN, headers=NO_TOKEN)
        lv.j("GET", "/api/diagnostics")
        self.assertNotIn(test_stub.TEST_TOKEN.encode(), b"".join(lv.bodies) + "\n".join(lv.log).encode("utf-8"))

    def test_an_app_built_without_a_token_skips_the_check(self):
        self.assertIsNone(App(environ={}).session_token)

    def test_the_entry_point_always_sets_a_fresh_token(self):
        tokens = []

        class Served:
            server_address = ("127.0.0.1", 8765)

            def serve_forever(self):
                pass

            def server_close(self):
                pass

        def bind(_port, app):
            tokens.append(app.session_token)
            return Served()

        kept = start._bind
        start._bind = bind
        self.addCleanup(setattr, start, "_bind", kept)
        for args in ([], ["--mock"], ["--live"], ["--port", "8765"]):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(start.main(args), 0)
            token = tokens[-1]
            self.assertTrue(isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", token) is not None, args)
            self.assertTrue(out.getvalue().count(token) == 1, args)
            self.assertTrue("Open http://127.0.0.1:8765/#token=%s " % token in out.getvalue(), args)
            self.assertFalse(token in err.getvalue(), args)
        self.assertEqual(len(set(tokens)), len(tokens))


class TestPageSendsTheToken(unittest.TestCase):
    """The page's one fetch call carries the header; no other script needs a change."""

    node = PM.TestPerformerMeasureUi.node
    PAGE = r"""
const assert = require('assert');
const seen = []; let answer = { status: 200, text: '{}' }; const handlers = {}; let reloads = 0;
const nodes = {}; const document = { getElementById: id => nodes[id] || (nodes[id] = { textContent: '' }) };
const byId = document.getElementById;
const window = { location: { hash: HASH, reload() { reloads += 1; } },
  addEventListener(name, fn) { handlers[name] = fn; } };
function fetch(path, opts) { seen.push([path, opts]); return Promise.resolve({ status: answer.status,
  headers: { get() { return null; } }, text: () => Promise.resolve(answer.text) }); }
"""

    def page(self, hash_text):
        src = APP_JS.read_text(encoding="utf-8")
        begin = src.index("  var SESSION_HEADER = ")
        block = src[begin:src.index("  function byId(id)", begin)]
        return "const HASH = %s;" % json.dumps(hash_text) + self.PAGE + block + PM.js_function(src, "call")

    def test_header_goes_on_every_call(self):
        self.node(self.page("#token=abc-DEF_123") + r"""
(async () => {
  await call('GET', '/api/config');
  await call('POST', '/api/packs/install', new ArrayBuffer(2), { 'X-AIM-Allow-Unsigned': '1' });
  seen.forEach(s => assert.strictEqual(s[1].headers['X-AIM-Session'], 'abc-DEF_123'));
  assert.strictEqual(seen[1][1].headers['X-AIM-Allow-Unsigned'], '1');
  assert.ok(!seen.some(s => s[0].includes('abc-DEF_123')));
})();
""")

    def test_page_opened_without_the_token_says_what_to_do(self):
        self.node(self.page("") + r"""
(async () => {
  answer = { status: 401, text: JSON.stringify({ error: { code: 'SESSION_TOKEN_REQUIRED', message: 'Open it again.' } }) };
  const got = await call('GET', '/api/config');
  assert.ok(!('X-AIM-Session' in seen[0][1].headers));
  assert.strictEqual(byId('pageMsg').textContent, 'Open it again.');
  assert.deepStrictEqual([got.status, got.data], [401, null], 'every caller gets an answer, and nothing to draw');
})();
""")

    def test_new_address_in_the_same_tab_loads_the_page_again(self):
        self.node(self.page("#token=old") + r"""
handlers.hashchange(); assert.strictEqual(reloads, 0);
window.location.hash = '#other'; handlers.hashchange(); assert.strictEqual(reloads, 0);
window.location.hash = '#token=new'; handlers.hashchange(); assert.strictEqual(reloads, 1);
""")

    def test_files_named_in_the_layer_manifest_are_unchanged(self):
        listed = (ROOT.parent / "harbor" / "LAYER_MANIFEST.json").read_text(encoding="utf-8")
        for name in UNCHANGED:
            digest = hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            self.assertIn('"ui/%s": "%s"' % (name, digest), listed)


class TestNoFilePathsOverHttp(test_stub.Base):
    def test_path_fields_are_refused_and_no_judge_is_called(self):
        calls = []

        def transport(*args, **_kwargs):
            calls.append(args)
            return 200, b"{}", {}

        keys = KeyStore(environ={"VENICE_API_KEY": FAKE_VALUE})
        live = App(provider=VeniceProvider(transport=transport), keyholder=keys, environ={})
        with tempfile.TemporaryDirectory() as folder:
            named = Path(folder) / "named.json"
            named.write_text("{}", encoding="utf-8")
            for app in (live, App(environ={})):
                lv = self.live(app)
                lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
                for field in ("prompt_path", "surfaces_path"):
                    for value in (str(named), "", None):
                        body = test_stub.good_run(**{field: value})
                        body["judges"] = [body["judge"]]
                        for path in ("/api/run", "/api/active/score"):
                            st, err = lv.j("POST", path, body)
                            self.assertEqual((st, err["error"]["code"]), (400, "BAD_REQUEST"), (path, field, value))
        self.assertEqual(calls, [])

    def test_a_typed_prompt_still_works(self):
        app = App(environ={})
        self.assertEqual(app._prompt_pair({"prompt": "SYSTEM: Rate it.\nUSER: {text}"})[1], "{text}")
        self.assertEqual(app._prompt_pair({}), app._prompt_pair({"prompt": "  "}))


class TestKeyVariableNames(test_stub.Base):
    def test_an_unrelated_variable_is_refused(self):
        environ = {"AWS_SECRET_ACCESS_KEY": FAKE_VALUE, "OTHER_SERVICE_API_KEY": FAKE_VALUE,
                   "VENICE_API_KEY": FAKE_VALUE, "AIM_LAB_API_KEY": FAKE_VALUE, "AIM_LAB_API_KEY\n": FAKE_VALUE,
                   "OPENAI_API_KEY": FAKE_VALUE}
        lv = self.live(App(environ=environ))
        base = "https://judge.example/v1"
        for name in ("AWS_SECRET_ACCESS_KEY", "OTHER_SERVICE_API_KEY", "VENICE_API_KEY", "AIM_LAB_API_KEY\n"):
            st, err = lv.j("POST", "/api/keys/env", {"provider": "custom", "env_name": name, "base_url": base})
            self.assertEqual((st, err["error"]["code"]), (400, "ENV_NAME_INVALID"), name)
        for name in ("AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY"):
            st, err = lv.j("POST", "/api/key/env", {"name": name})
            self.assertEqual((st, err["error"]["code"]), (400, "ENV_NAME_INVALID"), name)
        self.assertEqual(lv.app.keys.provider_status("custom")["env_name"], "AIM_CUSTOM_API_KEY")

    def test_the_default_name_and_the_aim_form_are_accepted(self):
        environ = {"OPENAI_API_KEY": FAKE_VALUE, "AIM_LAB_2_API_KEY": FAKE_VALUE, "AIM_CUSTOM_API_KEY": FAKE_VALUE}
        keys = KeyStore(environ=environ)
        for provider, name, base in (("openai", "OPENAI_API_KEY", None), ("openai", None, None),
                                     ("xai", "AIM_LAB_2_API_KEY", None),
                                     ("custom", "AIM_CUSTOM_API_KEY", "https://judge.example/v1"),
                                     ("custom", "AIM_LAB_2_API_KEY", "https://judge.example/v1")):
            keys.set_env_name(provider, name, base_url=base)
            self.assertTrue(keys.provider_status(provider)["key_present"], (provider, name))
        with self.assertRaises(KeyError_):
            keys.set_env_name("openai", ["OPENAI_API_KEY"])


class TestRandomRunIds(test_stub.Base):
    def test_run_ids_cannot_be_counted(self):
        lv = self.keyed(App(environ={}))
        ids = [lv.j("POST", "/api/run", test_stub.good_run(reads=1))[1]["job"] for _ in range(4)]
        self.assertEqual(len(set(ids)), 4)
        for job in ids:
            self.assertRegex(job, r"^job-[0-9a-f]{32}$")
            lv.wait(job)
        for number in range(6):
            self.assertEqual(lv.j("GET", "/api/status?job=job-%d" % number)[0], 404)


if __name__ == "__main__":
    unittest.main()
