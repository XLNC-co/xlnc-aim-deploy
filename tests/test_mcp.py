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
