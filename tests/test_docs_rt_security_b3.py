# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the docs on shared computers, instruction-like text, redaction, the run journal of the local app,
multi-item orders and the pack choice."""
import re
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seat_checks  # noqa: E402

SECURITY = "SECURITY.md"
TROUBLE = "docs/TROUBLESHOOTING.md"
QUICK = "docs/QUICKSTART.md"
VERIFY = "docs/VERIFY_A_RESULT.md"


def read(name):
    return (TREE / name).read_text(encoding="utf-8")


def section(name, heading):
    """The text under one "## " heading, as one line; empty when the heading is missing."""
    parts = re.split(r"(?m)^## ", read(name))
    return next((" ".join(p.split()) for p in parts if p.startswith(heading + "\n")), "")


def entry(marker):
    """The one Troubleshooting entry whose symptom holds the marker, as one line."""
    parts = re.split(r"(?m)^(?=\*\*Symptom\.\*\*|## )", read(TROUBLE))
    found = [" ".join(p.split()) for p in parts
             if p.startswith("**Symptom.**") and marker in p.split("**Cause.**", 1)[0]]
    return found[0] if len(found) == 1 else ""


class SecurityDocsTests(unittest.TestCase):
    def assert_all(self, text, wanted):
        for want in wanted:
            with self.subTest(want=want):
                self.assertIn(want, text)

    def test_shared_computers(self):
        self.assert_all(section(SECURITY, "Shared computers"), (
            "binds to `127.0.0.1`", "checks the Host, Origin and Content-Type headers",
            "Every `/api` request also needs the session token", "in the URL fragment", "other local accounts",
            "Do not run the app with a key loaded on a shared host.",
            "The HTTP API accepts no file paths (`prompt_path` and `surfaces_path` are refused)."))

    def test_not_described_as_reachable_from_elsewhere(self):
        self.assertIsNone(re.search(r"csrf|cross-site request|\bremote", read(SECURITY), re.I))

    def test_text_that_holds_instructions(self):
        self.assert_all(section(SECURITY, "Texts that hold instructions"), (
            "lines that look like instructions to the judge", "sends the text unchanged", "records the flag",
            "The flag is a warning. It never changes the text or its location.",
            "A text with no flag can still hold instructions."))

    def test_redaction_forms(self):
        self.assert_all(section(SECURITY, "Keys in logs"), (
            "in their plain, percent-encoded, JSON-escaped and base64 forms",))

    def test_provider_destinations_stay(self):
        self.assertIn("The local app can also use other providers that it lists, or a custom HTTPS endpoint you enter.",
                      section(SECURITY, "Scope"))

    def test_partial_run_and_journal(self):
        self.assert_all(entry("`PARTIAL`"), (
            "canceled or failed", "`~/.aim-deploy/runs/`", "`AIM_RUNS_DIR`", "never holds the key",
            "holds the text only if you choose that", "a mock run writes none", "`Reconnecting`",
            "never a 0", "**Fix.**", "rm -rf ~/.aim-deploy/runs"))

    def test_pack_switch_is_blocked_during_a_run(self):
        self.assert_all(entry("`PACK_SWITCH_BLOCKED`"), ("**Cause.**", "while a run is in progress", "**Fix.**"))
        self.assert_all(section(QUICK, "Measure your own task and compare performers"), (
            "`PACK_SWITCH_BLOCKED`", "Every export says how the pack was chosen"))

    def test_multi_item_orders(self):
        for text in (section(QUICK, "Measure your own task and compare performers"),
                     section(VERIFY, "Multi-item exports")):
            self.assert_all(text, ("`aim.deploy.multi_item_order.v1`", "`verify_record`, not `score_order`"))
        self.assertIn("(VERIFY_A_RESULT.md#multi-item-exports)", read(QUICK))
        self.assert_all(section(VERIFY, "Multi-item exports"), (
            "python3 -B -m aim.deploy.tools.verify_record EXPORT.json", "`ORDER_MALFORMED`",
            "Every export says how the pack was chosen", "`PACK_SWITCH_BLOCKED`",
            "The run record of such a run holds the same order"))

    def test_the_selection_history_is_named(self):
        from aim.deploy import local_packs as LP
        text = section("docs/LOCAL_PACKS.md", "Select a scale and roll back")
        self.assert_all(text, ("`%s`" % LP.HISTORY_NAME, "the UTC time", "the old and the new pack id",
                               "stays in the local pack store"))
        self.assert_all(text, ["`%s`" % source for source in LP.SELECTION_SOURCES])

    def test_words(self):
        for name in (SECURITY, QUICK, VERIFY):
            with self.subTest(name=name):
                self.assertEqual(seat_checks.barred_word_hits(read(name)), [])
                self.assertIsNone(re.search("\\b(pilot|certified|validated)\\b|\u2014", read(name), re.I))


if __name__ == "__main__":
    unittest.main()
