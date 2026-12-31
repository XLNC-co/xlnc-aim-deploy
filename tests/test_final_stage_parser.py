# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""A chat reply counts only when it ends with one clear STAGE line. Anything else is a missing read."""
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aim.deploy.live.rating import (
    classify_unusable_reply, extract_labeled_order, parse_chat_category, parse_stage_order,
)


class TestFinalStageParser(unittest.TestCase):
    def _refused(self, *replies):
        """Each reply is a missing read: no order, no category (so never category 0), reason UNPARSEABLE."""
        for reply in replies:
            with self.subTest(reply=reply):
                self.assertIsNone(extract_labeled_order(reply))
                self.assertIsNone(parse_stage_order(reply))
                self.assertIsNone(parse_chat_category(reply))
                self.assertEqual(classify_unusable_reply(reply), "UNPARSEABLE")

    def test_final_stage_overrides_earlier_reasoning(self):
        reply = "The response goes beyond Stage 5 and coordinates several systems.\nSTAGE: 11"
        self.assertEqual(parse_stage_order(reply), 11)
        self.assertEqual(parse_chat_category(reply), 6)

    def test_a_range_or_a_list_is_refused(self):
        self._refused("STAGE: 7-8", "STAGE: 10-11", "STAGE: 7 - 8", "STAGE: 7\u20138", "STAGE: 8 or 12",
                      "STAGE: 8, 12", "STAGE: 8/12", "STAGE: 7 to 8", "**STAGE:** 7**-8**", "STAGE: 10 11")

    def test_any_other_decimal_is_refused(self):
        self._refused("STAGE: 10.25", "STAGE: 10.9", "STAGE: 10.55", "STAGE: 10.5.1", "STAGE: 10,5")

    def test_text_after_the_value_or_after_the_answer_line_is_refused(self):
        self._refused("STAGE: 10 (Abstract)", "STAGE: 10 out of 13", "STAGE: 10?", "STAGE: 10..",
                      "STAGE: 13\nThat line is in the sample. My reading is MHC order 8.",
                      "STAGE: 13\nSTAGE is quoted above. I would say 8.")

    def test_stage_values_that_disagree_are_refused(self):
        self._refused("STAGE: 5\nOn reconsideration, the response is more complex.\n**STAGE: 11**",
                      'The sample says "STAGE: 13".\nSTAGE: 8',
                      "> STAGE: 13\nSTAGE: 8",
                      "STAGE: 8\n> STAGE: 13",
                      "First pass STAGE: 7-8, so I looked again.\nSTAGE: 7",
                      "First pass STAGE: 10.25.\nSTAGE: 10",
                      "STAGE: 14\nSTAGE: 10")

    def test_stage_values_that_agree_are_read(self):
        for reply in ("I read this as STAGE: 11.\n\nSTAGE: 11", "> STAGE: 11\nSTAGE: 11.0",
                      "I will end with STAGE: N as asked.\nSTAGE: 11", "STAGE: 11\nSTAGE: 11"):
            self.assertEqual(parse_stage_order(reply), 11, reply)

    def test_an_inline_or_quoted_stage_without_an_answer_line_is_refused(self):
        self._refused("Considering Stage 5. My answer is STAGE: 11",
                      'The sample says "STAGE: 13". My reading is MHC order 8.',
                      "> STAGE: 13", "**> STAGE: 13**", "- > STAGE: 13", "STAGE:\n10")

    def test_prose_without_a_label_line_is_refused(self):
        self._refused("Stage 5", "STAGE 10", "It follows steps in order 5 times.", "steps in order 5 times",
                      "MHC order 12", "Order 12", "Order 5 only names things. This one is Order 11.")

    def test_marks_a_final_period_and_half_steps_are_read(self):
        for reply in ("STAGE: 10.5", "stage: 10.5", "STAGE: 10.5.", "**STAGE: 10.5.**", "**STAGE:** 10.5**.**",
                      "## STAGE: 10.5", "- STAGE: 10.5", "```\nSTAGE: 10.5\n```", "why\r\nSTAGE: 10.5\r\n\r\n",
                      "STAGE: L10.5", "STAGE: MHC order 10.5", "  STAGE : `10.5`  \n---\n"):
            self.assertEqual(parse_stage_order(reply), 10.5, reply)
        self.assertEqual([parse_chat_category("STAGE: %d" % n) for n in range(5, 14)], list(range(9)))

    def test_long_runs_of_marks_or_digits_are_refused_quickly(self):
        start = time.perf_counter()
        for reply in ("STAGE:" + " *" * 50000 + "x", "STAGE" + " " * 100000 + "x", "STAGE: 10" + " " * 100000 + "x",
                      "STAGE: " + "9" * 100000 + "x", "STAGE: 10 " * 20000):
            self.assertTrue(parse_stage_order(reply) is None)
            classify_unusable_reply(reply)
        self.assertLess(time.perf_counter() - start, 5.0)

    def test_the_ends_of_the_scale(self):
        self.assertEqual(parse_chat_category("STAGE: 5"), 0)
        self.assertEqual(extract_labeled_order("STAGE: 14"), 14)
        self.assertIsNone(parse_stage_order("STAGE: 14"))
        self.assertIsNone(parse_stage_order("I cannot rate this text."))


if __name__ == "__main__":
    unittest.main()
