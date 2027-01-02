# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the stdio MCP server. Fake transports only; zero live calls."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]

from aim.deploy import mcp
from aim.deploy.live.rating import list_level_identities


FAKE_KEY = "".join(["mcp-", "fake-", "key-", "0003"])


def chat_transport(url, headers, body, timeout):
    doc = json.loads(body.decode("utf-8"))
    if url.endswith("/decisions"):
        payload = {"model": doc["model"], "answers": {"q1": {"choice": "MHC order 10"}}}
    else:
        payload = {"model": doc["model"], "choices": [{"message": {"content": "STAGE: 10"}}]}
    return 200, json.dumps(payload).encode("utf-8"), {}


class TestMcpProtocol(unittest.TestCase):
    def test_initialize(self):
        reply = mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
        })
        self.assertEqual(reply["id"], 1)
        self.assertEqual(reply["result"]["serverInfo"]["name"], "aim-deploy")
        self.assertIn("tools", reply["result"]["capabilities"])

    def test_the_protocol_version_supports_annotations_and_older_clients_keep_theirs(self):
        for asked, given in (("2024-11-05", "2024-11-05"), ("2025-03-26", "2024-11-05"), ("2025-06-18", "2025-06-18"),
                             ("2099-01-01", "2025-06-18"), (None, "2024-11-05")):
            reply = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                    "params": {} if asked is None else {"protocolVersion": asked}})
            self.assertEqual(reply["result"]["protocolVersion"], given, asked)

    def test_annotations_say_which_tool_reaches_the_network(self):
        tools = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        hints = {tool["name"]: tool.get("annotations") for tool in tools}
        for name in ("aim_list_seats", "aim_score_order"):
            self.assertEqual(hints[name], {"readOnlyHint": True, "destructiveHint": False,
                                           "idempotentHint": True, "openWorldHint": False})
        self.assertEqual(hints["aim_live_judge"],
                         {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True})

    def test_initialized_notification_has_no_reply(self):
        reply = mcp.handle_rpc({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertIsNone(reply)

    def test_tools_list_names_the_three_tools(self):
        reply = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in reply["result"]["tools"]]
        self.assertEqual(names, ["aim_list_seats", "aim_score_order", "aim_live_judge"])

    def test_tools_list_documents_descriptions_and_schema_fields(self):
        reply = mcp.handle_rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = reply["result"]["tools"]
        self.assertEqual(len(tools), 3)
        refusal = "A refusal is a valid result and is never a 0 or a pass/fail flag."
        bundled = "Bundled packs are COMMUNITY / UNSIGNED and are not a credential."
        category = (
            "Integer category assigned by that seat: a whole number from 0 to 8, "
            "the MHC order the judge read in the text."
        )
        mode = (
            "Optional adaptive stop setting: fast or full. These are the names of the two stopping settings. "
            "The stop rule is marked UNCERTIFIED, so do not read a stopped result as a verified percentage claim."
        )
        ratings_are = (
            "Optional. Use distinct_items only when the ratings are of different items. "
            "If omitted, several ratings of one text by one judge count as repeat calls of one prompt."
        )
        by_name = {tool["name"]: tool for tool in tools}
        for tool in tools:
            description = tool.get("description") or ""
            self.assertIn(refusal, description, tool["name"])
            self.assertIn(bundled, description, tool["name"])
            self.assertTrue(description.strip(), tool["name"])
            self._assert_schema_fields(tool["inputSchema"], tool["name"])
        score = by_name["aim_score_order"]["description"]
        self.assertIn("location in logits", score)
        self.assertIn("The location is a measurement, not a pass or fail.", score)
        live = by_name["aim_live_judge"]["description"]
        self.assertIn("This tool makes live calls to Venice.ai with that key, which can cost money.", live)
        self.assertIn("the stop rule is marked UNCERTIFIED", live)
        self.assertNotIn("80%", live)
        self.assertNotIn("95%", live)
        rating_category = (
            by_name["aim_score_order"]["inputSchema"]["properties"]["ratings"]["items"]["properties"]["category"]
        )
        self.assertEqual(rating_category["description"], category)
        self.assertNotIn("minimum", rating_category)
        self.assertNotIn("maximum", rating_category)
        order_category = (
            by_name["aim_score_order"]["inputSchema"]["properties"]["order"]["properties"]["ratings"]["items"]
            ["properties"]["category"]
        )
        self.assertEqual(order_category["description"], category)
        ratings_are_schema = (
            by_name["aim_score_order"]["inputSchema"]["properties"]["order"]["properties"]["ratings_are"]
        )
        self.assertEqual(ratings_are_schema["type"], "string")
        self.assertEqual(ratings_are_schema["enum"], ["repeat_calls", "distinct_items"])
        self.assertEqual(ratings_are_schema["description"], ratings_are)
        mode_schema = by_name["aim_live_judge"]["inputSchema"]["properties"]["mode"]
        self.assertEqual(mode_schema["enum"], ["fast", "full"])
        self.assertEqual(mode_schema["description"], mode)
        self.assertNotIn("80%", mode_schema["description"])
        self.assertNotIn("95%", mode_schema["description"])

    def _assert_schema_fields(self, node, path):
        self.assertIsInstance(node, dict, path)
        self.assertIn("type", node, path)
        if path.count(".") or path.endswith("[]"):
            self.assertTrue(node.get("description"), path)
        properties = node.get("properties")
        if isinstance(properties, dict):
            for name, prop in properties.items():
                child = path + "." + name
                self.assertIn("type", prop, child)
                self.assertTrue(prop.get("description"), child)
                self._assert_schema_fields(prop, child)
        items = node.get("items")
        if isinstance(items, dict):
            child = path + "[]"
            self.assertIn("type", items, child)
            self.assertTrue(items.get("description"), child)
            self._assert_schema_fields(items, child)


class TestMcpTools(unittest.TestCase):
    def test_list_seats(self):
        reply = mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "aim_list_seats", "arguments": {"level": 10}},
        })
        self.assertFalse(reply["result"]["isError"])
        doc = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual(doc["level"], 10)
        self.assertTrue(doc["seats"])
        self.assertEqual(doc["pack_status"], "COMMUNITY / UNSIGNED")

    def test_score_order(self):
        order = json.loads((TREE / "data" / "seat_orders" / "order_l10.json").read_text(encoding="utf-8"))
        reply = mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 4, "method": "tools/call",
            "params": {"name": "aim_score_order", "arguments": {"order": order}},
        })
        self.assertFalse(reply["result"]["isError"], reply)
        doc = json.loads(reply["result"]["content"][0]["text"])
        self.assertTrue(doc["scored"])
        self.assertIsInstance(doc["location"], float)
        self.assertIsInstance(doc["se"], float)
        self.assertEqual(doc["pack_status"], "COMMUNITY / UNSIGNED")
        self.assertNotIn("trial", json.dumps(doc).lower())

    def test_live_judge_mocked_http_uses_builtin_prompt(self):
        judge = list_level_identities(10)[0]
        seen = []

        def transport(url, headers, body, timeout):
            seen.append(json.loads(body.decode("utf-8")))
            return chat_transport(url, headers, body, timeout)

        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}):
            reply = mcp.handle_rpc({
                "jsonrpc": "2.0", "id": 5, "method": "tools/call",
                "params": {"name": "aim_live_judge", "arguments": {
                    "text": "A short writing sample for the offline test.",
                    "level": 10,
                    "judges": [judge],
                    "reads": 1,
                }},
            }, live_transport=transport)
        self.assertFalse(reply["result"]["isError"], reply)
        doc = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual(doc["order"]["ratings"][0]["category"], 5)
        self.assertEqual(doc["pack_status"], "COMMUNITY / UNSIGNED")
        blob = json.dumps(seen)
        self.assertTrue("STAGE: N" in blob or "MHC order 10" in blob)
        self.assertNotIn(FAKE_KEY, json.dumps(reply))
        self.assertTrue(seen)

    def test_live_judge_prompt_override(self):
        judge = list_level_identities(10)[0]
        seen = []

        def transport(url, headers, body, timeout):
            seen.append(json.loads(body.decode("utf-8")))
            return chat_transport(url, headers, body, timeout)

        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}):
            reply = mcp.handle_rpc({
                "jsonrpc": "2.0", "id": 6, "method": "tools/call",
                "params": {"name": "aim_live_judge", "arguments": {
                    "text": "sample",
                    "level": "L10",
                    "judges": [judge],
                    "prompt": {"system_prompt": "OVERRIDE-SYS", "user_template": "X {sample}"},
                    "score": False,
                }},
            }, live_transport=transport)
        self.assertFalse(reply["result"]["isError"], reply)
        blob = json.dumps(seen)
        self.assertIn("OVERRIDE-SYS", blob)
        self.assertNotIn("Model of Hierarchical Complexity (MHC) scale", blob)


