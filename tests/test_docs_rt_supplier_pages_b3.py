# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the release notes, known problems and requirements pages and of their links."""
import re
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seat_checks  # noqa: E402
import test_docs_rt_pypi_sync_b3 as pypi_sync  # noqa: E402
from aim.deploy import seat_scoring as ss  # noqa: E402
from aim.deploy import sequential_test  # noqa: E402

NOTES = "docs/RELEASE_NOTES.md"
PROBLEMS = "docs/KNOWN_PROBLEMS.md"
REQUIREMENTS = "docs/REQUIREMENTS.md"
PAGES = (NOTES, PROBLEMS, REQUIREMENTS)
USE = "docs/INTENDED_USE.md"
NOT_CHECKED = "No independent party has checked these numbers, and there is no external validity evidence."
NO_REVIEW = "No reviews have been published yet."
ROW = re.compile(r"^\| (\d+) \| (.+) \| `([^`]+\.py)` \| `(test_\w+)` \|$", re.M)
# test files with a test that fails at this version; no requirement may rest on them
FAILING = ("tests/test_start_sh.py", "ui/tests/test_domain_dif_ui.py",
           "ui/tests/test_performer_measure_ui.py")


def read(name):
    return (TREE / name).read_text(encoding="utf-8")


def anchors(text):
    return {re.sub(r"[^a-z0-9 -]", "", title.lower()).replace(" ", "-")
            for title in re.findall(r"(?m)^#+ (.+)$", text)}


