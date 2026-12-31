# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of adaptive early stopping on live_judge. Fake reads only; zero network calls."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from aim.deploy.live.rating import list_level_identities
from aim.deploy.tools import live_judge
from aim.deploy import mcp
from aim.deploy import sequential_test as SQ
from aim.deploy.ladder import open_pack_stop_config

TREE = Path(__file__).resolve().parents[1]
FAKE_KEY = "".join(["cli-", "fake-", "key-", "adapt"])
UNSCORED_JUDGE = "llama-3.3-70b"  # listed at L10 in the default pack, with no seat standard error


def _prompt_file(folder):
    path = Path(folder) / "prompt.txt"
    path.write_text("SYS\n", encoding="utf-8")
    return str(path)


def _text_file(folder):
    path = Path(folder) / "sample.txt"
    path.write_text("A short writing sample for the offline test.\n", encoding="utf-8")
    return str(path)


class TestLiveJudgeAdaptive(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = self.tmp.name
        self.prompt = _prompt_file(self.folder)
        self.text = _text_file(self.folder)
        self.judge = list_level_identities(10)[0]
        self.calls = []

    def _run(self, argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or {}, clear=False):
            with redirect_stdout(out), redirect_stderr(err):
                status = live_judge.main(argv)
        return status, out.getvalue(), err.getvalue()

    def _fake_rate(self, category=5):
        def rate_one(*, identity, model, text, sys_prompt, user_template, key, surfaces, transport=None):
            self.calls.append(identity)
            return {"identity": identity, "category": category, "order": 10.0, "surface": "chat_completions"}
        return rate_one

    def _live(self, extra, category=5):
        argv = ["--live", "--level", "10", "--judges", self.judge, "--text", self.text,
                "--prompt", self.prompt] + extra
        with mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=self._fake_rate(category)):
            return self._run(argv, env={"VENICE_API_KEY": FAKE_KEY})

    def test_help_explains_mode_se_target_and_max_calls(self):
        status, out, err = self._run(["--help"])
        self.assertEqual(status, 0)
        self.assertEqual(err, "")
        self.assertIn("--mode fast|full", out)
        self.assertIn("80%", out)
        self.assertIn("95%", out)
        self.assertIn("--se-target", out)
        self.assertIn("SE_test", out)
        self.assertIn("--max-calls", out)
        self.assertIn("hard ceiling", out.lower())

    def test_fixed_reads_unchanged_without_mode_or_se_target(self):
        status, out, err = self._live(["--reads", "2"])
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.calls), 2)
        order = json.loads(out)
        self.assertEqual(order["schema"], "aim.deploy.seat_order.v1")
        self.assertEqual(len(order["ratings"]), 2)
        self.assertNotIn("adaptive_stop", order)
        self.assertEqual(set(order), {"schema", "level", "ratings"})

    def test_invalid_mode_is_refused_before_any_call(self):
        with mock.patch("aim.deploy.tools.live_judge.rate_one") as send:
            status, out, err = self._run(["--live", "--level", "10", "--judges", self.judge, "--text", self.text,
                                          "--prompt", self.prompt, "--mode", "medium"],
                                         env={"VENICE_API_KEY": FAKE_KEY})
        self.assertEqual(status, 64)
        self.assertIn("--mode", err)
        send.assert_not_called()

    def test_invalid_se_target_values_are_refused(self):
        for bad in ("0", "-0.35", "nan", "inf", "nope", ""):
            argv = ["--live", "--level", "10", "--judges", self.judge, "--text", self.text,
                    "--prompt", self.prompt, "--se-target", bad]
            if bad == "":
                argv = ["--live", "--level", "10", "--judges", self.judge, "--text", self.text,
                        "--prompt", self.prompt, "--se-target"]
            with mock.patch("aim.deploy.tools.live_judge.rate_one") as send:
                status, out, err = self._run(argv, env={"VENICE_API_KEY": FAKE_KEY})
            self.assertEqual(status, 64, bad)
            self.assertIn("--se-target", err)
            send.assert_not_called()

    def test_mode_fast_stops_at_canonical_eighty_percent_boundary(self):
        cfg = open_pack_stop_config(SQ.MODE_FAST)
        self.assertEqual(cfg.confidence, 0.80)
        self.assertEqual(cfg.boundary_z, 1.65)
        status, out, err = self._live(["--mode", "fast", "--max-calls", "12"])
        self.assertEqual(status, 0, err)
        doc = json.loads(out)
        stop = doc["adaptive_stop"]
        self.assertEqual(stop["mode"], "fast")
        self.assertEqual(stop["stop_reason"], SQ.REASON_ONE_SIDED)
        self.assertEqual(stop["decision_status"], SQ.ABOVE)
        self.assertEqual(stop["calls_made"], 4)
        self.assertEqual(len(self.calls), 4)
        self.assertLess(stop["calls_made"], 12)
        self.assertIsInstance(stop["se_test"], float)
        self.assertGreater(stop["se_test"], 0)
        self.assertEqual(doc["order"]["schema"], "aim.deploy.seat_order.v1")
        self.assertEqual(len(doc["order"]["ratings"]), 4)

    def test_mode_full_uses_canonical_ninety_five_percent_and_keeps_reading(self):
        cfg = open_pack_stop_config(SQ.MODE_FULL)
        self.assertEqual(cfg.confidence, 0.95)
        self.assertEqual(cfg.boundary_z, 2.55)
        status, out, err = self._live(["--mode", "full", "--max-calls", "8"])
        self.assertEqual(status, 0, err)
        doc = json.loads(out)
        stop = doc["adaptive_stop"]
        self.assertEqual(stop["mode"], "full")
        self.assertEqual(stop["calls_made"], 8)
        self.assertEqual(stop["max_calls"], 8)
        self.assertEqual(len(self.calls), 8)
        self.assertEqual(stop["stop_reason"], SQ.REASON_COST_STOP)
        self.assertNotEqual(stop["decision_status"], SQ.ABOVE)

    def test_fast_stops_sooner_than_full_on_the_same_reads(self):
        status_fast, out_fast, err_fast = self._live(["--mode", "fast", "--max-calls", "10"])
        self.assertEqual(status_fast, 0, err_fast)
        fast_calls = json.loads(out_fast)["adaptive_stop"]["calls_made"]
        self.calls = []
        status_full, out_full, err_full = self._live(["--mode", "full", "--max-calls", "10"])
        self.assertEqual(status_full, 0, err_full)
        full_calls = json.loads(out_full)["adaptive_stop"]["calls_made"]
        self.assertEqual(fast_calls, 4)
        self.assertEqual(full_calls, 10)
        self.assertLess(fast_calls, full_calls)

    def test_se_target_stops_when_canonical_se_test_reaches_target(self):
        status, out, err = self._live(["--se-target", "0.70", "--max-calls", "12"])
        self.assertEqual(status, 0, err)
        doc = json.loads(out)
        stop = doc["adaptive_stop"]
        self.assertIsNone(stop["mode"])
        self.assertEqual(stop["se_target"], 0.70)
        self.assertEqual(stop["stop_reason"], SQ.REASON_SE_BACKSTOP)
        self.assertLessEqual(stop["se_test"], 0.70)
        self.assertEqual(stop["calls_made"], 2)
        self.assertEqual(len(self.calls), 2)

    def test_mode_and_se_target_together_stop_on_the_first_rule_that_fires(self):
        status, out, err = self._live(["--mode", "full", "--se-target", "0.70", "--max-calls", "12"])
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(stop["mode"], "full")
        self.assertEqual(stop["calls_made"], 2)
        self.assertEqual(stop["stop_reason"], SQ.REASON_SE_BACKSTOP)
        self.assertLessEqual(stop["se_test"], 0.70)

    def test_max_calls_is_hard_ceiling_in_adaptive_mode(self):
        status, out, err = self._live(["--mode", "full", "--max-calls", "3"])
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(stop["calls_made"], 3)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(stop["max_calls"], 3)
        self.assertEqual(stop["stop_reason"], SQ.REASON_COST_STOP)

    def test_adaptive_dry_run_makes_no_call_and_names_the_ceiling(self):
        with mock.patch("aim.deploy.live.venice.urllib_transport") as send:
            status, out, err = self._run(["--dry-run", "--level", "10", "--judges", self.judge, "--text", self.text,
                                          "--prompt", self.prompt, "--mode", "fast", "--max-calls", "9"])
        self.assertEqual(status, 0, err)
        self.assertIn("0 network calls", out)
        self.assertIn("adaptive", out)
        self.assertIn("9", out)
        send.assert_not_called()

    def test_two_texts_each_keep_their_own_read_cap(self):
        items = Path(self.folder) / "items.json"
        first = "First sample text for the offline test."
        second = "Second sample text for the offline test."
        items.write_text(json.dumps([first, second]), encoding="utf-8")
        seen = []

        def rate_one(*, identity, model, text, sys_prompt, user_template, key, surfaces, transport=None):
            seen.append(text)
            self.calls.append(identity)
            return {"identity": identity, "category": 5, "order": 10.0, "surface": "chat_completions"}

        argv = ["--live", "--level", "10", "--judges", self.judge, "--items", str(items),
                "--prompt", self.prompt, "--mode", "full"]
        with mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=rate_one):
            status, out, err = self._run(argv, env={"VENICE_API_KEY": FAKE_KEY})
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(seen.count(first), 40)
        self.assertEqual(seen.count(second), 40)
        self.assertEqual(len(self.calls), 80)
        self.assertEqual(stop["calls_made"], 80)
        self.assertEqual(stop["stop_reason"], SQ.REASON_READ_CAP)
        self.assertEqual(stop["decision_status"], SQ.NOT_DECIDED_YET)

    def _refused_before_any_call(self, extra, *, judges=None, status=5, code="SCORER_UNAVAILABLE", key=True,
                                 start="--live"):
        self.calls = []
        argv = [start, "--level", "10", "--judges", judges or self.judge, "--text", self.text,
                "--prompt", self.prompt] + extra
        with mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=self._fake_rate()):
            got, out, err = self._run(argv, env={"VENICE_API_KEY": FAKE_KEY if key else ""})
        self.assertEqual(self.calls, [], extra)
        self.assertEqual(got, status, (extra, err))
        self.assertIn("No judge was called.", err)
        self.assertEqual(json.loads(out)["refusal"]["code"], code)

    def test_python_without_numpy_refuses_before_any_call(self):
        with mock.patch.dict(sys.modules, {"numpy": None}):
            for extra in (["--se-target", "0.6"], ["--mode", "fast"], ["--reads", "2", "--score"]):
                self._refused_before_any_call(extra)
            for extra in (["--score"], ["--mode", "full"]):
                self._refused_before_any_call(extra, start="--dry-run", key=False)

    def test_judge_with_no_seat_standard_error_refuses_before_any_call(self):
        both = self.judge + "," + UNSCORED_JUDGE
        for judges in (UNSCORED_JUDGE, both):
            for extra in (["--se-target", "0.6"], ["--mode", "full"], ["--score"]):
                self._refused_before_any_call(extra, judges=judges, status=3, code="SEAT_SE_MISSING")
            self._refused_before_any_call(["--score"], judges=judges, status=3, code="SEAT_SE_MISSING",
                                          start="--dry-run")

    def test_dry_run_and_live_agree_for_fixed_reads_without_a_score(self):
        for judges, modules, words in ((UNSCORED_JUDGE, {}, UNSCORED_JUDGE), (self.judge, {"numpy": None}, "numpy")):
            argv = ["--level", "10", "--judges", judges, "--text", self.text, "--prompt", self.prompt, "--reads", "2"]
            with mock.patch.dict(sys.modules, modules), \
                    mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=self._fake_rate()):
                self.calls = []
                status, out, err = self._run(["--dry-run"] + argv)
                self.assertEqual((status, self.calls), (0, []), err)
                self.assertIn("dry-run: 2 calls, 0 network calls", out)
                self.assertIn("live_judge warning: these reads can be collected but not scored: ", err)
                self.assertIn(words, err)
                status, out, err = self._run(["--live"] + argv, env={"VENICE_API_KEY": FAKE_KEY})
                self.assertEqual((status, len(json.loads(out)["ratings"])), (0, 2), err)

    def test_refused_seat_data_refuses_before_any_call(self):
        from aim.deploy import seat_data
        with mock.patch("aim.deploy.pack_select.load_seat_data",
                        side_effect=seat_data.SeatDataRefused("SEAT_DATA_INVALID")):
            self._refused_before_any_call(["--mode", "fast"], status=4, code="SEAT_DATA_INVALID")

    def test_preflight_does_not_change_the_estimate_or_the_stop(self):
        status, out, err = self._live(["--se-target", "0.70", "--score"])
        self.assertEqual(status, 0, err)
        doc = json.loads(out)
        self.assertEqual(len(doc["order"]["ratings"]), 2)
        from aim.deploy.seat_scoring import score_order_document
        self.assertEqual(doc["score"]["location"], score_order_document(doc["order"])["location"])

    def test_scorer_lost_during_the_run_stops_it_and_keeps_the_ratings(self):
        from aim.deploy import seat_data, seat_scoring
        real = seat_scoring.score_order_document
        lost = seat_scoring.refusal_document("SCORER_UNAVAILABLE")

        def gone_document(order, *, data=None):
            return lost if len(self.calls) >= 2 else real(order, data=data)

        from aim.deploy import pack_select
        real_load = pack_select.load_seat_data

        def gone_data(*a, **k):
            if len(self.calls) >= 2:
                raise seat_data.SeatDataRefused("SEAT_DATA_INVALID")
            return real_load(*a, **k)

        for target, fake, status in (("aim.deploy.seat_scoring.score_order_document", gone_document, 5),
                                     ("aim.deploy.pack_select.load_seat_data", gone_data, 4)):
            self.calls = []
            with mock.patch(target, side_effect=fake):
                got, out, err = self._live(["--mode", "full"])
            self.assertEqual(got, status, err)
            self.assertEqual(len(self.calls), 2)
            self.assertIn("stopped after 2 calls", err)
            doc = json.loads(out)
            self.assertEqual(len(doc["order"]["ratings"]), 2)
            self.assertIsNone(doc["adaptive_stop"])
            self.assertFalse(doc["score"]["scored"])

    def test_canonical_decide_is_used_for_mode(self):
        with mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=self._fake_rate(5)):
            with mock.patch("aim.deploy.sequential_test.decide_on_reads", wraps=SQ.decide_on_reads) as decide:
                status, out, err = self._run(
                    ["--live", "--level", "10", "--judges", self.judge, "--text", self.text,
                     "--prompt", self.prompt, "--mode", "fast", "--max-calls", "12"],
                    env={"VENICE_API_KEY": FAKE_KEY})
        self.assertEqual(status, 0, err)
        self.assertTrue(decide.called)
        kwargs = decide.call_args.kwargs
        self.assertIn("se_test", kwargs)
        self.assertIsNotNone(kwargs["se_test"])