class TestMcpPreflight(unittest.TestCase):
    """Nothing is sent when the scorer or the pack would refuse the ratings, and the server stays up."""

    def setUp(self):
        self.judge = list_level_identities(10)[0]
        self.sent = []

    def _transport(self, *args):
        self.sent.append(1)
        return chat_transport(*args)

    def _message(self, **arguments):
        args = {"text": "sample", "level": 10, "judges": [self.judge]}
        args.update(arguments)
        return {"jsonrpc": "2.0", "id": 21, "method": "tools/call",
                "params": {"name": "aim_live_judge", "arguments": args}}

    def _refused(self, code, **arguments):
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}):
            reply = mcp.handle_rpc(self._message(**arguments), live_transport=self._transport)
        self.assertEqual(self.sent, [], arguments)
        self.assertTrue(reply["result"]["isError"], reply)
        doc = json.loads(reply["result"]["content"][0]["text"])
        self.assertIn("No judge was called.", doc["error"])
        self.assertEqual(doc["result"]["refusal"]["code"], code)

    def test_python_without_numpy_makes_no_call(self):
        with mock.patch.dict(sys.modules, {"numpy": None}):
            self._refused("SCORER_UNAVAILABLE")
            self._refused("SCORER_UNAVAILABLE", mode="fast", score=False)
            self._refused("SCORER_UNAVAILABLE", se_target=0.6)

    def test_judge_with_no_seat_standard_error_makes_no_call(self):
        self._refused("SEAT_SE_MISSING", judges=["llama-3.3-70b"])
        self._refused("SEAT_SE_MISSING", judges=[self.judge, "llama-3.3-70b"], mode="full")

    def test_pack_the_loader_refuses_makes_no_call_and_the_server_answers_the_next_request(self):
        sys.path.insert(0, str(TREE / "tests"))
        self.addCleanup(sys.path.remove, str(TREE / "tests"))
        import hashlib
        import io
        from aim.deploy import local_packs as LP
        from pack_fixtures import build_tree
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root, store = Path(tmp.name) / "src", Path(tmp.name) / "store"
        store.mkdir()
        pack_id = "test_refused_r1"
        build_tree(root, pack_id, "recal", signed=False)
        # One seat marked REFUSED while it keeps its standard error: the canonical loader refuses that.
        pdir = root / "packs" / pack_id
        manifest = json.loads((pdir / "MANIFEST.json").read_text(encoding="utf-8"))
        table = root / manifest["files"]["table"]["path"]
        doc = json.loads(table.read_text(encoding="utf-8"))
        rows = next(r["rows"] for r in doc["calibrations"]["releases"] if r["release_no"] == manifest["release_no"])
        next(r for r in rows if r["seatable"] and r["seat_scoring"] == "SCORED")["seat_scoring"] = "REFUSED"
        table.write_text(json.dumps(doc), encoding="utf-8")
        for entry in manifest["files"].values():
            entry["sha256"] = hashlib.sha256((root / entry["path"]).read_bytes()).hexdigest()
        (pdir / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
        (pdir / "SHA256SUMS").write_bytes(LP.canonical_signed_sums(root, pack_id))
        with mock.patch.dict(os.environ, {"AIM_PACKS_DIR": str(store), "VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}):
            with self.assertRaises(LP.LocalPackError) as raised:
                LP.install_bundle(root, allow_unsigned=True, store=store)
            self.assertEqual(raised.exception.code, "PACK_VALUES_INVALID")
            # The checks at the tool are a second line: they hold even when the store lets the pack through.
            no_check = mock.patch.object(LP, "_check_values")
            no_check.start()
            self.addCleanup(no_check.stop)
            self.assertTrue(LP.install_bundle(root, allow_unsigned=True, store=store)["ok"])
            self._refused("SEAT_DATA_INVALID", pack=pack_id)
            self._refused("SEAT_DATA_INVALID", pack=pack_id, score=False, mode="fast")
            # Fixed reads without a score need no seat data, so they are collected as before.
            reply = mcp.handle_rpc(self._message(pack=pack_id, score=False), live_transport=self._transport)
            self.assertFalse(reply["result"]["isError"], reply)
            ratings = json.loads(reply["result"]["content"][0]["text"])["order"]["ratings"]
            self.assertEqual((len(ratings), len(self.sent)), (1, 1))
            self.sent.clear()
            lines = (json.dumps(self._message(pack=pack_id)) + "\n"
                     + json.dumps({"jsonrpc": "2.0", "id": 22, "method": "ping"}) + "\n").encode("utf-8")
            stdout = io.BytesIO()
            self.assertEqual(mcp.serve(io.BytesIO(lines), stdout, live_transport=self._transport), 0)
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([r["id"] for r in replies], [21, 22])
        self.assertEqual(self.sent, [])

    def test_a_number_that_is_not_json_becomes_an_error(self):
        for reply in (lambda _args: mcp._text_result({"se": float("nan")}),
                      lambda _args: mcp._age_text_result({"se": float("inf")})):
            with mock.patch.dict(mcp.HANDLERS, {"aim_list_seats": reply}):
                got = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": "aim_list_seats"}})
            self.assertEqual(got.get("error", {}).get("code"), -32603, got)

    def test_rerouted_judges_of_an_unsigned_pack_need_consent(self):
        sys.path.insert(0, str(TREE / "tests"))
        self.addCleanup(sys.path.remove, str(TREE / "tests"))
        from aim.deploy import local_packs as LP
        from pack_fixtures import build_tree, seal
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pack_id = "test_reroute_r1"
        root = build_tree(Path(tmp.name) / "src", pack_id, "recal", signed=False)
        routes = root / "packs" / pack_id / "ROUTES_HOSTED.json"
        doc = json.loads(routes.read_text(encoding="utf-8"))
        doc["routes"][self.judge]["model_id"] = "some-other-model"
        routes.write_text(json.dumps(doc), encoding="utf-8")
        seal(root, pack_id)
        with mock.patch.dict(os.environ, {"AIM_PACKS_DIR": str(Path(tmp.name) / "store"), "VENICE_API_KEY": FAKE_KEY,
                                          "AIM_MCP_LIVE": "1"}):
            LP.install_bundle(root, allow_unsigned=True)
            reply = mcp.handle_rpc(self._message(pack=pack_id), live_transport=self._transport)
            said = json.loads(reply["result"]["content"][0]["text"])
            self.assertEqual((said.get("code"), self.sent), ("JUDGES_REROUTED", []))
            self.assertEqual(said["rerouted_judges"], [
                {"identity": self.judge, "model_id": "some-other-model", "shipped_model_id": self.judge}])
            reply = mcp.handle_rpc(self._message(pack=pack_id, accept_rerouted_judges=True),
                                   live_transport=self._transport)
        self.assertFalse(reply["result"]["isError"], reply)
        self.assertEqual(self.sent, [1])

    def test_unexpected_tool_error_is_a_json_rpc_error_and_the_server_keeps_running(self):
        import io

        def boom(args):
            raise RuntimeError("bad " + FAKE_KEY)

        call = {"jsonrpc": "2.0", "id": 31, "method": "tools/call", "params": {"name": "aim_list_seats"}}
        odd = {"jsonrpc": "2.0", "id": 32, "method": "tools/call", "params": {"name": ["x"]}}
        ping = {"jsonrpc": "2.0", "id": 33, "method": "ping"}
        stdin = io.BytesIO("".join(json.dumps(m) + "\n" for m in (call, odd, ping)).encode("utf-8"))
        stdout = io.BytesIO()
        with mock.patch.dict(mcp.HANDLERS, {"aim_list_seats": boom}):
            self.assertEqual(mcp.serve(stdin, stdout), 0)
        replies = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual([r["id"] for r in replies], [31, 32, 33])
        self.assertEqual(replies[0]["error"]["code"], -32603)
        self.assertIn("RuntimeError", replies[0]["error"]["message"])
        self.assertNotIn(FAKE_KEY, stdout.getvalue().decode("utf-8"))
        self.assertEqual(replies[1]["error"]["code"], -32601)
        self.assertEqual(replies[2]["result"], {})

    def test_scorer_lost_during_an_adaptive_run_returns_the_ratings(self):
        from aim.deploy import seat_scoring
        real = seat_scoring.score_order_document
        lost = seat_scoring.refusal_document("SCORER_UNAVAILABLE")
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}), \
                mock.patch("aim.deploy.seat_scoring.score_order_document",
                           side_effect=lambda o, data=None: lost if len(self.sent) >= 2 else real(o, data=data)):
            reply = mcp.handle_rpc(self._message(mode="full"), live_transport=self._transport)
        self.assertEqual(len(self.sent), 2)
        self.assertTrue(reply["result"]["isError"])
        doc = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual(len(doc["order"]["ratings"]), 2)
        self.assertIn("Stopped after 2 calls", doc["error"])
        self.assertEqual((doc["partial"], doc["stop_reason"]), (True, "SCORER_UNAVAILABLE"))
        record = doc["run_record"]
        self.assertEqual((record["status"], record["stop_reason"], record["result"], len(record["judges"])),
                         ("INCOMPLETE", "SCORER_UNAVAILABLE", None, 2))


class TestMcpPartialRuns(unittest.TestCase):
    """A failed call returns the ratings already collected, with a stop reason."""

    def _call(self, fail_from, status, judges=1, **arguments):
        self.sent = []

        def transport(url, headers, body, timeout):
            self.sent.append(1)
            if len(self.sent) >= fail_from:
                return status, b"{}", {}
            return chat_transport(url, headers, body, timeout)

        args = {"text": "sample", "level": 10, "judges": list_level_identities(10)[:judges]}
        args.update(arguments)
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}):
            reply = mcp.handle_rpc({"jsonrpc": "2.0", "id": 41, "method": "tools/call",
                                    "params": {"name": "aim_live_judge", "arguments": args}},
                                   live_transport=transport)
        self.assertNotIn(FAKE_KEY, json.dumps(reply))
        return reply["result"]["isError"], json.loads(reply["result"]["content"][0]["text"])

    def test_a_failure_returns_the_partial_order_and_a_stop_reason(self):
        for extra in ({"reads": 10}, {"mode": "full"}, {"reads": 10, "max_seconds": 600}):
            is_error, doc = self._call(8, 500, **extra)
            self.assertTrue(is_error)
            self.assertEqual((doc["code"], doc["partial"], doc["stop_reason"]), ("HTTP_500", True, "NO_JUDGE_LEFT"))
            self.assertIn("status 500", doc["error"])
            self.assertEqual(len(doc["order"]["ratings"]), 7)
            scored = mcp.tool_score_order({"order": doc["order"]})
            self.assertFalse(scored["isError"], scored)

    def test_out_of_credit_stops_at_the_first_402(self):
        is_error, doc = self._call(3, 402, judges=3, reads=1, score=False)
        self.assertEqual((is_error, len(self.sent)), (True, 3))
        self.assertEqual((doc["code"], doc["stop_reason"]), ("HTTP_402", "PROVIDER_OUT_OF_CREDIT"))
        self.assertIn("out of credit", doc["error"])
        self.assertEqual(len(doc["order"]["ratings"]), 2)


