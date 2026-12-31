# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The model id that live scoring sends is the one the pack routes name, never a dated judge identity (RT-B-14).
Every transport here records the request and answers locally: no test opens a connection."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub

from aim.deploy.live.rating import load_pack_manifest, load_routes
from aim.deploy.mhc_active_tasks import load_active_task_pack
from aimui.active import _default_judges, score_active_request
from aimui.adapter import ALLOWED_HOST, ProviderError, RoutingProvider, VeniceProvider
from aimui.keystore import KeyStore
from aimui.server import App

FAKE_KEY = "".join(["ui-", "fake-", "key-", "0014"])
TEXT = "A performer's text, long enough to be rated."
LEVELS = (8, 9, 10, 11, 12)
DATED = re.compile(r"@\d{4}-\d{2}-\d{2}$")
HOSTS = {"venice": ALLOWED_HOST,"openrouter": "openrouter.ai", "custom": "example.test"}


class Recorder:
    """Records the address and the model id of each request."""

    def __init__(self):
        self.sent = []

    @property
    def models(self):
        return [model for _url, model in self.sent]

    def __call__(self, url, headers, body, timeout):
        model = json.loads(body.decode("utf-8"))["model"]
        self.sent.append((url, model))
        if url.endswith("/decisions"):
            doc = {"model": model, "answers": {"q1": {"choice": "MHC order 10"}}}
        else:
            doc = {"model": model, "choices": [{"message": {"content": "STAGE: 10"}}]}
        return 200, json.dumps(doc).encode("utf-8"), {}


def pack_routes():
    _pack_id, manifest, _index = load_pack_manifest(None)
    return load_routes(manifest)


def dated_judge():
    """A judge of the default trio at L10 whose identity ends in @date."""
    return next(judge for judge in _default_judges(10)[0] if DATED.search(judge))


def store_for(provider):
    store = KeyStore(environ={})
    if provider == "custom":
        store.set_session_key("custom", FAKE_KEY, base_url="https://example.test/v1")
    else:
        store.set_session_key(provider, FAKE_KEY)
    return store


class TestActiveLiveRoutes(unittest.TestCase):
    def setUp(self):
        self.routes = pack_routes()
        self.task_id = load_active_task_pack()["tasks"][0]["task_id"]

    def expected(self, level):
        judges = _default_judges(level)[0]
        self.assertEqual(len(judges), 3)
        return [self.routes[judge]["model_id"] for judge in judges]

    def live(self, provider, store):
        lv = test_stub.Live(App(provider=provider, keyholder=store, environ={}))
        self.addCleanup(lv.close)
        return lv

    def assert_routed(self, sent, level):
        self.assertEqual(sent.models, self.expected(level))
        self.assertEqual([m for m in sent.models if DATED.search(m)], [])

    def test_most_default_trios_hold_a_dated_identity(self):
        """Without one, the tests below would prove nothing."""
        dated = [level for level in LEVELS if any(DATED.search(judge) for judge in _default_judges(level)[0])]
        self.assertEqual(dated, [8, 9, 10, 12])

    def test_active_scoring_in_the_app_sends_the_pack_route_on_every_host(self):
        for host in sorted(HOSTS):
            for level in LEVELS:
                with self.subTest(host=host, level=level):
                    sent, store = Recorder(), store_for(host)
                    lv = self.live(RoutingProvider(keystore=store, transport=sent), store)
                    body = {"level": "L%d" % level, "responses": {self.task_id: TEXT}}
                    st, ask = lv.j("POST", "/api/active/score", body)
                    self.assertEqual((st, ask.get("confirm_calls")), (200, 3), ask)
                    self.assertEqual(sent.sent, [])
                    st, run = lv.j("POST", "/api/active/score", dict(body, confirmed_calls=3))
                    self.assertEqual(st, 200, run)
                    snap = lv.wait(run["job"])
                    self.assertEqual((snap["status"], snap["reads_ok"]), ("done", 3), snap)
                    self.assert_routed(sent, level)
                    self.assertTrue(all("//%s/" % HOSTS[host] in url for url, _model in sent.sent), sent.sent)

    def test_active_scoring_in_one_step_sends_the_pack_route(self):
        for make in (lambda sent: VeniceProvider(transport=sent),
                     lambda sent: RoutingProvider(keystore=store_for("openrouter"), transport=sent)):
            for level in LEVELS:
                with self.subTest(level=level):
                    sent = Recorder()
                    report = score_active_request({"level": level, "responses": {self.task_id: TEXT}},
                                                  provider=make(sent), mock=False)
                    self.assertEqual(report["n_ratings"], 3)
                    self.assert_routed(sent, level)

    def test_a_passive_run_on_another_host_sends_the_pack_route(self):
        judge = dated_judge()
        for host in ("openrouter", "custom"):
            with self.subTest(host=host):
                sent, store = Recorder(), store_for(host)
                lv = self.live(RoutingProvider(keystore=store, transport=sent), store)
                st, run = lv.j("POST", "/api/run", {"level": "L10", "judges": [judge], "text": TEXT, "reads": 1})
                self.assertEqual(st, 200, run)
                self.assertEqual(lv.wait(run["job"])["status"], "done")
                self.assertEqual(set(sent.models), {self.routes[judge]["model_id"]})


class TestAdapterModelId(unittest.TestCase):
    def setUp(self):
        self.judge = dated_judge()

    def send(self, provider, **kwargs):
        provider.complete(judge=self.judge, text=TEXT, key=FAKE_KEY, read_index=0, **kwargs)

    def providers(self, sent, routes=None):
        yield VeniceProvider(transport=sent, routes=routes)
        for host in sorted(HOSTS):
            yield RoutingProvider(keystore=store_for(host), transport=sent, routes=routes)

    def test_a_dated_identity_is_never_a_model_id(self):
        """Also when no route is known, or when the caller hands over the identity as the model."""
        for kwargs in ({}, {"model": self.judge}):
            sent = Recorder()
            for provider in self.providers(sent):
                self.send(provider, **kwargs)
            self.assertEqual(sent.models, [self.judge.split("@")[0]] * 4)

    def test_the_routed_model_wins_on_every_host(self):
        routes = {self.judge: {"model_id": "another-name"}}
        for table, kwargs in ((routes, {}), (None, {"model": "another-name"})):
            sent = Recorder()
            for provider in self.providers(sent, table):
                self.send(provider, **kwargs)
            self.assertEqual(sent.models, ["another-name"] * 4)

    def test_a_routed_model_the_host_cannot_serve_is_refused_before_a_call(self):
        for host in ("openai", "xai"):
            sent = Recorder()
            with self.assertRaises(ProviderError) as caught:
                self.send(RoutingProvider(keystore=store_for(host), transport=sent), model="another-name")
            self.assertEqual((caught.exception.code, sent.sent), ("NO_ROUTE", []))


if __name__ == "__main__":
    unittest.main()
