# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the pack anchor, pack install and MCP limit wording in the docs, and of the README link to the
intended-use page."""
import hashlib
import re
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seat_checks  # noqa: E402

PACKS = "docs/PACKS.md"
LOCAL = "docs/LOCAL_PACKS.md"
MCP = "docs/MCP.md"
TROUBLE = "docs/TROUBLESHOOTING.md"
SKILL = "skills/aim-deploy-score-seat-order/SKILL.md"


def read(name):
    return (TREE / name).read_text(encoding="utf-8")


def section(name, title):
    parts = re.split(r"(?m)^## (.+)$", read(name))
    found = {head: " ".join(body.split()) for head, body in zip(parts[1::2], parts[2::2])}
    return found.get(title, "")


class PacksMcpDocsTests(unittest.TestCase):
    def assert_all(self, text, wanted):
        for want in wanted:
            with self.subTest(want=want):
                self.assertIn(want, text)

    def test_release_anchor(self):
        text = section(PACKS, "How the files are checked")
        self.assert_all(text, (
            "`packs/INDEX.json` -> `MANIFEST.json` -> file sha256", "`aim/deploy/pack_anchor.py`",
            "shasum -a 256 packs/INDEX.json", "`packs verify` and `doctor`", "matches the release anchor",
            "DOES NOT MATCH the release anchor",
            "The shipped packs are unsigned, so the anchor shows change, not authorship."))
        self.assertNotIn("not in application code", text)

    def test_printed_digest_is_the_digest_of_the_index(self):
        want = hashlib.sha256((TREE / "packs" / "INDEX.json").read_bytes()).hexdigest()
        found = re.findall(r"\b[0-9a-f]{64}\b", read(PACKS))
        self.assertTrue(found)
        self.assertEqual(set(found), {want})
        self.assertIn("packs/INDEX.json sha256 " + want + ": matches the release anchor", read(PACKS))

    def test_new_pack_updates_every_copy_of_the_digest(self):
        self.assert_all(section(PACKS, "The packs command"), (
            "`aim/deploy/pack_anchor.py`", "`tests/test_pack_index.py`", "`docs/PACKS.md`", "`index_sha256`"))

    def test_non_xlnc_key_label(self):
        self.assert_all(section(PACKS, "How the files are checked"), (
            "`XLNC_PACK_PUBLIC_KEY`", "`--public-key`", "`SIGNED BY A NON-XLNC KEY`", "never `SIGNED / CURRENT`",
            "Signed packs ship only as `.aimpack` files"))
        self.assertNotIn("signature fields in `MANIFEST.json`", read(PACKS))

    def test_ingest_sums_cover_the_manifest(self):
        self.assertIn("a `SHA256SUMS` that lists `MANIFEST.json` and every file the manifest names",
                      section(PACKS, "The packs command"))

    def test_rerouted_judges(self):
        self.assert_all(section(MCP, "Limits on live calls"), ("`JUDGES_REROUTED`", "`accept_rerouted_judges`"))
        self.assertIn("`--accept-rerouted-judges`", section(LOCAL, "Select a scale and roll back"))

    def test_local_install_rules(self):
        self.assertIn("Installing a pack never selects it.", section(LOCAL, "Two layers"))
        self.assert_all(section(LOCAL, "Verify and install"), (
            "`PACK_ID_IN_USE`", "`--replace`", "`UNSIGNED_REPLACES_SIGNED`", "`PACK_VALUES_INVALID`",
            "not finite or not above 0"))
        self.assertIn("`FAILED VERIFICATION`", section(LOCAL, "Select a scale and roll back"))

    def test_mcp_live_limits(self):
        self.assert_all(section(MCP, "Limits on live calls"), (
            "`AIM_MCP_LIVE=1`", "`LIVE_DISABLED`", "`AIM_MCP_MAX_CALLS`", "| 40 per tool call |", "`AIM_MCP_MAX_TOTAL_CALLS`",
            "| 200 per server process |", "`CALLS_OVER_LIMIT`", "`max_calls`", "`UNKNOWN_ARGUMENT`", "`DUPLICATE_JUDGE`",
            "`TEXT_TOO_LONG`"))

    def test_mcp_prompt_and_files(self):
        self.assert_all(section(MCP, "Prompts and local files"), (
            "inline text or a JSON object", "never opened as a file", "`prompt_file`", "`cost_table`",
            "`AIM_MCP_PROMPT_DIR`", "`PROMPT_PATH_NOT_ALLOWED`", "`custom prompt: not the calibrated prompt`"))

    def test_no_page_says_a_key_alone_turns_the_live_tool_on(self):
        text = read(MCP)
        self.assertNotIn("except when `aim_live_judge` is called with `VENICE_API_KEY` set", text)
        for name in (MCP, TROUBLE, SKILL):
            with self.subTest(name=name):
                self.assertIn("AIM_MCP_LIVE=1", read(name))

    def test_readme_links_the_intended_use_page(self):
        body = section("README.md", "Help and support")
        self.assertIn("[docs/INTENDED_USE.md](docs/INTENDED_USE.md)", body)
        self.assertTrue((TREE / "docs/INTENDED_USE.md").is_file())

    def test_readme_names_the_scale_in_full_first(self):
        self.assertTrue(seat_checks.first_scale_mention_is_full(read("README.md")))

    def test_words(self):
        new_mcp_text = section(MCP, "Limits on live calls") + section(MCP, "Prompts and local files")
        for name, text in ((PACKS, read(PACKS)), (LOCAL, read(LOCAL)), (MCP, new_mcp_text)):
            with self.subTest(name=name):
                self.assertEqual(seat_checks.barred_word_hits(text), [])
                self.assertIsNone(re.search(r"\b(pilot|certified|validated|approv\w*)\b", text, re.I))


if __name__ == "__main__":
    unittest.main()