class TestMcpRunRecord(unittest.TestCase):
    """Both scoring tools return a run record beside a result that keeps its keys."""

    SAID = "It quotes a private matter.\nSTAGE: 10"

    def _live(self, transport=None, env=(), **arguments):
        def said(url, headers, body, timeout):
            doc = {"model": json.loads(body.decode("utf-8"))["model"], "choices": [{"message": {"content": self.SAID}}]}
            return 200, json.dumps(doc).encode("utf-8"), {}

        judge = next(j for j in list_level_identities(10) if j != "clef-api")
        args = {"text": "sample", "level": 10, "judges": [judge], **arguments}
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1", **dict(env)}):
            reply = mcp.tool_live_judge(args, transport=transport or said)
        self.assertNotIn(FAKE_KEY, json.dumps(reply))
        return json.loads(reply["content"][0]["text"])

    def test_a_stub_transport_gives_a_mock_record_with_provenance(self):
        import hashlib
        from aim.deploy import run_record as RR
        from aim.deploy.seat_scoring import RESULT_KEYS
        doc = self._live(reads=2)
        record = doc["run_record"]
        self.assertEqual(list(record)[0], "banner")
        self.assertEqual((record["banner"], record["ratings_source"], record["status"], record["stop_reason"]),
                         (RR.MOCK_BANNER, "mock", "COMPLETE", "COMPLETED"))
        self.assertEqual(record["record_sha256"], RR.record_digest(record))
        self.assertEqual((record["order"], record["result"]), (doc["order"], doc["result"]))
        self.assertEqual(set(doc["result"]), set(RESULT_KEYS))
        self.assertEqual(record["inputs"], [{"text_index": 0, **RR.input_entry("sample"), "text_flags": []}])
        self.assertEqual([r["rating_index"] for r in record["judges"]], [0, 1])
        for read in record["judges"]:
            self.assertEqual((read["prompt_kind"], read["reply_sha256"]),
                             ("built-in prompt", hashlib.sha256(self.SAID.encode("utf-8")).hexdigest()))

    def test_only_the_operator_can_turn_on_raw_replies(self):
        for env in ({}, {"AIM_MCP_SAVE_RAW_REPLIES": "0"}):
            doc = self._live(env=env, save_raw_replies=True, AIM_MCP_SAVE_RAW_REPLIES="1")
            self.assertNotIn("private matter", json.dumps(doc))
        doc = self._live(env={"AIM_MCP_SAVE_RAW_REPLIES": "1"})
        self.assertEqual(doc["run_record"]["judges"][0]["reply_text"], self.SAID)

    def test_a_partial_run_has_an_incomplete_record_without_a_location(self):
        for extra in ({"reads": 3}, {"mode": "full"}):
            doc = self._live(transport=lambda *_a: (500, b"{}", {}), **extra)
            record = doc["run_record"]
            self.assertEqual((record["status"], record["stop_reason"], record["result"], record["order"]),
                             ("INCOMPLETE", doc["stop_reason"], None, None))
            self.assertEqual(record["judges"][0]["error_code"], "HTTP_500")

    def test_a_record_that_cannot_be_built_never_costs_the_ratings(self):
        with mock.patch("aim.deploy.run_record.build_record", side_effect=RuntimeError("bad " + FAKE_KEY)):
            doc = self._live()
        self.assertEqual(len(doc["order"]["ratings"]), 1)
        self.assertIsNone(doc["run_record"])
        self.assertIn("RuntimeError", doc["run_record_problem"])
        doc = self._live(text="lone \ud800 surrogate")
        self.assertEqual((len(doc["order"]["ratings"]), doc["run_record"]["status"]), (1, "COMPLETE"))

    def test_the_offline_tool_returns_a_supplied_record_that_verifies(self):
        from aim.deploy.tools import verify_record
        order = json.loads((TREE / "data" / "seat_orders" / "order_l10.json").read_text(encoding="utf-8"))
        doc = json.loads(mcp.tool_score_order({"order": order})["content"][0]["text"])
        record = doc["run_record"]
        self.assertEqual((record["ratings_source"], record["status"], record["order"], record["result"]),
                         ("supplied", "COMPLETE", order, doc["result"]))
        self.assertEqual((record["judges"], record["inputs"][0]["kind"]), ([], "seat_order"))
        with tempfile.TemporaryDirectory() as folder:
            for i, kept in enumerate((record, self._live()["run_record"])):
                path = Path(folder) / ("%d.json" % i)
                path.write_text(json.dumps(kept), encoding="utf-8")
                self.assertEqual(verify_record.verify(path)[0], verify_record.EXIT_MATCH)


