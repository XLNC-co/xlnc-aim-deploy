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

        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY}):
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

        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY}):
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
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY}):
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
        # One seat marked REFUSED while it keeps its standard error: install accepts it, the canonical loader does not.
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
        with mock.patch.dict(os.environ, {"AIM_PACKS_DIR": str(store), "VENICE_API_KEY": FAKE_KEY}):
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
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY}), \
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
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY}):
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
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY, **dict(env)}):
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
        self.assertEqual(record["inputs"], [{"text_index": 0, **RR.input_entry("sample")}])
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
