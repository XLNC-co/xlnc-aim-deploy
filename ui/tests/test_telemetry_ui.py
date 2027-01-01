# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The optional anonymous count in the local app: the question, the answer routes, and a completed seat score.

The sender is replaced in every test, and any real outside connection fails the test. Loopback to the test server is
allowed, as in the other UI tests.
"""
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_stub  # noqa: E402
from aimui.server import App  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from aim.deploy import telemetry as T
from aim.deploy._build import VERSION  # noqa: E402

ORDER = ROOT / "data" / "seat_orders" / "order_l10.json"


class TestUiTelemetry(test_stub.Base):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.envp = mock.patch.dict(os.environ, {"AIM_DEPLOY_HOME": str(Path(self.tmp.name) / "cfg")})
        self.envp.start()
        self.addCleanup(self.envp.stop)
        self.addCleanup(self.tmp.cleanup)
        self.sent = []
        real_connect = socket.socket.connect

        def guard(sock, addr, *a, **k):
            if isinstance(addr, tuple) and addr[0] in ("127.0.0.1", "::1"):
                return real_connect(sock, addr, *a, **k)
            raise AssertionError("an outside connection was opened")

        for p in (mock.patch.object(T, "_post", side_effect=lambda *a: self.sent.append(a)),
                  mock.patch.object(T, "PLACEHOLDER", False),
                  mock.patch("socket.socket.connect", guard)):
            p.start()
            self.addCleanup(p.stop)

    def test_the_question_is_asked_once_and_no_is_the_default(self):
        lv = self.live(App(environ={}))
        st, s = lv.j("GET", "/api/telemetry")
        self.assertEqual(st, 200)
        self.assertTrue(s["ask"])
        self.assertFalse(s["enabled"])
        self.assertEqual(s["payload"], {"event": "first_score_completed", "version": VERSION})
        st, s = lv.j("POST", "/api/telemetry", {"choice": "no"})
        self.assertEqual((st, s["ask"], s["answer"]), (200, False, "no"))
        self.assertEqual(lv.j("POST", "/api/telemetry", {"choice": "maybe"})[0], 400)
        self.assertEqual(lv.j("POST", "/api/telemetry", {"choice": "yes", "extra": 1})[0], 400)
        self.assertEqual(self.sent, [])

    def test_routes_need_the_session_token(self):
        lv = self.live(App(environ={}))
        self.assertEqual(lv.j("GET", "/api/telemetry", headers={"X-AIM-Session": ""})[0], 401)
        self.assertEqual(lv.j("POST", "/api/telemetry", {"choice": "yes"}, headers={"X-AIM-Session": ""})[0], 401)

    def test_a_completed_seat_score_sends_once_only_after_yes(self):
        lv = self.live(App(environ={}))
        order = ORDER.read_bytes()
        st, doc = lv.j("POST", "/api/seats/score", raw=order)
        self.assertEqual(st, 200)
        self.assertEqual(self.sent, [])
        lv.j("POST", "/api/telemetry", {"choice": "yes"})
        st, doc = lv.j("POST", "/api/seats/score", raw=order)
        self.assertEqual(st, 200)
        for _ in range(50):
            if self.sent:
                break
            import time
            time.sleep(0.05)
        lv.j("POST", "/api/seats/score", raw=order)
        import time
        time.sleep(0.3)
        self.assertEqual(len(self.sent), 1)
        url, body, timeout = self.sent[0]
        self.assertEqual(json.loads(body), {"event": "first_score_completed", "version": VERSION})

    def test_the_readiness_check_is_not_a_completed_score(self):
        lv = self.live(App(environ={}))
        lv.j("POST", "/api/telemetry", {"choice": "yes"})
        lv.j("GET", "/api/seats/status")
        import time
        time.sleep(0.3)
        self.assertEqual(self.sent, [])

    def test_environment_opt_out_hides_the_question(self):
        with mock.patch.dict(os.environ, {"DO_NOT_TRACK": "1"}):
            lv = self.live(App(environ={}))
            st, s = lv.j("GET", "/api/telemetry")
            self.assertEqual((s["ask"], s["enabled"]), (False, False))

    def test_the_page_has_equal_buttons_and_no_first(self):
        html = (ROOT / "ui" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="telemetryNo" class="telemetry-choice"', html)
        self.assertIn('id="telemetryYes" class="telemetry-choice"', html)
        js = (ROOT / "ui" / "static" / "telemetry.js").read_text(encoding="utf-8")
        self.assertIn("dialog.open(box, noBtn", js)
        self.assertIn('answer("no")', js)