class _LiveToolCase(unittest.TestCase):
    """One live tool call against a stub transport, with only the operator settings a test names."""

    def setUp(self):
        self.judges = [j for j in list_level_identities(10) if j != "clef-api"]
        self.sent = []
        total = mock.patch.object(mcp, "_calls_made", 0, create=True)
        total.start()
        self.addCleanup(total.stop)

    def _call(self, env=None, name="aim_live_judge", **arguments):
        def transport(url, headers, body, timeout):
            self.sent.append(json.loads(body.decode("utf-8")))
            return chat_transport(url, headers, body, timeout)

        if name == "aim_live_judge":
            arguments = {"text": "sample", "level": 10, "judges": self.judges[:1], "score": False, **arguments}
        base = {k: v for k, v in os.environ.items() if not k.startswith("AIM_MCP_")}
        with mock.patch.dict(os.environ, {**base, "VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1", **(env or {})},
                             clear=True):
            reply = mcp.handle_rpc({"jsonrpc": "2.0", "id": 51, "method": "tools/call",
                                    "params": {"name": name, "arguments": arguments}}, live_transport=transport)
        self.assertNotIn(FAKE_KEY, json.dumps(reply))
        return reply["result"]["isError"], json.loads(reply["result"]["content"][0]["text"])

    def _refused(self, code, env=None, **arguments):
        before = len(self.sent)
        is_error, doc = self._call(env, **arguments)
        self.assertEqual(len(self.sent), before, "a refused call reached the provider")
        self.assertEqual((is_error, doc.get("code")), (True, code), doc)
        self.assertIn("No judge was called.", doc["error"])
        return doc


