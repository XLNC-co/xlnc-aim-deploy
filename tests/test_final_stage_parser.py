# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The final STAGE line takes precedence over stages quoted during reasoning."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aim.deploy.live.rating import extract_labeled_order, parse_chat_category, parse_stage_order


class TestFinalStageParser(unittest.TestCase):
    def test_final_stage_overrides_earlier_reasoning(self):
        reply = "The response goes beyond Stage 5 and coordinates several systems.\nSTAGE: 11"
        self.assertEqual(parse_stage_order(reply), 11)
        self.assertEqual(parse_chat_category(reply), 6)

    def test_last_explicit_stage_line_wins(self):
        reply = "STAGE: 5\nOn reconsideration, the response is more complex.\n**STAGE: 11**"
        self.assertEqual(parse_stage_order(reply), 11)
        self.assertEqual(parse_chat_category(reply), 6)

    def test_inline_and_legacy_formats(self):
        self.assertEqual(parse_stage_order("Considering Stage 5. My answer is STAGE: 11"), 11)
        self.assertEqual(parse_stage_order("Stage 5"), 5)
        self.assertEqual(parse_chat_category("STAGE: 5"), 0)
        self.assertEqual(extract_labeled_order("STAGE: 14"), 14)
        self.assertIsNone(parse_stage_order("STAGE: 14"))
        self.assertIsNone(parse_stage_order("I cannot rate this text."))


if __name__ == "__main__":
    unittest.main()
