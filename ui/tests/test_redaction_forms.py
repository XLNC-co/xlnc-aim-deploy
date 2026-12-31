# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The log filter hides a key in its encoded forms too, and no unmatched path reaches the log.

Every key here is made up and joined at run time.
"""
import base64
import hashlib
import json
import re
import sys
import unittest
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub

from aimui import active, server
from aimui.adapter import MockProvider
from aimui.keystore import KeyStore
from aimui.redact import REDACTED
from aimui.server import App

SECRET = "".join(["made-", "up/", "k+y=", 'q"uo\\te', "?>~~", "7"])
SHORT = "".join(["made-", "up-", "prefix"])
LONG = SHORT + "-TAIL-9999"
TARGET = "".join(["tgt+", "made/", "up=", "42"])
# ui/aimui/redact.py stays byte for byte as released: harbor/LAYER_MANIFEST.json lists this hash.
REDACT_SHA256 = "5685f42fd12490fa51951a6cf2c3db83cfd93ee95bab6874771324b4358f5007"


def encoded_forms(value):
    raw = value.encode("utf-8")
    percent = quote(value, safe="")
    return {
        "exact": value,
        "percent": percent,
        "percent, lower-case hex": re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), percent),
        "percent, slash kept": quote(value),
        "json": json.dumps(value)[1:-1],
        "base64": base64.b64encode(raw).decode("ascii"),
        "base64, no padding": base64.b64encode(raw).decode("ascii").rstrip("="),
        "base64, url-safe": base64.urlsafe_b64encode(raw).decode("ascii"),
    }


class TestSecretForms(unittest.TestCase):
    def app(self, environ=None):
        return App(provider=MockProvider(), environ=environ or {}, log_sink=[])

    def test_every_encoded_form_is_redacted(self):
        app = self.app({"AIM_CUSTOM_API_KEY": SECRET})
        for name, form in encoded_forms(SECRET).items():
            with self.subTest(form=name):
                self.assertEqual(app.redact("before " + form + " after"), "before " + REDACTED + " after")

    def test_a_non_ascii_value_is_redacted_in_both_json_forms(self):
        value = "".join(["made-", "\u00fcp-", "value"])
        app = self.app({"AIM_CUSTOM_API_KEY": value})
        for ascii_only in (True, False):
            self.assertEqual(app.redact(json.dumps(value, ensure_ascii=ascii_only)), '"' + REDACTED + '"')

    def test_a_longer_key_leaves_no_tail_when_a_shorter_key_starts_it(self):
        # Venice is read first, so the short key would be replaced first without the sort.
        app = self.app({"VENICE_API_KEY": SHORT, "OPENAI_API_KEY": LONG})
        self.assertEqual(app.redact("long=%s short=%s" % (LONG, SHORT)), "long=%s short=%s" % (REDACTED, REDACTED))

    def test_the_list_runs_longest_first_without_repeats(self):
        found = KeyStore(environ={"VENICE_API_KEY": SHORT, "OPENAI_API_KEY": LONG, "XAI_API_KEY": SHORT}).secrets()
        self.assertEqual([len(s) for s in found], sorted((len(s) for s in found), reverse=True))
        self.assertEqual(len(found), len(set(found)))
        self.assertIn(SHORT, found)
        self.assertIn(LONG, found)

    def test_a_pasted_key_is_covered_too(self):
        app = self.app()
        app.keys.set_session_key("openai", SECRET)
        self.assertEqual(app.redact(quote(SECRET, safe="")), REDACTED)

    def test_no_key_gives_an_empty_list(self):
        self.assertEqual(KeyStore(environ={}).secrets(), [])

    def test_the_active_target_key_is_in_the_list(self):
        for name in active.TARGET_KEY_KEYS:
            with self.subTest(name=name):
                app = self.app({name: "  " + TARGET + "\n"})
                self.assertIn(TARGET, app.keys.secrets())
                self.assertEqual(app.redact("key " + TARGET), "key " + REDACTED)
                self.assertEqual(app.redact(quote(TARGET, safe="")), REDACTED)

    def test_the_filter_file_is_unchanged(self):
        found = hashlib.sha256((ROOT / "aimui" / "redact.py").read_bytes()).hexdigest()
        self.assertEqual(found, REDACT_SHA256)


class TestLoggedRoute(unittest.TestCase):
    def live(self):
        lv = test_stub.Live(App(provider=MockProvider(), environ={}))
        self.addCleanup(lv.close)
        return lv

    def test_an_unmatched_path_is_logged_as_unknown(self):
        lv = self.live()
        for method, path in (("GET", "/not-a-route-" + SHORT), ("POST", "/api/" + SHORT), ("GET", "/api/status/" + SHORT)):
            st, _hd, _body = lv.req(method, path, body={} if method == "POST" else None)
            self.assertEqual(st, 404)
        self.assertEqual(lv.log, ["GET unknown -> 404", "POST unknown -> 404", "GET unknown -> 404"])

    def test_a_refused_request_does_not_log_its_raw_path_either(self):
        lv = self.live()
        st, _hd, _body = lv.req("GET", "/" + SHORT, headers={"Host": "elsewhere.example"})
        self.assertEqual(st, 403)
        self.assertEqual(lv.log, ["GET unknown -> 403"])

    def test_a_known_route_keeps_its_name_and_drops_its_query(self):
        lv = self.live()
        lv.req("GET", "/api/status?job=" + SHORT)
        lv.req("GET", "/index.html")
        self.assertRegex(lv.log[0], r"^GET /api/status -> \d+$")
        self.assertEqual(lv.log[1], "GET /index.html -> 200")

    def test_every_route_in_the_server_has_a_log_name(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        handler = source[source.index("def do_GET(self):"):]
        served = set(re.findall(r'"(/(?:api|docs)/[A-Za-z/_.-]+)"', handler))
        self.assertGreater(len(served), 20)
        self.assertEqual(served | set(server.STATIC_FILES), set(server.LOGGED_ROUTES))


class TestTargetUrl(unittest.TestCase):
    def shown(self, url):
        return active.elicitation_config({"AIM_ACTIVE_TARGET_URL": url}, mock=False)["base_url"]

    def test_the_returned_url_has_no_user_info(self):
        for url, want in (
            ("https://someone:made-up-pw@host.example:8443/v1?a=b", "https://host.example:8443/v1?a=b"),
            ("https://someone@host.example/v1", "https://host.example/v1"),
            ("https://someone:made@up@host.example/v1", "https://host.example/v1"),
            ("http://someone:made-up-pw@[::1]:8000/v1", "http://[::1]:8000/v1"),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.shown(url), want)

    def test_a_url_with_no_user_info_is_returned_as_written(self):
        for url in ("https://host.example/v1/chat/completions", "http://localhost:8000/v1/", "HTTPS://Host.Example/V1?"):
            self.assertEqual(self.shown(url), url)

    def test_a_url_that_cannot_be_cleaned_is_not_returned(self):
        for url in ("someone:made-up-pw@host.example/v1", "https://someone:made/up@host.example/v1",
                    "https://someone:12#up@host.example/v1", "https://someone:pw@[bad/v1"):
            with self.subTest(url=url):
                config = active.elicitation_config({"AIM_ACTIVE_TARGET_URL": url}, mock=False)
                self.assertIsNone(config["base_url"])
                self.assertTrue(config["configured"])

    def test_the_browser_gets_the_clean_url(self):
        provider = MockProvider()
        provider.is_mock = False
        lv = test_stub.Live(App(provider=provider, environ={
            "AIM_ACTIVE_TARGET_URL": "https://someone:made-up-pw@host.example/v1"}))
        self.addCleanup(lv.close)
        st, payload = lv.j("GET", "/api/active-pack")
        self.assertEqual(st, 200)
        self.assertEqual(payload["elicitation"]["base_url"], "https://host.example/v1")
        self.assertNotIn(b"made-up-pw", b"".join(lv.bodies))

    def test_the_target_call_still_gets_the_url_as_configured(self):
        url = "https://someone:made-up-pw@host.example/v1"
        seen = []

        def opener(target, payload, key):
            seen.append((target, key))
            return "A reply."

        answer = active.elicit_active_responses(
            {"task_ids": ["MHC-ACT-L08-01"]}, mock=False, opener=opener,
            environ={"AIM_ACTIVE_TARGET_URL": url, "AIM_ACTIVE_TARGET_KEY": TARGET})
        self.assertEqual(seen, [(url, TARGET)])
        self.assertTrue(answer["ok"])


if __name__ == "__main__":
    unittest.main()