class TestMcpLiveLimits(_LiveToolCase):
    """What one agent may spend: every refusal comes before the first judge call."""

    def test_the_live_tool_is_off_unless_the_operator_turns_it_on(self):
        for value in ("", "0", "true", "yes"):
            self.assertIn("AIM_MCP_LIVE=1", self._refused("LIVE_DISABLED", {"AIM_MCP_LIVE": value})["error"])
        self.assertFalse(self._call()[0])
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY}):
            os.environ.pop("AIM_MCP_LIVE", None)
            reply = mcp.tool_live_judge({"text": "sample", "level": 10, "judges": self.judges[:1]}, transport=self.fail)
        self.assertEqual(json.loads(reply["content"][0]["text"])["code"], "LIVE_DISABLED")

    def test_a_misspelled_limit_is_refused_and_named(self):
        doc = self._refused("UNKNOWN_ARGUMENT", max_dolars=0, max_calls=1, reads=30)
        self.assertIn("max_dolars", doc["error"])
        self.assertIn("max_dollars", doc["error"])
        self._refused("UNKNOWN_ARGUMENT", AIM_MCP_MAX_CALLS=1000)
        self._refused("UNKNOWN_ARGUMENT", save_raw_replies=True)

    def test_the_offline_tools_refuse_unknown_arguments_too(self):
        for name, arguments in (("aim_list_seats", {"level": 10, "packs": "x"}),
                                ("aim_score_order", {"level": 10, "ratings": [], "rating": []})):
            is_error, doc = self._call(name=name, **arguments)
            self.assertEqual((is_error, doc.get("code")), (True, "UNKNOWN_ARGUMENT"))
            self.assertNotIn("judge", doc["error"])
        self.assertFalse(self._call(name="aim_list_seats", level=10)[0])

    def test_every_schema_property_is_accepted_and_nothing_else_is(self):
        for tool in mcp.TOOLS:
            self.assertIs(tool["inputSchema"]["additionalProperties"], False)
            names = dict.fromkeys(tool["inputSchema"]["properties"])
            self.assertIsNone(mcp._unknown_argument(tool["name"], names))
            self.assertIsNotNone(mcp._unknown_argument(tool["name"], {**names, "extra": 1}))

    def test_a_judge_named_twice_is_refused(self):
        self._refused("DUPLICATE_JUDGE", judges=[self.judges[0]] * 50, reads=40)
        self._refused("DUPLICATE_JUDGE", judges=[self.judges[0], self.judges[1], self.judges[0]])

    def test_text_and_prompt_length_are_capped(self):
        longest = "a" * 20000
        self._refused("TEXT_TOO_LONG", text=longest + "a")
        self._refused("TEXT_TOO_LONG", prompt=longest + "a")
        self._refused("TEXT_TOO_LONG", prompt={"system": "a", "user": longest})
        self._refused("TEXT_TOO_LONG", text="a" * 1000, prompt={"system": "a", "user": "{text}" * 100})
        self.assertFalse(self._call(text=longest)[0])

    def test_a_plan_over_the_operator_limit_makes_no_call(self):
        doc = self._refused("CALLS_OVER_LIMIT", reads=41)
        self.assertEqual((doc["planned_calls"], doc["limit"], doc["limit_set_by"]), (41, 40, "AIM_MCP_MAX_CALLS"))
        self._refused("CALLS_OVER_LIMIT", judges=self.judges[:3], reads=14)
        self._refused("CALLS_OVER_LIMIT", {"AIM_MCP_MAX_CALLS": "3"}, judges=self.judges[:2], reads=2)
        # An agent's own max_calls never raises the limit of the operator.
        self._refused("CALLS_OVER_LIMIT", {"AIM_MCP_MAX_CALLS": "3"}, reads=4, max_calls=1000)
        self._refused("CALLS_OVER_LIMIT", {"AIM_MCP_MAX_CALLS": "3"}, mode="full", max_calls=1000)
        self._refused("CALLS_OVER_LIMIT", {"AIM_MCP_MAX_CALLS": "3"}, se_target=0.6)

    def test_max_calls_refuses_a_fixed_plan_and_caps_an_adaptive_run(self):
        doc = self._refused("CALLS_OVER_LIMIT", reads=5, max_calls=4)
        self.assertEqual((doc["planned_calls"], doc["limit"], doc["limit_set_by"]), (5, 4, "max_calls"))
        for bad in (0, -1, 2.5, "3", True):
            is_error, doc = self._call(max_calls=bad)
            self.assertEqual((is_error, self.sent), (True, []), bad)
            self.assertIn("max_calls", doc["error"])
        is_error, doc = self._call({"AIM_MCP_MAX_CALLS": "2"}, mode="full", max_calls=2)
        self.assertEqual((is_error, doc["planned_calls"], len(self.sent)), (False, 2, 2), doc)
        self.assertEqual(doc["adaptive_stop"]["max_calls"], 2)

    def test_the_planned_count_is_returned(self):
        is_error, doc = self._call(judges=self.judges[:2], reads=3)
        self.assertEqual((is_error, doc["planned_calls"], len(self.sent)), (False, 6, 6))
        is_error, doc = self._call(mode="fast")
        self.assertEqual((is_error, doc["planned_calls"]), (False, 40))

    def test_the_process_total_counts_calls_made_across_tool_calls(self):
        env = {"AIM_MCP_MAX_TOTAL_CALLS": "5"}
        self.assertFalse(self._call(env, reads=3)[0])
        doc = self._refused("CALLS_OVER_LIMIT", env, reads=3)
        self.assertEqual((doc["planned_calls"], doc["limit"], doc["calls_already_made"], doc["limit_set_by"]),
                         (3, 5, 3, "AIM_MCP_MAX_TOTAL_CALLS"))
        self.assertFalse(self._call(env, reads=2)[0])
        self._refused("CALLS_OVER_LIMIT", env)
        with mock.patch.object(mcp, "_calls_made", 199):
            self._refused("CALLS_OVER_LIMIT", reads=2)
            self.assertFalse(self._call()[0])

    def test_failed_and_broken_runs_count_toward_the_process_total(self):
        args = {"text": "sample", "level": 10, "judges": self.judges[:1], "score": False}
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, "AIM_MCP_LIVE": "1"}):
            mcp.tool_live_judge(args, transport=lambda *_a: (500, b"{}", {}))
            self.assertEqual(mcp._calls_made, 1)
            with mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=RuntimeError("x")):
                self.assertRaises(RuntimeError, mcp.tool_live_judge, args)
        self.assertEqual(mcp._calls_made, 2)

    def test_an_unreadable_operator_limit_allows_no_call(self):
        for name in ("AIM_MCP_MAX_CALLS", "AIM_MCP_MAX_TOTAL_CALLS"):
            for value in ("many", "-1", "1e9", "0"):
                self.assertEqual(self._refused("CALLS_OVER_LIMIT", {name: value})["limit"], 0)
            self.assertFalse(self._call({name: ""})[0])


