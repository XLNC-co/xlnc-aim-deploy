# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks for the free annual snapshot and paid calibration update policy."""
import subprocess
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import calibration_age as CA


def normalized(text):
    return " ".join(text.replace("**", "").replace(chr(96), "").split())


POLICY = (
    "Open-source AIM Deploy receives a free baseline calibration snapshot once a year.",
    "XLNC makes an out-of-cycle swap only if a provider shuts down an included judge endpoint, "
    "so the repository still runs out of the box.",
    "Annual Public LLM Judge Calibration Updates",
    "US$3,600 per organization per year",
    "signed public judge calibration packs for the MHC scale",
    "checks monthly for quiet provider drift and weekly for new models that are better, faster, or cheaper",
    "renews automatically every year until canceled",
    "renewal reminder email 30 days before renewal",
    "from day 101",
    "does not mean that another free snapshot is due",
)


class AnnualSnapshotDocsTests(unittest.TestCase):
    def assert_policy(self, text, packs_doc=False):
        text = normalized(text).replace("Model of Hierarchical Complexity (MHC)", "MHC")
        for phrase in POLICY:
            if packs_doc and phrase == "US$3,600 per organization per year":
                self.assertIn("../README.md#current-offers-and-pricing", text)
                continue
            self.assertIn(phrase, text)

    def test_documents_distinguish_free_and_paid_updates(self):
        for rel in ("README.md", "PYPI_README.md", "docs/PACKS.md", "docs/LOCAL_PACKS.md"):
            with self.subTest(file=rel):
                text = (TREE / rel).read_text(encoding="utf-8")
                heading = "Free annual snapshot and paid calibration updates" + chr(10)
                self.assertEqual(text.count(heading), 1)
                section = text.split(heading, 1)[1].split(chr(10) + "## ", 1)[0]
                self.assert_policy(section, packs_doc=(rel == "docs/PACKS.md"))

    def test_readme_pricing_and_quickstart(self):
        text = normalized((TREE / "README.md").read_text(encoding="utf-8"))
        self.assertIn("AIM Deploy Open Source US$0 (Apache-2.0). Includes a free baseline calibration snapshot once a year.", text)
        self.assertIn("A free baseline snapshot is released once a year, so this notice is expected from day 101", text)

    def test_scorer_help_explains_update_policy(self):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "aim.deploy.tools.score_order", "--help"],
            cwd=str(TREE), capture_output=True, text=True, timeout=20,
            env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_policy(result.stdout)

    def test_stale_notice_explains_annual_schedule(self):
        self.assertEqual(CA.THRESHOLD_DAYS, 100)
        self.assertIsNone(CA.notice_for("sample", "2026-12-22", 100, False))
        notice = CA.notice_for("sample", "2026-12-22", 101, True)
        self.assertIn("(older than 100 days)", notice)
        self.assertIn("Scores still use this pack", notice)
        self.assertIn("free baseline calibration snapshot once a year", notice)
        self.assertIn("only if a provider shuts down an included judge endpoint", notice)
        self.assertIn("until you switch to the next annual free snapshot or a newer signed paid update", notice)
        self.assertNotIn("weekly", notice)
        self.assertNotIn("monthly", notice)
        unknown = CA.notice_for("sample", None, None, False)
        self.assertIn("age unknown", unknown)
        self.assertNotIn("older than 100 days", unknown)


if __name__ == "__main__":
    unittest.main()
