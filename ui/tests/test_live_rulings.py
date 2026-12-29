# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests for multi-provider keys, MHC stage mapping, and usable-read caps."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aimui.adapter import (  # noqa: E402
    MockProvider, ProviderError, RoutingProvider, make_refuse_cross_host_redirect,
)
from aimui.keystore import KeyError_, KeyStore, validate_base_url  # noqa: E402
from aimui.panel import fallback_pool, resolve_calibrated_panel  # noqa: E402
from aimui.runner import attempts_cap_for  # noqa: E402
from aimui.server import App  # noqa: E402
from aimui.stages import stage_ci_for_range, stage_for_logit, stage_scale  # noqa: E402

FAKE_VENICE = "".join(["vn-", "fake-", "key-", "1001"])
FAKE_OR = "".join(["or-", "fake-", "key-", "1002"])
FAKE_CUSTOM = "".join(["cu-", "fake-", "key-", "1003"])


class TestMultiProviderKeys(unittest.TestCase):
    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def test_keystore_presence_and_secrets_cover_every_provider(self):
        store = KeyStore(environ={"OPENROUTER_API_KEY": FAKE_OR})
        store.set_session_key("venice", FAKE_VENICE)
        secrets = store.secrets()
        self.assertIn(FAKE_VENICE, secrets)
        self.assertIn(FAKE_OR, secrets)
        rows = {row["provider"]: row for row in store.keys_status()}
        self.assertEqual(set(rows), {"venice", "openrouter", "openai", "xai", "custom"})
        self.assertTrue(rows["venice"]["is_default"])
        self.assertTrue(rows["venice"]["key_present"])
        self.assertTrue(rows["openrouter"]["env_present"])
        self.assertFalse(rows["openai"]["supports_base_url"])
        self.assertTrue(rows["custom"]["supports_base_url"])
        blob = json.dumps(store.keys_status())
        self.assertNotIn(FAKE_VENICE, blob)
        self.assertNotIn(FAKE_OR, blob)

    def test_https_base_url_validation(self):
        self.assertEqual(validate_base_url("https://example.test/v1"), "https://example.test/v1")
        for bad in (
            "http://example.test/v1",
            "https://user:pass@example.test/v1",
            "https://example.test/v1 path",
            "https://example.test/\nv1",
            "ftp://example.test/v1",
            "https://169.254.169.254/v1",
            "https://[::ffff:169.254.169.254]/v1",
            "https://[fd00:ec2::254]/v1",
        ):
            with self.assertRaises(KeyError_):
                validate_base_url(bad)
        for good in (
            "https://10.0.0.5/v1",
            "https://192.168.1.10/v1",
            "https://llm.internal.corp/v1",
        ):
            self.assertEqual(validate_base_url(good), good)

    def test_keys_endpoints_and_config_metadata(self):
        app = App(environ={"OPENAI_API_KEY": FAKE_OR})
        lv = self.live(app)
        st, body = lv.j("POST", "/api/keys", {"provider": "openrouter", "api_key": FAKE_OR})
        self.assertEqual(st, 200, body)
        self.assertEqual(body["ok"], True)
        self.assertEqual(body["provider"], "openrouter")
        self.assertNotIn(FAKE_OR, json.dumps(body))
        st, env_body = lv.j("POST", "/api/keys/env", {"provider": "openai"})
        self.assertEqual(st, 200, env_body)
        st, bad = lv.j("POST", "/api/keys", {
            "provider": "custom", "api_key": FAKE_CUSTOM, "base_url": "http://example.test/v1",
        })
        self.assertEqual(st, 400)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertIn("key", cfg)
        self.assertEqual(len(cfg["keys"]), 5)
        by_id = {row["provider"]: row for row in cfg["keys"]}
        self.assertTrue(by_id["openrouter"]["key_present"])
        self.assertTrue(by_id["openai"]["env_present"])
        self.assertTrue(by_id["custom"]["supports_base_url"])
        blob = json.dumps(cfg)
        self.assertNotIn(FAKE_OR, blob)
        st, forgotten = lv.j("POST", "/api/keys/forget", {"provider": "openrouter"})
        self.assertEqual(st, 200, forgotten)
        self.assertFalse(forgotten["status"]["key_present"])

    def test_legacy_key_aliases_still_target_venice(self):
        lv = self.live(App(environ={}))
        st, body = lv.j("POST", "/api/key", {"key": FAKE_VENICE})
        self.assertEqual(st, 200)
        self.assertTrue(body["key_present"])
        st, cfg = lv.j("GET", "/api/config")
        self.assertTrue(cfg["key"]["key_present"])
        venice = [row for row in cfg["keys"] if row["provider"] == "venice"][0]
        self.assertTrue(venice["key_present"])
        st, forgotten = lv.j("POST", "/api/key/forget", {})
        self.assertEqual(st, 200)
        self.assertFalse(forgotten["key_present"])

    def test_non_venice_routing_note_and_redaction(self):
        store = KeyStore(environ={})
        store.set_session_key("custom", FAKE_CUSTOM, base_url="https://example.test/v1")

        def transport(url, headers, body, timeout):
            self.assertIn("example.test", url)
            self.assertNotIn(FAKE_CUSTOM, url)
            payload = {"model": json.loads(body.decode("utf-8"))["model"],
                       "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        provider = RoutingProvider(keystore=store, transport=transport)
        app = App(provider=provider, keyholder=store, environ={})
        lv = self.live(app)
        st, listed = lv.j("GET", "/api/judges?level=10")
        self.assertEqual(st, 200, listed)
        judge = listed["judges"][0]["id"]
        st, run = lv.j("POST", "/api/run", {
            "level": "L10",
            "judges": [judge],
            "text": "A short writing sample for the offline test.",
            "prompt": "SYS PROMPT FOR TEST",
            "reads": 1,
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        self.assertTrue(snap["routed_via_non_venice"] or snap["report"].get("routed_via_non_venice"))
        note = snap.get("non_venice_host_note") or snap["report"].get("non_venice_host_note")
        self.assertIn("calibrated on Venice.ai", note)
        blob = json.dumps(snap) + "\n".join(lv.log)
        self.assertNotIn(FAKE_CUSTOM, blob)


class TestStageMapping(unittest.TestCase):
    def test_canonical_cuts_sorted_and_matt_mapping(self):
        scale = stage_scale("mhc")
        logits = [row["logit"] for row in scale["cuts"]]
        self.assertEqual(logits, sorted(logits))
        self.assertEqual(scale["display_only_note"],
                         "Display only from Oct 25 linked cuts; not a certified level claim.")
        labels = {row["level"]: row["label"] for row in scale["levels"]}
        self.assertEqual(labels[11], "Formal")
        self.assertEqual(labels[12], "Systematic")
        stage = stage_for_logit(1.077)
        self.assertEqual(stage["level"], 12)
        self.assertEqual(stage["label"], "Systematic")
        ci = stage_ci_for_range(-0.28, 2.44)
        self.assertEqual(ci["low_level"], 11)
        self.assertEqual(ci["low_label"], "Formal")
        self.assertEqual(ci["high_level"], 13)
        self.assertEqual(ci["high_label"], "Metasystematic")

    def test_custom_scale_returns_null_stage_scale(self):
        self.assertIsNone(stage_scale("custom-safety"))
        app = App(environ={})
        cfg = app.config()
        self.assertEqual(cfg["scale_id"], "mhc")
        self.assertIsNotNone(cfg["stage_scale"])


class TestUsableCapTimeoutFallback(unittest.TestCase):
    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def keyed_mock(self, app=None):
        lv = self.live(app if app is not None else App(provider=MockProvider(), environ={}))
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        return lv

    def test_failed_reads_do_not_count_toward_usable_cap(self):
        lv = self.keyed_mock()
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=4))
        snap = lv.wait(run["job"])
        self.assertEqual(snap["reads_ok"], 4)
        self.assertGreaterEqual(snap["reads_failed"], 1)
        self.assertGreater(snap["calls_made"], 4)
        self.assertEqual(snap["attempts_cap"], attempts_cap_for(4))
        self.assertEqual(snap["report"]["attempts_cap"], attempts_cap_for(4))
        self.assertIn("do not count toward the usable-reads cap", snap["report"]["reads"]["note"])

    def test_attempts_cap_is_three_times_or_plus_six(self):
        self.assertEqual(attempts_cap_for(1), 7)
        self.assertEqual(attempts_cap_for(4), 12)
        self.assertEqual(attempts_cap_for(40), 120)

        class AlwaysFail(MockProvider):
            def complete(self, *, judge, text, key, read_index):
                raise ProviderError("down")

        lv = self.keyed_mock(App(provider=AlwaysFail(), environ={}))
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=2))
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        self.assertEqual(snap["reads_ok"], 0)
        self.assertEqual(snap["calls_made"], attempts_cap_for(2))
        self.assertLessEqual(snap["calls_made"], snap["attempts_cap"])

    def test_per_call_timeout_marks_timed_out(self):
        class Slow(MockProvider):
            def complete(self, *, judge, text, key, read_index):
                time.sleep(0.2)
                return "4"

        app = App(provider=Slow(), environ={}, call_timeout=0.05)
        lv = self.keyed_mock(app)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=1))
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        self.assertTrue(any(row.get("error_code") == "TIMED_OUT" for row in snap["iterations"]))
        self.assertEqual(snap["judge_progress"][0]["state"], "TIMED_OUT")
        self.assertEqual(snap["reads_ok"], 0)

    def test_terminal_pending_becomes_not_needed(self):
        reached = threading.Event()
        release = threading.Event()

        def hook(i):
            if i == 0:
                reached.set()
                release.wait(10)

        judges = ["mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash"]
        app = App(provider=MockProvider(after_read=hook), environ={})
        lv = self.keyed_mock(app)
        body = test_stub.good_run(reads=2)
        del body["judge"]
        body["judges"] = judges
        st, run = lv.j("POST", "/api/run", body)
        self.assertEqual(st, 200, run)
        self.assertTrue(reached.wait(10))
        lv.j("POST", "/api/cancel", {"job": run["job"]})
        release.set()
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "canceled")
        states = [row["state"] for row in snap["judge_progress"]]
        self.assertNotIn("PENDING", states)
        self.assertIn("NOT_NEEDED", states)
        skipped = [row for row in snap["judge_progress"] if row["state"] == "NOT_NEEDED"]
        self.assertTrue(skipped)
        self.assertEqual(skipped[0]["last_outcome"], "Skipped: not needed")

    def test_fallback_pool_includes_second_family_members_and_other_levels(self):
        panel = resolve_calibrated_panel(10)
        already = [row["identity"] for row in panel]
        pool = fallback_pool(10, already=already, ci_low=-0.28, ci_high=2.44)
        self.assertTrue(pool)
        ids = [row["identity"] for row in pool]
        self.assertEqual(len(ids), len(set(ids)))
        for ident in already:
            self.assertNotIn(ident, ids)
        covered = [row for row in pool if row.get("level") in (11, 12)]
        covered_ranks = [row["rank"] for row in covered if row.get("rank") is not None]
        self.assertEqual(covered_ranks, sorted(covered_ranks))