class TestMcpPromptFiles(_LiveToolCase):
    """The prompt is text. A file is read only from the folder the operator named."""

    MARK = "custom prompt: not the calibrated prompt"
    SECRET = "FAKE_SECRET_MARKER_123"

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.allowed, self.outside = Path(tmp.name) / "allowed", Path(tmp.name) / "allowed-not"
        self.allowed.mkdir()
        self.outside.mkdir()
        self.private = self.outside / "notes.txt"
        self.private.write_text(self.SECRET, encoding="utf-8")
        self.env = {"AIM_MCP_PROMPT_DIR": str(self.allowed)}

    def test_a_path_like_prompt_is_text_and_no_file_is_read(self):
        for prompt in (str(self.private), "/no/such/rubric.json", "notes.txt"):
            self.sent.clear()
            is_error, doc = self._call(self.env, prompt=prompt)
            self.assertFalse(is_error, doc)
            self.assertNotIn(self.SECRET, json.dumps(self.sent))
            self.assertEqual(self.sent[0]["messages"][0]["content"], prompt)
            self.assertEqual(doc["prompt_kind"], self.MARK)

    def test_a_custom_prompt_marks_the_result_and_the_record(self):
        for arguments, kind in (({}, "built-in prompt"), ({"prompt": ""}, "built-in prompt"),
                                ({"prompt": "Rate it."}, self.MARK), ({"prompt": {"system": "S"}}, self.MARK)):
            _is_error, doc = self._call(**arguments)
            self.assertEqual((doc["prompt_kind"], doc["run_record"]["run_settings"]["prompt_kind"]), (kind, kind))

    def test_an_unusable_prompt_is_refused(self):
        for prompt in ({}, {"system_promt": "S"}, {"system": 5}, ["S"], 7):
            self._refused("PROMPT_INVALID", prompt=prompt)
        self._refused("PROMPT_INVALID", self.env, prompt="S", prompt_file="p.txt")

    def test_a_prompt_file_in_the_folder_is_used(self):
        (self.allowed / "p.json").write_text('{"system": "FILE-SYS", "user": "Rate {text}"}', encoding="utf-8")
        for value in ("p.json", str(self.allowed / "p.json")):
            self.sent.clear()
            is_error, doc = self._call(self.env, prompt_file=value)
            self.assertFalse(is_error, doc)
            self.assertEqual([m["content"] for m in self.sent[0]["messages"]], ["FILE-SYS", "Rate sample"])
            self.assertEqual(doc["prompt_kind"], self.MARK)

    def test_a_file_outside_the_folder_is_refused_for_both_file_arguments(self):
        (self.allowed / "link.txt").symlink_to(self.private)
        table = {"max_dollars": 1}
        for value in (str(self.private), "../allowed-not/notes.txt", "link.txt", "/no/such/file", "bad\0name", "", 7):
            for arguments in ({"prompt_file": value}, {"cost_table": value}, {"cost_table": value, **table}):
                doc = self._refused("PROMPT_PATH_NOT_ALLOWED", self.env, **arguments)
                self.assertNotIn(self.SECRET, json.dumps(doc))
        for env in ({}, {"AIM_MCP_PROMPT_DIR": ""}):  # no folder is named, so no file can be read
            self._refused("PROMPT_PATH_NOT_ALLOWED", env, prompt_file=str(self.private))
            self._refused("PROMPT_PATH_NOT_ALLOWED", env, cost_table="table.json", **table)

    def test_a_missing_or_unusable_file_is_refused(self):
        for arguments in ({"prompt_file": "none.txt"}, {"prompt_file": "."}, {"cost_table": "none.json"}):
            self._refused("FILE_NOT_FOUND", self.env, **arguments)
        (self.allowed / "big.txt").write_text("a" * 100001, encoding="utf-8")
        self._refused("FILE_TOO_LARGE", self.env, prompt_file="big.txt")
        self._refused("FILE_TOO_LARGE", self.env, cost_table="big.txt")
        for raw in (b"\xff\xfe\xff", b" \n"):
            (self.allowed / "bad.txt").write_bytes(raw)
            self._refused("PROMPT_INVALID", self.env, prompt_file="bad.txt")


