# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the calibrated-panel loop and the live per-read trace."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aimui.adapter import MockProvider, ProviderError, VeniceProvider  # noqa: E402
from aimui.judges import OPEN_JUDGES  # noqa: E402
from aimui.keystore import KeyHolder  # noqa: E402
from aimui.server import App  # noqa: E402

FAKE_KEY = "".join(["ui-", "fake-", "key-", "0003"])
PROMPT = "SYS PROMPT FOR TEST"
MADE_UP_USD_PER_CALL = 0.10
STATUS_KEYS = (
    "job", "status", "reads_requested", "reads_clamped", "calls_made",
    "reads_ok", "reads_failed", "error", "report",
)
PANEL_KEYS = (
    "identity", "label", "provider", "family_group", "mcpk", "rank", "severity", "seat_se",
)
ITERATION_KEYS = (
    "step", "judge", "provider", "mcpk", "rank", "severity", "rating", "ok", "error",
    "error_code", "theta", "se", "se_delta", "latency_ms", "level", "is_placeholder",
)
PROGRESS_KEYS = (
    "judge", "provider", "mcpk", "rank", "state", "calls", "ok", "failed", "last_outcome",
    "error_code",
)
STOPPING_KEYS = ("certainty", "max_dollars", "max_seconds", "reads_requested")


def chat_transport(url, headers, body, timeout):
    doc = json.loads(body.decode("utf-8"))
    payload = {"model": doc["model"], "choices": [{"message": {"content": "STAGE: 10"}}]}
    return 200, json.dumps(payload).encode("utf-8"), {}


def mixed_transport(counter):
    def transport(url, headers, body, timeout):
        counter["n"] = counter.get("n", 0) + 1
        stage = 10 if counter["n"] % 2 else 11
        doc = json.loads(body.decode("utf-8"))
        payload = {"model": doc["model"], "choices": [{"message": {"content": "STAGE: %d" % stage}}]}
        return 200, json.dumps(payload).encode("utf-8"), {}
    return transport


def _write_table(folder, prices):
    path = Path(folder) / "made_up_cost_table.json"
    path.write_text(json.dumps({
        "schema": "aim.deploy.venice_call_cost.v1",
        "note": "Made-up test fixture. Not Venice prices.",
        "usd_per_call": prices,
    }), encoding="utf-8")
    return str(path)


def _level_rows(level):
    from aim.deploy.live.rating import load_pack_manifest
    from aim.deploy import pack_index as pi
    pack_id, manifest, _index = load_pack_manifest(None)
    raw = pi.read_pack_file(TREE, manifest, "table")
    doc = json.loads(raw.decode("utf-8"))
    release_no = manifest["files"]["table"]["release_no"]
    release = next(r for r in doc["calibrations"]["releases"] if r.get("release_no") == release_no)
    rows = [r for r in release["rows"] if r.get("order") == level and r.get("seatable") is True]
    return pack_id, rows


def expected_live_panel(level):
    _pack_id, rows = _level_rows(level)
    pickable = []
    for row in rows:
        if row.get("rank_after_hosting_cutoffs") is None:
            continue
        if row.get("not_pickable_after_utc"):
            continue
        if row.get("seat_scoring") != "SCORED":
            continue
        if row.get("severity_se_logit") is None:
            continue
        pickable.append(row)
    pickable.sort(key=lambda r: (r["rank_after_hosting_cutoffs"], r["identity"]))
    panel = []
    seen = set()
    for row in pickable:
        family = row.get("family_group")
        if family in seen:
            continue
        seen.add(family)
        panel.append(row)
    return panel