class TestSingleJudgeAdaptiveUsableCap(unittest.TestCase):
    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def keyed_mock(self, app):
        lv = self.live(app)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        return lv

    def test_single_judge_certainty_ignores_leading_failures_and_timeouts(self):
        from aim.deploy.tools.live_judge import load_adaptive_config

        class FailThenOk(MockProvider):
            def complete(self, *, judge, text, key, read_index):
                if read_index < 3:
                    raise ProviderError("leading failure")
                return "4" if read_index % 2 else "5"

        class TimeoutThenOk(MockProvider):
            def complete(self, *, judge, text, key, read_index):
                if read_index < 2:
                    time.sleep(0.2)
                return "4" if read_index % 2 else "5"

        for mode in ("full", "fast"):
            cfg = load_adaptive_config(mode)
            app = App(provider=FailThenOk(), environ={})
            lv = self.keyed_mock(app)
            st, run = lv.j("POST", "/api/run", test_stub.good_run(certainty=mode))
            self.assertEqual(st, 200, run)
            snap = lv.wait(run["job"])
            self.assertEqual(snap["status"], "done", snap)
            self.assertGreaterEqual(snap["reads_failed"], 3, mode)
            self.assertGreater(snap["reads_ok"], 0, mode)
            self.assertGreater(snap["calls_made"], snap["reads_ok"], mode)
            self.assertLessEqual(snap["reads_ok"], snap["reads_requested"], mode)
            self.assertEqual(snap["attempts_cap"], attempts_cap_for(snap["reads_requested"]), mode)
            stop = snap["report"]["adaptive_stop"]
            self.assertEqual(stop["mode"], mode)
            self.assertIn(stop["stop_reason"], (
                "STAGE_ISOLATED", "POOL_EXHAUSTED", "READ_CAP_REACHED", "READ_CAP",
                "SINGLE_SAMPLE_FLOOR",
            ))
            if stop["stop_reason"] == "SINGLE_SAMPLE_FLOOR":
                self.assertEqual(stop["decision_status"], "NOT_DECIDED_YET")
            if stop["stop_reason"] == "READ_CAP_REACHED":
                self.assertEqual(snap["reads_ok"], snap["reads_requested"], snap)

            app = App(provider=TimeoutThenOk(), environ={}, call_timeout=0.02)
            lv = self.keyed_mock(app)
            st, run = lv.j("POST", "/api/run", test_stub.good_run(certainty=mode))
            snap = lv.wait(run["job"])
            self.assertEqual(snap["status"], "done", snap)
            self.assertGreaterEqual(snap["reads_failed"], 2, mode)
            self.assertTrue(any(row.get("error_code") == "TIMED_OUT" for row in snap["iterations"]))
            self.assertGreater(snap["reads_ok"], 0, mode)
            self.assertGreater(snap["calls_made"], snap["reads_ok"], mode)

    def test_single_judge_certainty_stops_at_attempts_cap(self):
        from aim.deploy.tools.live_judge import load_adaptive_config

        class AlwaysFail(MockProvider):
            def complete(self, *, judge, text, key, read_index):
                raise ProviderError("down")

        class AlwaysTimeout(MockProvider):
            def complete(self, *, judge, text, key, read_index):
                time.sleep(0.2)
                return "4"

        for mode in ("full", "fast"):
            cfg = load_adaptive_config(mode)
            lv = self.keyed_mock(App(provider=AlwaysFail(), environ={}))
            st, run = lv.j("POST", "/api/run", test_stub.good_run(certainty=mode))
            snap = lv.wait(run["job"])
            cap = attempts_cap_for(snap["reads_requested"])
            self.assertEqual(snap["status"], "done", snap)
            self.assertEqual(snap["reads_ok"], 0, mode)
            self.assertEqual(snap["calls_made"], cap, mode)
            self.assertEqual(snap["attempts_cap"], cap, mode)
            self.assertNotIn("PENDING", [row["state"] for row in snap["judge_progress"]])

            lv = self.keyed_mock(App(provider=AlwaysTimeout(), environ={}, call_timeout=0.02))
            st, run = lv.j("POST", "/api/run", test_stub.good_run(certainty=mode))
            snap = lv.wait(run["job"])
            cap = attempts_cap_for(snap["reads_requested"])
            self.assertEqual(snap["status"], "done", snap)
            self.assertEqual(snap["reads_ok"], 0, mode)
            self.assertEqual(snap["calls_made"], cap, mode)
            self.assertTrue(all(row.get("error_code") == "TIMED_OUT" for row in snap["iterations"]))
            self.assertNotIn("PENDING", [row["state"] for row in snap["judge_progress"]])