class TestMcpAdaptivePassthrough(unittest.TestCase):
    def test_tools_list_documents_optional_mode_and_se_target(self):
        reply = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool = next(t for t in reply["result"]["tools"] if t["name"] == "aim_live_judge")
        props = tool["inputSchema"]["properties"]
        self.assertIn("mode", props)
        self.assertIn("se_target", props)
        self.assertEqual(props["mode"].get("enum"), ["fast", "full"])

    def test_mcp_mode_fast_stops_early_with_mocked_reads(self):
        judge = list_level_identities(10)[0]
        seen = []

        def transport(url, headers, body, timeout):
            seen.append(json.loads(body.decode("utf-8")))
            payload = {"model": seen[-1]["model"], "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}):
            reply = mcp.handle_rpc({
                "jsonrpc": "2.0", "id": 9, "method": "tools/call",
                "params": {"name": "aim_live_judge", "arguments": {
                    "text": "A short writing sample for the offline test.",
                    "level": 10,
                    "judges": [judge],
                    "mode": "fast",
                }},
            }, live_transport=transport)
        self.assertFalse(reply["result"]["isError"], reply)
        doc = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual(doc["order"]["schema"], "aim.deploy.seat_order.v1")
        self.assertEqual(doc["adaptive_stop"]["mode"], "fast")
        self.assertEqual(doc["adaptive_stop"]["calls_made"], 4)
        self.assertEqual(len(seen), 4)
        self.assertEqual(doc["adaptive_stop"]["stop_reason"], SQ.REASON_ONE_SIDED)

    def test_mcp_rejects_invalid_mode_and_se_target(self):
        judge = list_level_identities(10)[0]
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}):
            bad_mode = mcp.handle_rpc({
                "jsonrpc": "2.0", "id": 10, "method": "tools/call",
                "params": {"name": "aim_live_judge", "arguments": {
                    "text": "sample", "level": 10, "judges": [judge], "mode": "slow",
                }},
            })
            bad_se = mcp.handle_rpc({
                "jsonrpc": "2.0", "id": 11, "method": "tools/call",
                "params": {"name": "aim_live_judge", "arguments": {
                    "text": "sample", "level": 10, "judges": [judge], "se_target": 0,
                }},
            })
        self.assertTrue(bad_mode["result"]["isError"])
        self.assertTrue(bad_se["result"]["isError"])

    def test_mcp_without_mode_keeps_fixed_reads(self):
        judge = list_level_identities(10)[0]
        seen = []

        def transport(url, headers, body, timeout):
            seen.append(1)
            doc = json.loads(body.decode("utf-8"))
            payload = {"model": doc["model"], "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}):
            reply = mcp.handle_rpc({
                "jsonrpc": "2.0", "id": 12, "method": "tools/call",
                "params": {"name": "aim_live_judge", "arguments": {
                    "text": "sample", "level": 10, "judges": [judge], "reads": 1, "score": False,
                }},
            }, live_transport=transport)
        self.assertFalse(reply["result"]["isError"], reply)
        doc = json.loads(reply["result"]["content"][0]["text"])
        self.assertNotIn("adaptive_stop", doc)
        self.assertEqual(len(seen), 1)
        self.assertEqual(len(doc["order"]["ratings"]), 1)


if __name__ == "__main__":
    unittest.main()
