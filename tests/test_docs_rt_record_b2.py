# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the docs for the run record, the verify command, the made-up ratings label, the distinct items
declaration, a provider outage and the lock file."""
import hashlib
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seat_checks  # noqa: E402

VERIFY = "docs/VERIFY_A_RESULT.md"
EXPORT = "docs/EXPORT_TO_SEAT_ORDER.md"
TROUBLE = "docs/TROUBLESHOOTING.md"
QUICK = "docs/QUICKSTART.md"
BANNER = "MADE-UP RATINGS. Demo only. Not a measurement."


def read(name):
    path = TREE / name
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def flat(text):
    return " ".join(text.split())


class RunRecordDocsTests(unittest.TestCase):
    def assert_all(self, text, wanted):
        for want in wanted:
            with self.subTest(want=want):
                self.assertIn(want, text)

    def test_what_the_record_holds(self):
        self.assert_all(flat(read(VERIFY)), (
            "`aim.deploy.run_record.v1`", "build id and commit", "`run_id`", "`started_utc`", "`finished_utc`",
            "`clock_source`", "Python, numpy and operating system", "`input_sha256`", "`manifest_sha256`",
            "The hashes of the two pinned engine files.", "the model name the provider returned",
            "`model name not returned`", "the settings sent", "`prompt_sha256`", "`reply_sha256`", "`ratings_source`",
            "The scoring result itself does not change"))

    def test_how_a_record_is_written(self):
        self.assert_all(flat(read(VERIFY)), (
            "score_order --order ORDER.json --record PATH", "`<OUT>.record.json`", "`--record PATH`",
            "`aim_score_order`", "`aim_live_judge`"))

    def test_raw_replies_are_opt_in(self):
        self.assert_all(flat(read(VERIFY)), (
            "stored only as its sha256", "`--save-raw-replies`", "`AIM_MCP_SAVE_RAW_REPLIES=1`",
            "a reply can quote the input text"))

    def test_input_hash_command_prints_the_documented_hash(self):
        text = read(VERIFY)
        self.assertIn("UTF-8 bytes of the text, with no normalization", flat(text))
        code = re.search(r'(?m)^python3 -c "(.+)"$', text)
        self.assertIsNotNone(code)
        sample = "One caf\u00e9.\nTwo.\n".encode("utf-8")
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "TEXT.txt").write_bytes(sample)
            out = subprocess.run([sys.executable, "-B", "-c", code.group(1)], cwd=folder, capture_output=True,
                                 text=True, check=True).stdout.strip()
        self.assertEqual(out, hashlib.sha256(sample).hexdigest())

    def test_verify_command_and_exit_codes(self):
        text = read(VERIFY)
        self.assertIn("python3 -B -m aim.deploy.tools.verify_record RECORD.json", text)
        for word, code in (("MATCH", 0), ("MISMATCH", 1), ("CANNOT CHECK", 2)):
            with self.subTest(word=word):
                self.assertRegex(text, r"(?m)^\| `%s` \| %d \| \S" % (word, code))

    def test_digest_limits(self):
        self.assert_all(flat(read(VERIFY)), (
            "The record digest shows accidental change only.", "sign the digest with its own key",
            "never an XLNC mark"))

    def test_made_up_ratings_label(self):
        for name in (VERIFY, QUICK):
            with self.subTest(name=name):
                self.assert_all(flat(read(name)), (
                    BANNER, "`ratings_source` is `mock`, `live` or `supplied`",
                    "Every mock export and every mock result view opens with"))

    def test_distinct_items_declaration(self):
        for name in (VERIFY, EXPORT):
            with self.subTest(name=name):
                self.assert_all(flat(read(name)), (
                    "sets the repeat-call correlation to 0", "lowers the reported standard error"))
        self.assert_all(flat(read(EXPORT)), (
            "The declaration is yours", "recorded in the run record", "on standard error",
            "`This order declares distinct items; the repeat-call correlation is set to 0.`",
            "[VERIFY_A_RESULT.md](VERIFY_A_RESULT.md)"))

    def test_provider_outage(self):
        items = [e for e in re.split(r"(?m)^(?=\*\*Symptom\.\*\*)", read(TROUBLE)) if "`JUDGES_UNAVAILABLE`" in e]
        self.assertEqual(len(items), 1)
        self.assert_all(flat(items[0]), (
            "`Partial result.`", "**Cause.**", "**Fix.**", "never a 0", "Trying again later can narrow the range"))

    def test_lock_file_line(self):
        self.assertIn("For a reproducible install use the hash-pinned lock: "
                      "`.venv/bin/python3 -m pip install --require-hashes -r requirements.lock`", flat(read(QUICK)))

    def test_links(self):
        for name in (QUICK, TROUBLE):
            with self.subTest(name=name):
                self.assertIn("(VERIFY_A_RESULT.md", read(name))
        targets = re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", read(VERIFY))
        self.assertTrue(targets)
        for target in targets:
            with self.subTest(target=target):
                self.assertTrue((TREE / "docs" / target).is_file())

    def test_words(self):
        text = read(VERIFY)
        self.assertTrue(text)
        self.assertEqual(seat_checks.barred_word_hits(text), [])
        self.assertIsNone(re.search("\\b(pilot|certified|validated|approv\\w*|assessment)\\b|\u2014", text, re.I))


if __name__ == "__main__":
    unittest.main()