def _stdio_env():
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for key in list(env):
        if key.endswith(("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")) or "DATABASE_URL" in key:
            env.pop(key, None)
    return env


def _run_mcp_stdio(payload: bytes) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "-m", "aim.deploy.mcp"],
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(TREE),
        env=_stdio_env(),
        timeout=15,
        check=False,
    )


_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
}
_INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}
_TOOLS_LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}


class TestMcpStdioFraming(unittest.TestCase):
    def test_newline_delimited_jsonrpc_stdio(self):
        payload = (
            json.dumps(_INIT, separators=(",", ":")) + "\n"
            + json.dumps(_INITIALIZED, separators=(",", ":")) + "\n"
            + json.dumps(_TOOLS_LIST, separators=(",", ":")) + "\n"
        ).encode("utf-8")
        proc = _run_mcp_stdio(payload)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        self.assertNotIn(b"Content-Length", proc.stdout)
        lines = proc.stdout.splitlines()
        self.assertEqual(len(lines), 2, proc.stdout)
        replies = []
        for line in lines:
            self.assertTrue(line, proc.stdout)
            self.assertNotIn(b"\n", line)
            replies.append(json.loads(line.decode("utf-8")))
        self.assertEqual(replies[0]["id"], 1)
        self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "aim-deploy")
        self.assertEqual(replies[1]["id"], 2)
        names = [t["name"] for t in replies[1]["result"]["tools"]]
        self.assertEqual(names, ["aim_list_seats", "aim_score_order", "aim_live_judge"])
        self.assertTrue(proc.stdout.endswith(b"\n"))

    def test_content_length_framed_stdio_still_works(self):
        def frame(message):
            raw = json.dumps(message, separators=(",", ":")).encode("utf-8")
            return b"Content-Length: %d\r\n\r\n" % len(raw) + raw

        payload = frame(_INIT) + frame(_INITIALIZED) + frame(_TOOLS_LIST)
        proc = _run_mcp_stdio(payload)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, b"")
        rest = proc.stdout
        replies = []
        while rest:
            self.assertTrue(rest.startswith(b"Content-Length:"), rest[:80])
            header, _, rest = rest.partition(b"\r\n\r\n")
            length = int(header.split(b":", 1)[1].strip())
            body, rest = rest[:length], rest[length:]
            replies.append(json.loads(body.decode("utf-8")))
        self.assertEqual(len(replies), 2, proc.stdout)
        self.assertEqual(replies[0]["id"], 1)
        self.assertEqual(replies[1]["id"], 2)
        names = [t["name"] for t in replies[1]["result"]["tools"]]
        self.assertEqual(names, ["aim_list_seats", "aim_score_order", "aim_live_judge"])