class SupplierPagesTests(unittest.TestCase):
    def assert_all(self, text, wanted):
        for want in wanted:
            with self.subTest(want=want):
                self.assertIn(want, text)

    def test_the_pages_exist_and_the_intended_use_page_links_them(self):
        text = read(USE)
        for page in PAGES:
            with self.subTest(page=page):
                self.assertTrue((TREE / page).is_file())
                self.assertIn("(%s)" % Path(page).name, text)

    def test_links_resolve(self):
        for page in PAGES + (USE,):
            for target in re.findall(r"\]\(([^)]+)\)", read(page)):
                if target.startswith("https://"):
                    continue
                with self.subTest(page=page, target=target):
                    name, _, anchor = target.partition("#")
                    path = (TREE / page).parent / name
                    self.assertTrue(path.is_file())
                    if anchor:
                        self.assertIn(anchor, anchors(path.read_text(encoding="utf-8")))

    def test_each_requirement_names_a_test_that_exists_and_no_failing_file(self):
        text = read(REQUIREMENTS)
        rows = ROW.findall(text)
        self.assertEqual([int(row[0]) for row in rows], list(range(1, len(rows) + 1)))
        self.assertGreaterEqual(len(rows), 5)
        self.assertEqual(len(rows), len(re.findall(r"(?m)^\| \d+ \|", text)))
        for number, _what, name, test in rows:
            with self.subTest(number=number):
                self.assertNotIn(name, FAILING)
                self.assertTrue((TREE / name).is_file())
                self.assertRegex(read(name), r"(?m)^    def %s\(self" % test)

    def test_the_requirements_state_the_facts_of_the_code(self):
        self.assertIn("`%s` document always has the same %d keys" % (ss.RESULT_SCHEMA, len(ss.RESULT_KEYS)),
                      read(REQUIREMENTS))

    def test_known_limits_are_stated_and_quoted(self):
        text = read(PROBLEMS)
        self.assertIn(NOT_CHECKED, read("docs/CERTAINTY.md").splitlines())
        self.assertIn(NO_REVIEW, read("docs/reviews/README.md").splitlines())
        self.assertEqual(sequential_test.STATUS, "UNCERTIFIED")
        self.assert_all(text, (
            '"' + NOT_CHECKED + '"', '"' + NO_REVIEW + '"', "The stop rule is UNCERTIFIED.",
            "The bundled packs are COMMUNITY / UNSIGNED. They are not a credential",
            "an exploratory candidate set that is awaiting approval", "covers AI-generated texts only",
            "the unidimensionality gate failed"))

    def test_open_problems_are_stated(self):
        self.assert_all(read(PROBLEMS), (
            "do not fully cover the connection phase", "Such lines are flagged, not blocked.",
            "does not yet say how to get a newer pack. Calibration age alone is not drift.",
            "How often judges do this has not been measured.",
            "is under review by XLNC and was not changed"))

    def test_the_failing_tests_are_named(self):
        text = read(PROBLEMS)
        for name in FAILING:
            with self.subTest(name=name):
                self.assertTrue((TREE / name).is_file())
                self.assertIn("`%s`" % name, text)
        for name in ("test_check_does_not_create_venv",):
            self.assertIn("`%s`" % name, text)
            self.assertTrue(any("def %s(" % name in read(file) for file in FAILING))

    def test_release_notes_have_the_current_release_entry(self):
        text = read(NOTES)
        self.assertIn("## 2.1.2\n", text)
        self.assertIn('version = "2.3.0"', read("pyproject.toml"))
        for line in text.splitlines():
            if line.startswith("- "):
                with self.subTest(line=line[:60]):
                    self.assertEqual(len(re.findall(r"[.!?](?= |$)", line)), 1)

    def test_release_notes_do_not_claim_more_than_the_code_does(self):
        notes = read(NOTES).splitlines()
        # Exit 7 is for faults and missing reads. The limit runs are in tests/test_live_judge_limits.py.
        self.assertEqual([line for line in notes if "exits 7" in line], [
            "- A live run that a fault ends early, or that leaves a planned read missing, now saves the ratings it has "
            "and exits 7."])
        self.assertIn("- A live run that ends at a call, dollar or time limit still exits 0.", notes)
        self.assertIn("`live_judge` exits 0 when a run ends at a call, dollar or time limit", read(PROBLEMS))
        # The active scoring report has no evidence list.
        self.assertNotIn("evidence", read("ui/aimui/active.py"))
        self.assertEqual([line.split(":", 1)[0] for line in notes if "lists its evidence" in line],
                         ["- Each report, except the active scoring report, lists its evidence"])

    def test_release_notes_name_the_sections_the_package_page_shares(self):
        line, = [row for row in read(NOTES).splitlines() if row.startswith("- The package page matches README.md")]
        self.assertEqual(tuple(re.findall(r'"([^"]+)"', line)), pypi_sync.SHARED)
        self.assertEqual(len(pypi_sync.SHARED), 6)
        differ, = [row for row in read(NOTES).splitlines() if row.startswith("- Other sections of the two pages")]
        for heading in re.findall(r'"([^"]+)"', differ):
            with self.subTest(heading=heading):
                self.assertNotEqual(pypi_sync.section(read("PYPI_README.md"), heading),
                                    pypi_sync.section(read("README.md"), heading))

    def test_no_pack_is_called_certified_or_validated_and_no_held_topic(self):
        for page in PAGES:
            text = read(page)
            if page == NOTES:
                # The 2.2.0 notes name the AIM certificate product; that noun is allowed here.
                text = re.sub(r"\bcertificates?\b", "record", text, flags=re.I)
            self.assertEqual(seat_checks.barred_word_hits(text), [], page)
            if page == NOTES:
                # Allow only this trademark notice; any other trademark mention on this page still fails.
                notice = "DeepEval, promptfoo and GitHub Actions are trademarks of their respective owners. XLNC is not affiliated with or endorsed by them."
                text = re.sub(r"(?m)^" + re.escape(notice) + r"$", "", text)
            for word in (r"certif\w*", r"validated", r"approved", r"patent\w*", r"licen[sc]\w*", r"trademark\w*",
                         r"pricing", r"renew\w*", r"subscri\w*", r"SLA", r"pilot", r"assessment"):
                with self.subTest(page=page, word=word):
                    self.assertIsNone(re.search(r"\b" + word + r"\b", text, re.I))
            self.assertNotIn(chr(0x2014), text)
            self.assertIsNone(re.search(r"\bRT-[A-G]-\d", text), page)


if __name__ == "__main__":
    unittest.main()
