# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the intended-use page and of its link from SUPPORT.md."""
import hashlib
import re
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seat_checks  # noqa: E402

PAGE = "docs/INTENDED_USE.md"
SCOPE = ("Designed for behavioral residuals (texts) from people, AI systems, or robots; the shipped calibration and "
         "validation evidence covers AI-generated texts only.")
NOT_A_VERDICT = "A location with its standard error is a measurement. It is never a pass, a fail or a 0."
NOT_CHECKED = "No independent party has checked these numbers, and there is no external validity evidence."
# sha256 of the table lines of SUPPORT.md, each with its line end.
SUPPORT_TABLE_SHA256 = "b31995eace3549d7cb5b13a8bef5a255d8985389a0635dfa6289d7c10917083b"


def read(name):
    return (TREE / name).read_text(encoding="utf-8")


def sections(text):
    parts = re.split(r"(?m)^## (.+)$", text)
    return {title: " ".join(body.split()) for title, body in zip(parts[1::2], parts[2::2])}


class IntendedUseTests(unittest.TestCase):
    def section(self, title):
        found = sections(read(PAGE))
        self.assertIn(title, found)
        return found[title]

    def assert_all(self, text, wanted):
        for want in wanted:
            with self.subTest(want=want):
                self.assertIn(want, text)

    def test_what_is_measured(self):
        self.assert_all(self.section("What is measured"), (
            "Model of Hierarchical Complexity (MHC)", "the behavioral residual of a performer",
            "a person, an AI or a robot", SCOPE, "Items are stimuli"))

    def test_what_is_not_measured(self):
        self.assert_all(self.section("What is not measured"), (
            "correctness", "compliance", "omission", "invented content", "harm"))

    def test_how_to_read_a_result(self):
        self.assert_all(self.section("How to read a result"), (
            NOT_A_VERDICT, "A seat result makes no level claim",
            "The bundled packs are COMMUNITY / UNSIGNED and are not a credential.",
            "Calibration age alone is not drift."))

    def test_out_of_scope_uses(self):
        title = "Uses out of scope without your own separate validation"
        legal = "The MHC probe was calibrated on AI outputs, not on people, and has not been checked for scoring individual people. If you use results in decisions about a person, you are responsible for the validity evidence and legal duties of that use."
        self.assert_all(self.section(title), (
            "acceptance or release decision on the location alone", legal,
            "safety or compliance determination"))
        body = re.split(r"(?m)^## ", read(PAGE))
        raw = next(part for part in body if part.startswith(title + "\n"))
        blocks = raw.strip().split("\n\n")
        index = next(i for i, block in enumerate(blocks) if block.startswith("- "))
        bullets = blocks[index].splitlines()
        self.assertNotIn("- a decision about an individual person;", bullets)
        self.assertNotIn("a decision about an individual person", blocks[index])
        self.assertNotIn(legal, blocks[index])
        self.assertEqual(blocks[index + 1], legal)

    def test_limit_is_quoted_from_the_certainty_page(self):
        self.assertIn(NOT_CHECKED, read("docs/CERTAINTY.md").splitlines())
        self.assertIn('"' + NOT_CHECKED + '"', self.section("What has not been checked"))

    def test_no_pack_is_called_certified_or_validated_and_no_held_topic(self):
        text = read(PAGE)
        self.assertEqual(seat_checks.barred_word_hits(text), [])
        for word in (r"certif\w*", r"validated", r"approv\w*", r"patent", r"licen[sc]e\w*", r"trademark", r"pric\w+",
                     r"pilot", r"assessment"):
            with self.subTest(word=word):
                self.assertIsNone(re.search(r"\b" + word + r"\b", text, re.I))

    def test_links_resolve(self):
        start = [line for line in read("SUPPORT.md").splitlines() if line.startswith("Start with ")]
        self.assertEqual(len(start), 1)
        self.assertIn("(docs/INTENDED_USE.md)", start[0])
        for name, text in (("SUPPORT.md", start[0]), (PAGE, read(PAGE))):
            for target in re.findall(r"\]\(([^)#]+)\)", text):
                if not target.startswith("https://"):
                    with self.subTest(name=name, target=target):
                        self.assertTrue(((TREE / name).parent / target).is_file())

    def test_support_table_is_unchanged(self):
        rows = "".join(line for line in read("SUPPORT.md").splitlines(True) if line.startswith("|"))
        self.assertEqual(hashlib.sha256(rows.encode("utf-8")).hexdigest(), SUPPORT_TABLE_SHA256)

    def test_support_table_does_not_offer_commercial_support_or_an_sla(self):
        rows = [line for line in read("SUPPORT.md").splitlines() if line.startswith("|")]
        for row in rows:
            with self.subTest(row=row):
                self.assertIsNone(re.search(r"commercial support|enterprise support|\bSLA\b|service.level", row, re.I))
        self.assertIn("| Calibrated pack updates | XLNC Annual Updates: `matt@xlnc.co` |", rows)


if __name__ == "__main__":
    unittest.main()
