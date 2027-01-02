# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline check of the annotations that the MCP server reports for each tool."""
import json
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
if str(TREE) not in sys.path:
    sys.path.insert(0, str(TREE))

from aim.deploy import mcp

EXPECTED = {
    "aim_list_seats": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "aim_score_order": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
    "aim_live_judge": {
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
    },
}


class TestMcpToolAnnotations(unittest.TestCase):
    def listed_tools(self):
        reply = mcp.handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        serialized = json.loads(json.dumps(reply))
        return {tool["name"]: tool for tool in serialized["result"]["tools"]}

    def check_tool(self, name):
        tools = self.listed_tools()
        annotations = tools[name].get("annotations")
        self.assertIsInstance(annotations, dict, name)
        hints = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
        for hint in hints:
            with self.subTest(tool=name, hint=hint):
                self.assertIn(hint, annotations)
                self.assertIs(annotations[hint], EXPECTED[name][hint])
        self.assertEqual(annotations, EXPECTED[name])

    def test_aim_list_seats_annotations(self):
        self.check_tool("aim_list_seats")

    def test_aim_score_order_annotations(self):
        self.check_tool("aim_score_order")

    def test_aim_live_judge_annotations(self):
        self.check_tool("aim_live_judge")

    def test_each_listed_tool_has_expected_annotations(self):
        self.assertEqual(set(self.listed_tools()), set(EXPECTED))


if __name__ == "__main__":
    unittest.main()
