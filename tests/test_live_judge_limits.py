# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of dollar and elapsed-time limits on live_judge. Fake reads only; zero network calls.

Made-up test amounts only. These figures are not Venice prices.
"""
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
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from aim.deploy.live.rating import list_level_identities, load_pack_manifest, load_routes, model_id_for
from aim.deploy.live.venice import MAX_ATTEMPTS
from aim.deploy.tools import live_judge
from aim.deploy import mcp
from aim.deploy import sequential_test as SQ

TREE = Path(__file__).resolve().parents[1]
FAKE_KEY = "".join(["cli-", "fake-", "key-", "limit"])
# Made-up fixture amounts for offline tests. Not Venice prices.
MADE_UP_USD_PER_CALL = 0.10
MADE_UP_OTHER_USD = 0.25


def _prompt_file(folder):
    path = Path(folder) / "prompt.txt"
    path.write_text("SYS\n", encoding="utf-8")
    return str(path)


def _text_file(folder):
    path = Path(folder) / "sample.txt"
    path.write_text("A short writing sample for the offline test.\n", encoding="utf-8")
    return str(path)


def _write_table(folder, prices):
    path = Path(folder) / "made_up_cost_table.json"
    path.write_text(json.dumps({
        "schema": "aim.deploy.venice_call_cost.v1",
        "note": "Made-up test fixture. Not Venice prices.",
        "usd_per_call": prices,
    }), encoding="utf-8")
    return str(path)


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


class TestLiveJudgeLimits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = self.tmp.name
        self.prompt = _prompt_file(self.folder)
        self.text = _text_file(self.folder)
        self.judge = list_level_identities(10)[0]
        _pid, manifest, _index = load_pack_manifest(None)
        self.model = model_id_for(self.judge, load_routes(manifest))
        self.calls = []
        self.table = _write_table(self.folder, {self.model: MADE_UP_USD_PER_CALL})

    def _run(self, argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or {}, clear=False):
            with redirect_stdout(out), redirect_stderr(err):
                status = live_judge.main(argv)
        return status, out.getvalue(), err.getvalue()

    def _fake_rate(self, category=5, clock=None, step=0.0):
        def rate_one(*, identity, model, text, sys_prompt, user_template, key, surfaces, transport=None,
                     deadline=None):
            self.calls.append(identity)
            if clock is not None and step:
                clock.advance(step)
            return {"identity": identity, "category": category, "order": 10.0, "surface": "chat_completions"}
        return rate_one

    def _live(self, extra, category=5, clock=None, step=0.0):
        argv = ["--live", "--level", "10", "--judges", self.judge, "--text", self.text,
                "--prompt", self.prompt] + extra
        patches = [mock.patch("aim.deploy.tools.live_judge.rate_one",
                              side_effect=self._fake_rate(category, clock=clock, step=step))]
        if clock is not None:
            patches.append(mock.patch("aim.deploy.tools.live_judge.monotonic", clock))
        with patches[0]:
            if clock is None:
                return self._run(argv, env={"VENICE_API_KEY": FAKE_KEY})
            with patches[1]:
                return self._run(argv, env={"VENICE_API_KEY": FAKE_KEY})

    def test_example_schema_holds_no_prices(self):
        path = TREE / "data" / "venice_call_cost.example.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "aim.deploy.venice_call_cost.v1")
        self.assertEqual(doc["usd_per_call"], {})
        blob = path.read_text(encoding="utf-8")
        self.assertNotIn("0.10", blob)
        self.assertNotIn(str(MADE_UP_USD_PER_CALL), blob)

    def test_omitted_limits_keep_fixed_reads(self):
        status, out, err = self._live(["--reads", "2"])
        self.assertEqual(status, 0, err)
        self.assertEqual(len(self.calls), 2)
        order = json.loads(out)
        self.assertEqual(set(order), {"schema", "level", "ratings"})
        self.assertNotIn("adaptive_stop", order)

    def test_omitted_limits_keep_adaptive_certainty(self):
        status, out, err = self._live(["--mode", "fast", "--max-calls", "12"])
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], SQ.REASON_ONE_SIDED)
        self.assertEqual(stop["calls_made"], 4)
        self.assertEqual(stop["decision_status"], SQ.ABOVE)

    def test_dollar_limit_stops_before_the_next_call_would_exceed(self):
        reserved = MADE_UP_USD_PER_CALL * MAX_ATTEMPTS
        limit = reserved * 2
        status, out, err = self._live([
            "--mode", "full", "--max-calls", "12",
            "--max-dollars", str(limit), "--cost-table", self.table,
        ])
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], live_judge.REASON_DOLLAR_LIMIT)
        self.assertEqual(stop["decision_status"], SQ.NOT_DECIDED_YET)
        self.assertEqual(stop["outcome"], SQ.NOT_DECIDED_YET)
        self.assertEqual(stop["calls_made"], 2)
        self.assertEqual(len(self.calls), 2)
        self.assertLessEqual(stop["dollars_counted"], limit)
        self.assertNotEqual(stop["decision_status"], SQ.ABOVE)

    def test_dollar_limit_reserves_worst_case_attempts(self):
        reserved = MADE_UP_USD_PER_CALL * MAX_ATTEMPTS
        limit = reserved - 0.01
        status, out, err = self._live([
            "--mode", "full", "--max-calls", "12",
            "--max-dollars", str(limit), "--cost-table", self.table,
        ])
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], live_judge.REASON_DOLLAR_LIMIT)
        self.assertEqual(stop["calls_made"], 0)
        self.assertEqual(len(self.calls), 0)
        self.assertEqual(stop["decision_status"], SQ.NOT_DECIDED_YET)

    def test_missing_model_stops_dollar_limited_run_as_unknown(self):
        empty = _write_table(self.folder, {"other-made-up-model": MADE_UP_OTHER_USD})
        status, out, err = self._live([
            "--mode", "full", "--max-calls", "12",
            "--max-dollars", "10", "--cost-table", empty,
        ])
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], live_judge.REASON_COST_UNKNOWN)
        self.assertEqual(stop["decision_status"], SQ.NOT_DECIDED_YET)
        self.assertEqual(stop["calls_made"], 0)
        self.assertEqual(len(self.calls), 0)
        self.assertIn("unknown", (stop.get("cost_note") or "").lower())

    def test_elapsed_time_limit_stops_before_the_next_call(self):
        clock = FakeClock()
        status, out, err = self._live(
            ["--mode", "full", "--max-calls", "12", "--max-seconds", "1.5"],
            clock=clock, step=1.0,
        )
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], live_judge.REASON_TIME_LIMIT)
        self.assertEqual(stop["decision_status"], SQ.NOT_DECIDED_YET)
        self.assertEqual(stop["outcome"], SQ.NOT_DECIDED_YET)
        self.assertEqual(stop["calls_made"], 2)
        self.assertEqual(len(self.calls), 2)
        self.assertGreaterEqual(stop["elapsed_seconds"], 1.5)

    def test_any_selected_rule_can_stop_the_run(self):
        reserved = MADE_UP_USD_PER_CALL * MAX_ATTEMPTS
        status, out, err = self._live([
            "--mode", "fast", "--max-calls", "12",
            "--max-dollars", str(reserved * 2), "--cost-table", self.table,
        ])
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(stop["calls_made"], 2)
        self.assertEqual(stop["stop_reason"], live_judge.REASON_DOLLAR_LIMIT)
        self.assertEqual(stop["decision_status"], SQ.NOT_DECIDED_YET)

        self.calls = []
        status, out, err = self._live(["--mode", "fast", "--max-calls", "12"])
        self.assertEqual(status, 0, err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], SQ.REASON_ONE_SIDED)
        self.assertEqual(stop["calls_made"], 4)

    def test_fixed_read_honors_dollar_limit_without_changing_omitted_behavior(self):
        reserved = MADE_UP_USD_PER_CALL * MAX_ATTEMPTS
        status, out, err = self._live([
            "--reads", "6", "--max-dollars", str(reserved * 2), "--cost-table", self.table,
        ])
        self.assertEqual(status, 0, err)
        doc = json.loads(out)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(doc["adaptive_stop"]["stop_reason"], live_judge.REASON_DOLLAR_LIMIT)
        self.assertEqual(doc["adaptive_stop"]["decision_status"], SQ.NOT_DECIDED_YET)

    def test_unscorable_judge_with_a_dollar_limit_refuses_before_any_call(self):
        self.judge = "llama-3.3-70b"
        status, out, err = self._live(["--mode", "full", "--max-dollars", "10", "--cost-table", self.table])
        self.assertEqual(status, 3, err)
        self.assertEqual(self.calls, [])
        self.assertIn("No judge was called.", err)
        self.assertEqual(json.loads(out)["refusal"]["code"], "SEAT_SE_MISSING")

    def test_help_names_dollar_and_elapsed_limits(self):
        status, out, err = self._run(["--help"])
        self.assertEqual(status, 0)
        self.assertIn("--max-dollars", out)
        self.assertIn("--max-seconds", out)
        self.assertIn("--cost-table", out)


class TestMcpLimitPassthrough(unittest.TestCase):
    def test_tools_list_documents_optional_limits(self):
        reply = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool = next(t for t in reply["result"]["tools"] if t["name"] == "aim_live_judge")
        props = tool["inputSchema"]["properties"]
        self.assertIn("max_dollars", props)
        self.assertIn("max_seconds", props)
        self.assertIn("cost_table", props)

    def test_mcp_dollar_limit_stops_with_mocked_reads(self):
        judge = list_level_identities(10)[0]
        _pid, manifest, _index = load_pack_manifest(None)
        model = model_id_for(judge, load_routes(manifest))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        table = _write_table(folder.name, {model: MADE_UP_USD_PER_CALL})
        reserved = MADE_UP_USD_PER_CALL * MAX_ATTEMPTS
        seen = []

        def transport(url, headers, body, timeout):
            seen.append(json.loads(body.decode("utf-8")))
            payload = {"model": seen[-1]["model"], "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1",
                                          "AIM_MCP_PROMPT_DIR": folder.name}):
            reply = mcp.handle_rpc({
                "jsonrpc": "2.0", "id": 9, "method": "tools/call",
                "params": {"name": "aim_live_judge", "arguments": {
                    "text": "A short writing sample for the offline test.",
                    "level": 10,
                    "judges": [judge],
                    "mode": "full",
                    "max_dollars": reserved * 2,
                    "cost_table": table,
                    "score": False,
                }},
            }, live_transport=transport)
        self.assertFalse(reply["result"]["isError"], reply)
        doc = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual(doc["adaptive_stop"]["stop_reason"], live_judge.REASON_DOLLAR_LIMIT)
        self.assertEqual(doc["adaptive_stop"]["decision_status"], SQ.NOT_DECIDED_YET)
        self.assertEqual(len(seen), 2)


if __name__ == "__main__":
    unittest.main()