class TestRedirectAndMetadataHardening(unittest.TestCase):
    def test_redirect_handler_refuses_cross_host_without_following(self):
        handler = make_refuse_cross_host_redirect("llm.example.test")
        req = type("Req", (), {"full_url": "https://llm.example.test/v1/chat/completions",
                               "headers": {"Authorization": "Bearer secret-token"},
                               "origin_req_host": "llm.example.test"})()
        with self.assertRaises(ProviderError) as caught:
            handler.redirect_request(
                req, None, 302, "Found",
                {"Location": "https://evil.example/steal"},
                "https://evil.example/steal",
            )
        self.assertEqual(caught.exception.code, "HOST_REFUSED")
        self.assertNotIn("secret-token", str(caught.exception))

        same = handler.redirect_request(
            type("Req", (), {
                "full_url": "https://llm.example.test/v1/chat/completions",
                "headers": {},
                "origin_req_host": "llm.example.test",
                "unverifiable": False,
                "get_method": lambda self: "POST",
            })(),
            None, 302, "Found", {},
            "https://llm.example.test/v1/chat/completions",
        )
        self.assertIsNotNone(same)

    def test_validate_base_url_blocks_metadata_and_allows_lan(self):
        with self.assertRaises(KeyError_):
            validate_base_url("https://169.254.169.254/v1")
        self.assertEqual(validate_base_url("https://10.0.0.5/v1"), "https://10.0.0.5/v1")
        self.assertEqual(validate_base_url("https://192.168.1.10/v1"), "https://192.168.1.10/v1")
        self.assertEqual(validate_base_url("https://llm.internal.corp/v1"), "https://llm.internal.corp/v1")


