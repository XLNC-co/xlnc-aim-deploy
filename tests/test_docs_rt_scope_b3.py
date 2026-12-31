# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the docs on performer scope, live calls in the Harbor add-on, the layer manifest and the judges
whose pickability cutoffs have passed."""
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
PYPI = "PYPI_README.md"
MODULE = "harbor/MODULE.md"
UNCERTAINTY = "docs/REDUCING_UNCERTAINTY.md"
SCOPE = ("Designed for behavioral residuals (texts) from people, AI systems, or robots; the shipped calibration and "
         "validation evidence covers AI-generated texts only.")
HARBOR_LIVE = ("The Harbor add-on refuses live judge calls today. For live calls use the local app, the CLI or the MCP "
               "server.")
MANIFEST = ("`harbor/LAYER_MANIFEST.json` records the files as they were when the add-on was first layered. Later "
            "releases changed some of them, so it does not verify the current tree. Use the git tag instead.")
CUTOFFS = ("Three identities stopped being pickable on 2026-12-23T00:00:00Z, 2026-12-28T00:00:00Z and "
           "2026-12-29T00:00:00Z. From the last instant the picker can seat 10, 9, 8, 9 and 8 judges at L8 to L12. "
           "At L12 the seated judges changed on 2026-12-28T00:00:00Z, as the third table shows.")


def flat(name):
    return " ".join((TREE / name).read_text(encoding="utf-8").split())


class ScopeDocsTests(unittest.TestCase):
    def test_performer_scope_and_evidence_scope(self):
        text = flat(PYPI)
        self.assertEqual(text.count(SCOPE), 1)
        self.assertIn("one ruler shared by people, AIs and robots", text.split(SCOPE)[0][-400:])
        # docs/CONCEPTS.md says the same: all three kinds of performer are in scope, none but AI is demonstrated.
        self.assertIn("a person, an AI, or a robot. The instrument is designed for all three. This repository does not "
                      "claim demonstrated measurements of people or robots.", flat("docs/CONCEPTS.md"))

    def test_only_the_harbor_add_on_refuses_live_judge_calls(self):
        for name in (PYPI, MODULE):
            with self.subTest(name=name):
                self.assertEqual(flat(name).count(HARBOR_LIVE), 1)
        for old in ("AIM Deploy refuses live judge calls", "which AIM Deploy refuses today"):
            with self.subTest(old=old):
                self.assertNotIn(old, flat(PYPI))

    def test_layer_manifest_is_not_offered_as_a_check_of_the_current_tree(self):
        text = flat(MODULE)
        self.assertIn(MANIFEST, text)
        self.assertNotIn("The add-on's files are listed with their sha256", text)

    def test_passed_cutoffs_are_in_the_past_tense(self):
        text = flat(UNCERTAINTY)
        self.assertIn(CUTOFFS, text)
        self.assertNotIn("stop being pickable", text)


if __name__ == "__main__":
    unittest.main()