class TestPanelTrace(unittest.TestCase):
    def live(self, app):
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def keyed_mock(self, app=None):
        lv = self.live(app if app is not None else App(provider=MockProvider(), environ={}))
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        return lv

    def live_app(self, transport=None):
        holder = KeyHolder(environ={})
        holder.set_session_key(FAKE_KEY)
        provider = VeniceProvider(transport=transport or chat_transport)
        return App(provider=provider, keyholder=holder, environ={})

    def test_status_keeps_existing_keys_and_adds_trace_fields(self):
        lv = self.keyed_mock()
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=3))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        for key in STATUS_KEYS:
            self.assertIn(key, snap)
        self.assertIn("panel", snap)
        self.assertIn("iterations", snap)
        self.assertIn("judge_progress", snap)
        self.assertEqual(snap["status"], "done")
        self.assertEqual(len(snap["iterations"]), 3)
        self.assertEqual(snap["iterations"][0]["step"], 1)
        self.assertEqual(snap["iterations"][0]["judge"], OPEN_JUDGES[0])
        self.assertTrue(snap["iterations"][0]["is_placeholder"])
        self.assertIsNone(snap["iterations"][0]["mcpk"])
        self.assertGreaterEqual(snap["iterations"][0]["latency_ms"], 0)
        self.assertIsInstance(snap["iterations"][0]["latency_ms"], int)
        report = snap["report"]
        self.assertIn("panel", report)
        self.assertIn("iterations", report)
        self.assertIn("judge_progress", report)
        self.assertIn("stopping_rules", report)
        for key in STOPPING_KEYS:
            self.assertIn(key, report["stopping_rules"])
        self.assertIsNone(report["stopping_rules"]["certainty"])
        self.assertEqual(report["stopping_rules"]["reads_requested"], 3)
        self.assertIn("PLACEHOLDER", report["labels"]["scoring_placeholder"])
        self.assertEqual(report["score"]["state"], "PLACEHOLDER")

    def test_mock_iterations_update_placeholder_theta_and_se(self):
        lv = self.keyed_mock()
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=3))
        snap = lv.wait(run["job"])
        rows = snap["iterations"]
        self.assertEqual([row["rating"] for row in rows], [4, 5, 4])
        self.assertTrue(all(row["ok"] for row in rows))
        self.assertTrue(all(row["is_placeholder"] for row in rows))
        self.assertIsNone(rows[0]["theta"])
        self.assertIsNone(rows[0]["se"])
        self.assertIsNone(rows[0]["se_delta"])
        self.assertIsNotNone(rows[1]["theta"])
        self.assertIsNotNone(rows[1]["se"])
        self.assertIsNone(rows[1]["se_delta"])
        self.assertIsNotNone(rows[2]["se_delta"])
        self.assertEqual(rows[2]["se_delta"], round(rows[2]["se"] - rows[1]["se"], 6))
        self.assertEqual(snap["judge_progress"][0]["state"], "OK")
        self.assertEqual(snap["judge_progress"][0]["calls"], 3)
        self.assertEqual(snap["judge_progress"][0]["ok"], 3)
        self.assertIsNone(snap["iterations"][0]["error_code"])
        self.assertIsNone(snap["judge_progress"][0]["error_code"])

    def test_running_state_is_visible_on_status_during_a_read(self):
        reached = threading.Event()
        release = threading.Event()

        def hook(i):
            if i == 0:
                reached.set()
                release.wait(10)

        app = App(provider=MockProvider(after_read=hook), environ={})
        lv = self.keyed_mock(app)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=2))
        self.assertTrue(reached.wait(10))
        st, snap = lv.j("GET", "/api/status?job=" + run["job"])
        self.assertEqual(snap["status"], "running")
        states = {row["judge"]: row["state"] for row in snap["judge_progress"]}
        self.assertEqual(states[OPEN_JUDGES[0]], "RUNNING")
        release.set()
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        self.assertEqual(snap["judge_progress"][0]["state"], "OK")

    def test_unknown_single_mock_judge_is_still_rejected(self):
        lv = self.keyed_mock()
        st, err = lv.j("POST", "/api/run", test_stub.good_run(judge="not-an-open-judge-9"))
        self.assertEqual(st, 400)
        self.assertEqual(err["error"]["code"], "JUDGE_NOT_IN_PACK")

    def test_mock_panel_judges_list_rotates_and_stays_placeholder(self):
        lv = self.keyed_mock()
        judges = [OPEN_JUDGES[0], OPEN_JUDGES[1]]
        body = test_stub.good_run(reads=2)
        del body["judge"]
        body["judges"] = judges
        st, run = lv.j("POST", "/api/run", body)
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        used = [row["judge"] for row in snap["iterations"] if row["ok"]]
        self.assertGreaterEqual(len(set(used)), 2)
        self.assertTrue(all(row["is_placeholder"] for row in snap["iterations"]))
        self.assertTrue(all(row["mcpk"] is None for row in snap["panel"]))
        report = snap["report"]
        self.assertTrue(report["score"]["state"] in ("PLACEHOLDER", "EXTREME", "NO_SCOREABLE_READS"))
        blob = json.dumps(report).lower()
        self.assertIn("placeholder", blob)
        self.assertIn("not a measurement", report["labels"]["scoring_placeholder"].lower())

    def test_mock_panel_accepts_calibrated_identity_not_in_canned(self):
        extra = expected_live_panel(10)[0]["identity"]
        self.assertNotIn(extra, MockProvider.CANNED)
        lv = self.keyed_mock()
        body = test_stub.good_run(reads=2)
        del body["judge"]
        body["judges"] = [OPEN_JUDGES[0], extra]
        st, run = lv.j("POST", "/api/run", body)
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        judges_used = {row["judge"] for row in snap["iterations"]}
        self.assertIn(extra, judges_used)
        self.assertTrue(all(row["is_placeholder"] for row in snap["iterations"]))

    def test_live_omitted_judges_resolves_mcpk_panel(self):
        app = self.live_app()
        lv = self.live(app)
        st, run = lv.j("POST", "/api/run", {
            "level": "L10",
            "text": "A short writing sample for the offline test.",
            "prompt": PROMPT,
            "reads": 2,
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        expected = expected_live_panel(10)
        self.assertGreaterEqual(len(expected), 2)
        got_ids = [row["identity"] for row in snap["panel"]]
        self.assertEqual(got_ids, [row["identity"] for row in expected])
        self.assertEqual(snap["panel"][0]["rank"], expected[0]["rank_after_hosting_cutoffs"])
        self.assertEqual(snap["panel"][0]["mcpk"], expected[0]["mcpk"])
        self.assertEqual(snap["panel"][0]["family_group"], expected[0]["family_group"])
        self.assertEqual(snap["panel"][0]["severity"], expected[0]["severity_logit"])
        self.assertEqual(snap["panel"][0]["seat_se"], expected[0]["severity_se_logit"])
        families = [row["family_group"] for row in snap["panel"]]
        self.assertEqual(len(families), len(set(families)))
        used = [row["judge"] for row in snap["iterations"]]
        self.assertGreaterEqual(len(set(used)), 2)
        self.assertFalse(any(row["is_placeholder"] for row in snap["iterations"]))
        for key in PANEL_KEYS:
            self.assertIn(key, snap["panel"][0])
        for key in ITERATION_KEYS:
            self.assertIn(key, snap["iterations"][0])
        for key in PROGRESS_KEYS:
            self.assertIn(key, snap["judge_progress"][0])

    def test_live_running_theta_and_se_come_from_the_seat_scorer(self):
        counter = {}
        app = self.live_app(transport=mixed_transport(counter))
        lv = self.live(app)
        panel = expected_live_panel(10)
        judges = [panel[0]["identity"], panel[1]["identity"]]
        st, run = lv.j("POST", "/api/run", {
            "level": "L10",
            "judges": judges,
            "text": "A short writing sample for the offline test.",
            "prompt": PROMPT,
            "reads": 3,
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        scored = [row for row in snap["iterations"] if row["ok"] and row["theta"] is not None]
        self.assertTrue(scored, snap["iterations"])
        last = scored[-1]
        self.assertIsNotNone(last["se"])
        self.assertEqual(snap["report"]["score"]["state"], "CALIBRATED")
        doc = snap["report"]["score"]["document"]
        if doc and doc.get("scored"):
            self.assertEqual(last["theta"], doc.get("location"))
            self.assertEqual(last["se"], doc.get("se"))

    def test_live_failover_skips_a_judge_that_raises_provider_error(self):
        panel = expected_live_panel(10)
        first = panel[0]["identity"]
        second = panel[1]["identity"]

        def transport(url, headers, body, timeout):
            doc = json.loads(body.decode("utf-8"))
            model = doc["model"]
            if first in model or model == first:
                return 500, b"{}", {}
            payload = {"model": model, "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        app = self.live_app(transport=transport)
        lv = self.live(app)
        st, run = lv.j("POST", "/api/run", {
            "level": "L10",
            "judges": [first, second],
            "text": "A short writing sample for the offline test.",
            "prompt": PROMPT,
            "reads": 2,
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        progress = {row["judge"]: row for row in snap["judge_progress"]}
        self.assertEqual(progress[first]["state"], "ERROR")
        self.assertGreaterEqual(progress[first]["failed"], 1)
        self.assertIn(progress[second]["state"], ("OK", "RUNNING"))
        self.assertGreaterEqual(progress[second]["ok"], 1)
        self.assertTrue(any(row["judge"] == second and row["ok"] for row in snap["iterations"]))
        self.assertTrue(any(row["judge"] == first and row["ok"] is False for row in snap["iterations"]))

    def test_error_strings_are_redacted_in_iterations_and_progress(self):
        sentinel = test_stub.SENTINEL

        class Leaky(MockProvider):
            def complete(self, *, judge, text, key, read_index):
                raise ProviderError("provider failed with " + sentinel)

        app = App(provider=Leaky(), environ={})
        lv = self.keyed_mock(app)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=1))
        snap = lv.wait(run["job"])
        blob = json.dumps(snap)
        self.assertNotIn(sentinel, blob)
        self.assertTrue(snap["iterations"])
        self.assertIsNotNone(snap["iterations"][0]["error"])
        self.assertNotIn(sentinel, snap["iterations"][0]["error"])
        self.assertIn("[redacted]", snap["iterations"][0]["error"])
        outcome = snap["judge_progress"][0]["last_outcome"]
        self.assertIsNotNone(outcome)
        self.assertNotIn(sentinel, outcome)

    def test_mock_unusable_reply_sets_unparseable_error_code(self):
        lv = self.keyed_mock()
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=4))
        snap = lv.wait(run["job"])
        failed = [row for row in snap["iterations"] if not row["ok"]]
        self.assertTrue(failed)
        self.assertEqual(failed[0]["error"], "no usable category")
        self.assertEqual(failed[0]["error_code"], "UNPARSEABLE")
        self.assertTrue(any(row.get("error_code") == "UNPARSEABLE" for row in snap["iterations"]))
        self.assertTrue(any(row.get("error_code") == "UNPARSEABLE" for row in snap["report"]["iterations"]))

    def test_classify_unusable_reply_and_provider_error_code(self):
        from aimui.adapter import classify_unusable_reply
        self.assertEqual(classify_unusable_reply("   "), "EMPTY")
        self.assertEqual(classify_unusable_reply(""), "EMPTY")
        self.assertEqual(classify_unusable_reply("I cannot rate this."), "REFUSED")
        self.assertEqual(classify_unusable_reply("STAGE: 14"), "OFF_SCALE")
        self.assertEqual(classify_unusable_reply("STAGE: 4"), "OFF_SCALE")
        self.assertEqual(classify_unusable_reply("Rating: 9"), "UNPARSEABLE")
        self.assertEqual(classify_unusable_reply("score: -2"), "UNPARSEABLE")
        self.assertEqual(classify_unusable_reply("NS"), "UNPARSEABLE")
        err = ProviderError("plain", code="HTTP_401")
        self.assertEqual(err.code, "HTTP_401")
        self.assertEqual(str(err), "plain")

    def test_live_output_validity_codes_reach_the_trace(self):
        cases = (
            ({"finish_reason": "length", "content": "STAGE: 10"}, "TRUNCATED"),
            ({"content": "   "}, "EMPTY"),
            ({"content": "I cannot fulfill this request."}, "REFUSED"),
            ({"content": "STAGE: 14"}, "OFF_SCALE"),
            ({"content": "Rating: 9"}, "UNPARSEABLE"),
        )
        for spec, code in cases:
            def transport(url, headers, body, timeout, spec=spec):
                doc = json.loads(body.decode("utf-8"))
                choice = {"message": {"content": spec["content"]}}
                if "finish_reason" in spec:
                    choice["finish_reason"] = spec["finish_reason"]
                payload = {"model": doc["model"], "choices": [choice]}
                return 200, json.dumps(payload).encode("utf-8"), {}

            holder = KeyHolder(environ={})
            holder.set_session_key(FAKE_KEY)
            app = App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={})
            lv = self.live(app)
            st, listed = lv.j("GET", "/api/judges?level=10")
            self.assertEqual(st, 200, listed)
            judge = listed["judges"][0]["id"]
            st, run = lv.j("POST", "/api/run", {
                "level": "L10",
                "judges": [judge],
                "text": "A short writing sample for the offline test.",
                "prompt": PROMPT,
                "reads": 1,
            })
            self.assertEqual(st, 200, run)
            snap = lv.wait(run["job"])
            self.assertEqual(snap["iterations"][0]["ok"], False, snap)
            self.assertEqual(snap["iterations"][0]["error_code"], code, snap)
            self.assertEqual(snap["judge_progress"][0]["error_code"], code, snap)
            self.assertEqual(snap["judge_progress"][0]["state"], "ERROR")
            self.assertNotIn(FAKE_KEY, json.dumps(snap))

    def test_adaptive_panel_honors_certainty_dollars_and_seconds(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        judges = [OPEN_JUDGES[0], OPEN_JUDGES[1]]
        table = _write_table(folder.name, {judges[0]: MADE_UP_USD_PER_CALL, judges[1]: MADE_UP_USD_PER_CALL})
        reserved = MADE_UP_USD_PER_CALL * 2
        lv = self.keyed_mock()
        body = test_stub.good_run(reads=8, certainty="fast", max_dollars=reserved * 2, cost_table=table)
        del body["judge"]
        body["judges"] = judges
        st, run = lv.j("POST", "/api/run", body)
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        self.assertEqual(snap["report"]["stopping_rules"]["certainty"], "fast")
        self.assertEqual(snap["report"]["stopping_rules"]["max_dollars"], reserved * 2)
        self.assertIn("adaptive_stop", snap["report"])
        self.assertLessEqual(snap["calls_made"], 4)
        self.assertGreaterEqual(len({row["judge"] for row in snap["iterations"]}), 1)

        app = App(provider=MockProvider(delay=0.05), environ={})
        lv = self.keyed_mock(app)
        body = test_stub.good_run(reads=8, certainty="full", max_seconds=0.06)
        del body["judge"]
        body["judges"] = judges
        st, run = lv.j("POST", "/api/run", body)
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        self.assertEqual(snap["report"]["adaptive_stop"]["stop_reason"], "ELAPSED_TIME_LIMIT_REACHED")
        self.assertEqual(snap["report"]["stopping_rules"]["certainty"], "full")
        self.assertEqual(snap["report"]["stopping_rules"]["max_seconds"], 0.06)
        self.assertLess(snap["calls_made"], 8)

    def test_live_adaptive_panel_uses_certainty_stop(self):
        counter = {}
        app = self.live_app(transport=mixed_transport(counter))
        lv = self.live(app)
        panel = expected_live_panel(10)
        judges = [row["identity"] for row in panel[:3]]
        st, run = lv.j("POST", "/api/run", {
            "level": "L10",
            "judges": judges,
            "text": "A short writing sample for the offline test.",
            "prompt": PROMPT,
            "certainty": "fast",
            "has_target": True,
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        self.assertEqual(snap["report"]["adaptive_stop"]["mode"], "fast")
        self.assertEqual(snap["report"]["stopping_rules"]["certainty"], "fast")
        self.assertGreaterEqual(snap["calls_made"], 1)
        self.assertTrue(snap["report"]["iterations"])
        self.assertEqual(snap["report"]["panel"][0]["identity"], judges[0])


if __name__ == "__main__":
    unittest.main()
