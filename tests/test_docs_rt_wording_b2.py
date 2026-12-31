# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the scope sentence, the live judge destinations and the seat order skill claim in the docs."""
import re
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE / "ui"))

from aimui import keystore  # noqa: E402

SKILL = "skills/aim-deploy-score-seat-order/SKILL.md"
SCOPE = "Ships with the MHC scale ready to run out of the box; bring or commission other scales as local packs."
CATEGORIES = "AIM Deploy scores ratings given as MHC categories 0 to 8 from a calibrated judge."
NOT_CONVERTED = "A pass flag or a 0 to 1 score is not converted."
SCALE_READY = "AIM Deploy ships with the Model of Hierarchical Complexity (MHC) scale ready to run out of the box."
CLI_AND_MCP = "The command line and MCP server use Venice.ai (VENICE_API_KEY)."
LOCAL_APP = "The local app can also use other providers that it lists, or a custom HTTPS endpoint you enter."
LIVE_CALLS = ("Live judge calls are optional. They send the text being scored and the rating prompt to the provider you "
              "choose, with your own key. " + CLI_AND_MCP + " " + LOCAL_APP)
SEPARATES = "separates judge severity from where the text sits on the scale"


def prose(text):
    return " ".join(text.replace(chr(96), "").split())


def read(name):
    return (TREE / name).read_text(encoding="utf-8")


class DocsWordingTests(unittest.TestCase):
    def line_with(self, name, marker):
        found = [line for line in read(name).splitlines() if marker in line]
        self.assertEqual(len(found), 1, (name, marker))
        return prose(found[0])

    def test_opening_and_session_paragraphs_state_the_scope(self):
        for name in ("README.md", "PYPI_README.md"):
            with self.subTest(name=name):
                opening = self.line_with(name, "A raw pass rate on a scale you already measure")
                self.assertIn(SCOPE, opening)
                self.assertIn(CATEGORIES + " " + NOT_CONVERTED, opening)
                session = self.line_with(name, "If your team already measures a scale,")
                self.assertIn(SCOPE, session)
                self.assertIn("does not by itself settle whether a later score moved", session)
                self.assertIn(SCALE_READY, read(name))

    def test_concepts_page_states_the_scope(self):
        text = prose(read("docs/CONCEPTS.md"))
        self.assertIn(SCOPE, text)
        self.assertIn(CATEGORIES + " " + NOT_CONVERTED, text)

    def test_security_page_names_every_destination(self):
        text = prose(read("SECURITY.md"))
        self.assertIn(LIVE_CALLS, text)
        self.assertNotIn("send requests to Venice.ai with the user's own key", text)

    def test_readme_and_skill_match_the_security_page(self):
        for name in ("README.md", "PYPI_README.md"):
            with self.subTest(name=name):
                line = self.line_with(name, "Scoring ratings you already hold needs no key and costs $0.")
                self.assertIn(CLI_AND_MCP + " " + LOCAL_APP, line)
                self.assertNotIn("BYOK with VENICE_API_KEY.", line)
        line = self.line_with(SKILL, "compatibility:")
        self.assertIn(CLI_AND_MCP + " " + LOCAL_APP, line)
        self.assertNotIn("need the user's own Venice.ai key", line)

    def test_named_destinations_are_the_ones_the_local_app_offers(self):
        """The troubleshooting page names each provider of the app. The public pages point to the list in the app."""
        names = {"venice": "Venice.ai", "openrouter": "OpenRouter", "openai": "OpenAI", "xai": "xAI",
                 "custom": "Custom OpenAI-compatible"}
        self.assertEqual(sorted(names), sorted(keystore.PROVIDER_ORDER))
        text = prose(read("docs/TROUBLESHOOTING.md"))
        for shown in names.values():
            self.assertIn(shown, text)
        marker = "The command line and MCP server use Venice.ai"
        for name in ("README.md", "PYPI_README.md", "SECURITY.md", SKILL):
            line = self.line_with(name, marker)
            for provider in ("openrouter", "openai", "xai"):
                self.assertNotIn(names[provider], line, name)

    def test_skill_claims_only_what_the_scorer_does(self):
        text = read(SKILL)
        self.assertIn("\ndescription: Score LLM judge ratings of one text with AIM Deploy and get a location with a "
                      "standard error, using judge severities from a calibration pack.\n", text)
        self.assertIn("- An evaluation score moved and you want a score that takes each judge's calibrated severity "
                      "into account. This does not detect a new change in a judge; that needs a new calibration.",
                      prose(text))
        for old in ("to tell a changed model from a changed judge", "check whether judge severity moved"):
            self.assertNotIn(old, prose(text))

    def test_skill_and_citation_place_the_text_on_the_scale(self):
        for name in (SKILL, "CITATION.cff"):
            with self.subTest(name=name):
                text = prose(read(name))
                self.assertIn(SEPARATES, text)
                self.assertNotIn("capability of the text", text)

    def test_skill_front_matter_values_stay_plain_yaml(self):
        """An unquoted value holding a colon and a space, or a space and a hash, would break the front matter."""
        front = read(SKILL).split("---\n")[1]
        values = re.findall(r"(?m)^(?:description|compatibility): (.*)$", front)
        self.assertEqual(len(values), 2)
        for value in values:
            self.assertNotRegex(value, r": | #")


if __name__ == "__main__":
    unittest.main()
