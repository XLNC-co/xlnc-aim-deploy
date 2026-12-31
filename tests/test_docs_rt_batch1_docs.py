# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks that the help docs describe demo mode, the live judge journal, partial runs, the checks before the
first call, and the provider errors HTTP 402 and HTTP 429, with the names and strings the code uses.
"""
import re
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
DEMO_LINE = "Demo mode: nothing leaves this computer."
CREDIT_LINE = ("Your provider account is out of credit or over its spending limit. "
               "Add credit with the provider, then run again.")


def prose(text):
    return " ".join(text.replace("**", "").replace(chr(96), "").split())


def read(name):
    return (TREE / name).read_text(encoding="utf-8")


def entries(text):
    """Troubleshooting entries: each one starts at a Symptom line and ends at the next one or at a heading."""
    return [prose(part) for part in re.split(r"(?m)^(?=\*\*Symptom\.\*\*|## )", text) if part.startswith("**Symptom.**")]


class DocsBatch1Tests(unittest.TestCase):
    def entry(self, marker):
        found = [e for e in entries(read("docs/TROUBLESHOOTING.md"))
                 if marker in e.split(" Cause. ", 1)[0]]
        self.assertEqual(len(found), 1, marker)
        self.assertIn(" Cause. ", found[0])
        self.assertIn(" Fix. ", found[0])
        return found[0]

    def assert_all(self, text, wanted):
        for want in wanted:
            with self.subTest(want=want):
                self.assertIn(want, text)

    def test_demo_mode_is_described_the_same_way_everywhere(self):
        readme = next(line for line in read("README.md").splitlines() if "./start.sh --mock" in line)
        quickstart = next(line for line in read("docs/QUICKSTART.md").splitlines() if line.startswith("This path uses the main UI."))
        trouble = self.entry("Paste a Venice API key to continue")
        for name, text in (("README.md", readme), ("docs/QUICKSTART.md", quickstart), ("docs/TROUBLESHOOTING.md", trouble)):
            with self.subTest(doc=name):
                self.assert_all(prose(text), (
                    "./start.sh --mock", "demo mode for the whole session", "opens on the Simulation view", DEMO_LINE,
                    "cannot be switched to live", "Without --mock the app is in live mode",
                    "sends the text you enter to the judge provider you choose"))

    def test_partial_run_and_resume_entry(self):
        self.assert_all(self.entry("stopped early, partial ratings saved"), (
            "exits 7", "<OUT>.journal.jsonl", "as it arrives", "never the key or the text",
            "missing read", "never a 0", "Exit 2 still means the command refused and nothing was called",
            "--resume JOURNAL", "does not repeat a paid call"))

    def test_preflight_entry(self):
        self.assert_all(self.entry("No judge was called."), (
            "--mode", "--se-target", "--score", "--dry-run", "numpy", "seat", "--out",
            "exits 5", "exits 4 or 3", "exits 64"))

    def test_quoted_command_output_is_what_the_command_prints(self):
        code = read("aim/deploy/tools/live_judge.py")
        partial = self.entry("live_judge ended with partial ratings")
        self.assertIn('"live_judge ended with partial ratings (', code)
        self.assertIn("with no rating in hand, no order is written", partial)
        preflight = self.entry("a file cannot be written in the folder of --out")
        self.assertIn("Exit 64; nothing was called.", preflight)
        self.assertIn('"a file cannot be written in the folder of %s (', code)
        self.assertIn('". Exit 64; nothing was called.', code)
        self.assertIn('NO_JUDGE_CALLED = "No judge was called."', code)

    def test_provider_credit_and_rate_limit_entries(self):
        self.assert_all(self.entry("HTTP 402"), (CREDIT_LINE, "no further judge is called"))
        self.assert_all(self.entry("HTTP 429"), (
            "waits", "retries once", "only then is the judge set aside for the run", "--resume"))

    def test_mcp_failure_result(self):
        tool = prose(next(line for line in read("docs/MCP.md").splitlines() if line.startswith("- " + chr(96) + "aim_live_judge")))
        self.assert_all(tool, ("checks that the seats of the named judges can be scored", "No judge was called."))
        section = prose(read("docs/MCP.md").split("\n## When a live run stops early\n", 1)[1].split("\n## ", 1)[0])
        self.assert_all(section, (
            "error, code, partial, stop_reason, and order", "partial is true", "aim_score_order",
            "<OUT>.journal.jsonl", "--resume JOURNAL", "never a 0"))


if __name__ == "__main__":
    unittest.main()
