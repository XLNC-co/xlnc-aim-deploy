# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the live wizard path. Fake transport and fake keys only."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aimui.adapter import VeniceProvider  # noqa: E402
from aimui.keystore import KeyHolder  # noqa: E402
from aimui.server import App  # noqa: E402

FAKE_KEY = "".join(["ui-", "fake-", "key-", "0002"])
PROMPT = "SYS PROMPT FOR TEST"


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


class TestLiveWizardFlow(unittest.TestCase):
    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def test_keyless_default_app_stays_mock(self):
        app = App(environ={})
        self.assertTrue(app.provider.is_mock)
        lv = self.live(app)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertTrue(cfg["provider"]["mock"])
        self.assertFalse(cfg["key"]["key_present"])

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
