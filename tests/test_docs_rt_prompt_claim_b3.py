# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline check that the pages agree on the rating prompt: the exact calibration prompt is not published."""
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"


def read(name):
    return " ".join((DOCS / name).read_text(encoding="utf-8").split())


class PromptClaimTests(unittest.TestCase):
    def test_pinned_page_says_the_exact_prompt_is_not_published(self):
        self.assertIn("It does not publish the calibration items or the exact prompt the calibration used",
                      read("CERTAINTY.md"))

    def test_mcp_page_does_not_claim_the_built_in_prompt_was_the_calibration_prompt(self):
        text = read("MCP.md")
        self.assertNotIn("calibrated with the built-in prompt", text)
        self.assertIn("The seat values assume ratings made with the built-in prompt. This repository does not publish "
                      "the exact prompt the calibration used (see [OFFLINE_USE.md](OFFLINE_USE.md)).", text)

    def test_offline_page_states_the_same_limit(self):
        self.assertIn("It does not show that the calibration run used the same prompt word for word.",
                      read("OFFLINE_USE.md"))


if __name__ == "__main__":
    unittest.main()