class TestCheckpointRulings(unittest.TestCase):
    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def test_openai_ambient_key_ignored_when_base_url_is_not_openai(self):
        fake = "".join(["oa-", "fake-", "key-", "2001"])
        store = KeyStore(environ={
            "OPENAI_API_KEY": fake,
            "OPENAI_BASE_URL": "http://localhost:4000",
        })
        row = store.provider_status("openai")
        self.assertFalse(row["key_present"])
        self.assertIsNone(row["source"])
        self.assertIsNone(store.get("openai"))
        store.set_session_key("venice", FAKE_VENICE)
        self.assertEqual(store.connected_count(), 1)
        official = KeyStore(environ={"OPENAI_API_KEY": fake, "OPENAI_BASE_URL": "https://api.openai.com/v1"})
        self.assertTrue(official.provider_status("openai")["key_present"])
        insecure = KeyStore(environ={"OPENAI_API_KEY": fake, "OPENAI_BASE_URL": "http://api.openai.com/v1"})
        self.assertFalse(insecure.provider_status("openai")["key_present"])
        self.assertIsNone(insecure.get("openai"))

    def test_certainty_aliases_and_reads_limits(self):
        from aimui.runner import READS_DEFAULT, certainty_z, clamp_reads, normalize_certainty, reads_max_for_pack
        from aimui.labels import REFUSALS
        from aimui.panel import pack_calibrated_summary
        summary = pack_calibrated_summary()
        cap = summary["max_usable_reads"]
        self.assertEqual(READS_DEFAULT, 30)
        self.assertEqual(reads_max_for_pack(), cap)
        self.assertEqual(clamp_reads(None, max_reads=cap), (min(30, cap), min(30, cap) != 30))
        app = App(provider=MockProvider(), environ={})
        lv_cfg = self.live(app)
        st, cfg = lv_cfg.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(cfg["limits"]["reads_max"], cap)
        self.assertEqual(cfg["pack_summary"]["calibrated_identities_total"], 22)
        self.assertEqual(cfg["pack_summary"]["max_usable_reads"], cap)
        self.assertEqual(cfg["limits"]["reads_default"], min(30, cap))
        self.assertEqual(normalize_certainty("99%"), "strict")
        self.assertEqual(normalize_certainty("95"), "full")
        self.assertEqual(normalize_certainty("80%"), "fast")
        self.assertEqual(certainty_z("strict"), 2.5758)
        self.assertIn("99%", REFUSALS["CERTAINTY_INVALID"])
        app = App(provider=MockProvider(), environ={})
        lv = self.live(app)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, err = lv.j("POST", "/api/run", test_stub.good_run(certainty="maybe"))
        self.assertEqual((st, err["error"]["code"]), (400, "CERTAINTY_INVALID"))
        st, run = lv.j("POST", "/api/run", test_stub.good_run(certainty="99%", reads=4))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["report"]["stopping_rules"]["certainty"], "strict")
        self.assertEqual(snap["report"]["stopping_rules"]["certainty_z"], 2.5758)
        self.assertNotIn("PENDING", [row["state"] for row in snap["judge_progress"]])
        self.assertNotIn("NOT_NEEDED", [row["state"] for row in snap["judge_progress"]])

    def test_mode_a_does_not_stop_on_one_sided_boundary(self):
        holder = __import__("aimui.keystore", fromlist=["KeyHolder"]).KeyHolder(environ={})
        fake = "".join(["vn-", "fake-", "key-", "3001"])
        holder.set_session_key(fake)

        def transport(url, headers, body, timeout):
            doc = json.loads(body.decode("utf-8"))
            payload = {"model": doc.get("model"), "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        from aimui.adapter import VeniceProvider
        app = App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={})
        lv = self.live(app)
        st, listed = lv.j("GET", "/api/judges?level=10")
        self.assertEqual(st, 200, listed)
        judge = listed["judges"][0]["id"]
        st, run = lv.j("POST", "/api/run", {
            "level": "L10",
            "judges": [judge],
            "text": "A short writing sample for the offline test.",
            "prompt": "SYS PROMPT FOR TEST",
            "certainty": "99%",
            "reads": 8,
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        stop = snap["report"]["adaptive_stop"]
        self.assertNotEqual(stop["stop_reason"], "ONE_SIDED_BOUNDARY_CROSSED")
        self.assertIn(stop["stop_reason"], ("STAGE_ISOLATED", "POOL_EXHAUSTED", "READ_CAP_REACHED"))
        self.assertFalse(snap["report"]["has_target"])
        self.assertGreaterEqual(snap["pool_total"], 1)
        self.assertEqual(snap["judges_used"], 1)
        self.assertNotIn("NOT_NEEDED", [row["state"] for row in snap["judge_progress"]])
        self.assertNotIn("PENDING", [row["state"] for row in snap["report"]["judge_progress"]])

    def test_mode_b_keeps_target_boundary_with_99_percent(self):
        holder = __import__("aimui.keystore", fromlist=["KeyHolder"]).KeyHolder(environ={})
        fake = "".join(["vn-", "fake-", "key-", "3002"])
        holder.set_session_key(fake)

        def transport(url, headers, body, timeout):
            doc = json.loads(body.decode("utf-8"))
            payload = {"model": doc.get("model"), "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        from aimui.adapter import VeniceProvider
        app = App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={})
        lv = self.live(app)
        st, listed = lv.j("GET", "/api/judges?level=10")
        judge = listed["judges"][0]["id"]
        st, run = lv.j("POST", "/api/run", {
            "level": "L10",
            "judges": [judge],
            "text": "A short writing sample for the offline test.",
            "prompt": "SYS PROMPT FOR TEST",
            "certainty": "99%",
            "has_target": True,
            "reads": 12,
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        self.assertTrue(snap["report"]["has_target"])
        self.assertEqual(snap["report"]["adaptive_stop"]["mode"], "strict")
        self.assertIn(snap["report"]["adaptive_stop"]["stop_reason"], (
            "ONE_SIDED_BOUNDARY_CROSSED", "READ_CAP_REACHED", "SE_TEST_BACKSTOP",
        ))

    def test_mode_a_pool_exhausted_scores_every_level(self):
        from aimui import seats
        from aimui.adapter import VeniceProvider
        from aimui.keystore import KeyHolder
        from aimui.panel import level_rows, scored_seatable_identities
        from aim.deploy.live.rating import load_pack_manifest, load_routes

        pack_id, manifest, _index = load_pack_manifest(None)
        routes = load_routes(manifest)

        def queryable(level):
            allowed = set(scored_seatable_identities(level, pack_id))
            rows, _routes = level_rows(level, pack_id)
            out = []
            for row in rows:
                ident = row.get("identity")
                if ident in allowed and ident in routes and ident not in out:
                    out.append(ident)
            return out

        holder = KeyHolder(environ={})
        holder.set_session_key("".join(["vn-", "fake-", "key-", "4001"]))
        calls = {"n": 0}

        def transport(url, headers, body, timeout):
            calls["n"] += 1
            stage = 8 + (calls["n"] % 5)
            payload = {"choices": [{"message": {"content": "STAGE: %d" % stage}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        pipe = seats.SeatPipe()
        app = App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={}, seat_pipe=pipe)
        lv = self.live(app)
        for level in (8, 9, 10, 11, 12):
            calls["n"] = 0
            st, run = lv.j("POST", "/api/run", {
                "level": "L%d" % level,
                "text": "A short writing sample for the offline pool test.",
                "prompt": "SYS PROMPT FOR TEST",
                "certainty": "99",
                "reads": 30,
                "has_target": False,
            })
            self.assertEqual(st, 200, run)
            snap = lv.wait(run["job"], limit=20000)
            self.assertEqual(snap["status"], "done", snap)
            report = snap["report"]
            blob = json.dumps(report)
            self.assertNotIn("IDENTITY_NOT_SEATABLE", blob)
            self.assertNotIn("IDENTITY_STRING_MISMATCH", blob)
            self.assertIn(report["adaptive_stop"]["stop_reason"], ("POOL_EXHAUSTED", "READ_CAP_REACHED", "SINGLE_SAMPLE_FLOOR"), report["adaptive_stop"])
            doc = report["score"]["document"]
            self.assertTrue(doc.get("scored"), doc)
            self.assertIsNotNone(doc.get("location"))
            self.assertIsNotNone(doc.get("se"))
            self.assertIsNotNone(report.get("stage"))
            self.assertIsNotNone(report.get("stage_range"))
            start_pool = set(queryable(level))
            seen_levels = report.get("scoring_levels_seen") or [level]
            expected = set()
            for seen in seen_levels:
                expected.update(queryable(int(seen)))
            self.assertEqual(report["pool_total"], len(expected))
            self.assertLess(report["pool_total"], 22)
            self.assertGreaterEqual(report["pool_total"], len(start_pool))
            scored_ids = {row["identity"] for row in report["order"]["ratings"]}
            seatable = set()
            for seen in seen_levels:
                seatable.update(scored_seatable_identities(int(seen), pack_id))
            self.assertTrue(scored_ids)
            self.assertTrue(scored_ids <= seatable)


if __name__ == "__main__":
    unittest.main()
