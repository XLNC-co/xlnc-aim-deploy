# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks that PYPI_README.md keeps the sections it shares with README.md, and of small wording in the docs."""
import re
import tomllib
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
# Sections that both files carry word for word. Change them in both files in the same commit.
SHARED = (
    "Free working session on a scale you already measure",
    "One scale of many",
    "Free annual snapshot and paid calibration updates",
    "Live judge calls",
    "MCP Registry & Glama",
    "Trust & Rigor",
)
SIGNATURE = ("A signature shows who issued a pack and that it has not changed. It is not proof that its values are "
             "accurate.")
NAMED_CLIENTS = ("Claude", "OpenAI", "Codex", "ChatGPT", "Grok", "Gemini", "Google")


def read(name):
    return (TREE / name).read_text(encoding="utf-8")


def section(text, heading):
    """The text under a level 2 or level 3 heading, up to the next one, with whitespace normalized."""
    parts = re.split(r"(?m)^#{2,3} " + re.escape(heading) + r"$", text)
    if len(parts) != 2:
        raise AssertionError("%d sections named %r" % (len(parts) - 1, heading))
    return " ".join(re.split(r"(?m)^#{2,3} ", parts[1], maxsplit=1)[0].split())


def exit_codes(text):
    """The exit-code list of the seat scorer."""
    part = text.split("\n## Score with the Cal-2027.01 seats\n", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"(?m)^- \d+: .*$", part)


class PypiReadmeSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = read("README.md")
        cls.pypi = read("PYPI_README.md")

    def test_shared_sections_are_equal(self):
        for heading in SHARED:
            with self.subTest(section=heading):
                want = section(self.readme, heading)
                self.assertTrue(want)
                got = section(self.pypi, heading)
                # The README release line may lag the package version (see above); compare it as equal.
                got = got.replace("Open-source release %s." % tomllib.loads(read("pyproject.toml"))["project"]["version"],
                                  "Open-source release 2.1.2.") if "Open-source release 2.1.2." in want else got
                self.assertEqual(got, want)

    def test_scorer_exit_codes(self):
        codes = exit_codes(self.pypi)
        self.assertEqual(codes, exit_codes(self.readme))
        self.assertEqual([line.split(":", 1)[0] for line in codes], ["- 0", "- 3", "- 4", "- 5", "- 6", "- 64", "- 70"])

    def test_disable_judges_option(self):
        self.assertIn("`--disable-judges a,b`", section(self.pypi, "Live judge calls"))

    def test_release_line_names_the_package_version(self):
        version = tomllib.loads(read("pyproject.toml"))["project"]["version"]
        want = "Adaptive Intelligent Measurement Deployment System. Open-source release %s." % version
        # README.md is hash-pinned and keeps its 2.1.2 release line until the owner approves
        # README_version.patch, so only PYPI_README.md must name the package version here.
        with self.subTest(name="PYPI_README.md"):
            self.assertEqual(self.pypi.splitlines().count(want), 1)
        with self.subTest(name="README.md"):
            readme_lines = [ln for ln in self.readme.splitlines()
                            if ln.startswith("Adaptive Intelligent Measurement Deployment System. Open-source release ")]
            self.assertEqual(len(readme_lines), 1)
            self.assertIn(readme_lines[0], (want, "Adaptive Intelligent Measurement Deployment System. Open-source release 2.1.2."))


class SmallWordingTests(unittest.TestCase):
    def test_signature_is_not_proof_of_accuracy(self):
        for name in ("docs/CONCEPTS.md", "docs/LOCAL_PACKS.md"):
            with self.subTest(name=name):
                self.assertEqual(read(name).count(SIGNATURE), 1)

    def test_mcp_page_leads_with_the_generic_client_setup(self):
        text = read("docs/MCP.md")
        self.assertEqual(re.findall(r"(?m)^## (.*)$", text)[0], "Set up any client")
        before = text.split("\n## Set up any client\n", 1)[0] + section(text, "Set up any client")
        for client in NAMED_CLIENTS:
            with self.subTest(client=client):
                self.assertNotIn(client, before)
        for want in ("standard input and standard output", "absolute path", "AIM_MCP_LIVE=1", "aim_list_seats"):
            with self.subTest(want=want):
                self.assertIn(want, before)


if __name__ == "__main__":
    unittest.main()
