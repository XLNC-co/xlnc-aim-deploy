"""Word, sentence and form checks over the files the seat scorer adds or changes: no barred word, the MCpk sentences
beside every MCpk display, the full name of the scale at its first mention, canonical ASCII JSON and the UTC instants
of the README. Standard library unittest only; no network, no clock, no key."""
import hashlib
import json
import re
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seat_checks                            # noqa: E402
from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402

NEW_FILES = (
    "aim/deploy/seat_data.py", "aim/deploy/seat_scoring.py", "aim/deploy/tools/score_order.py",
    "data/step_values_cal_2027_01.json", "data/seat_orders/order_l8.json", "data/seat_orders/order_l9.json",
    "data/seat_orders/order_l10.json", "data/seat_orders/order_l11.json", "data/seat_orders/order_l12.json",
    "tests/seat_vectors.json", "tests/seat_replay.json", "tests/seat_checks.py", "tests/test_seat_data.py",
    "tests/test_seat_scoring.py", "tests/test_seat_refusals.py", "tests/test_seat_result_block.py",
    "tests/test_seat_cli.py", "tests/test_seat_public_words.py", "tests/test_readme_seats.py",
    "tests/test_seat_replay.py", "aim/deploy/messages.py", "tests/test_seat_messages.py",
    "tests/test_seat_dry_run.py",
)
CHANGED_FILES = ("README.md", "data/README.md", "ui/severity_table/PUBLISHED_SEVERITY_TABLE.json",
                 "ui/severity_table/TABLE_NOTE.txt")
NEW_JSON = tuple(rel for rel in NEW_FILES if rel.endswith(".json"))
MCPK_SENTENCE = "MCpk orders seatable judges within a level; it is not a pass mark and certifies nothing."
SIGN_SENTENCE = ("In the form used here one part of MCpk is never above zero, so MCpk is never above zero: the sign is "
                 "not a verdict on a judge, and MCpk does not say how good a judge is.")
MORE_SENTENCE = "This MCpk does not include a check of whether a judge's ratings measure more than one thing."
FIRST_NEW_HEADING = "## Where to start, and keys"
AFTER_NEW = "## Run the tests"
DATA_NEW_HEADING = "## Cal-2027.01 step values (`step_values_cal_2027_01.json`)"


def _read(rel):
    return (TREE / rel).read_text(encoding="utf-8")


def _readme_new_sections():
    text = _read("README.md")
    return text[text.index(FIRST_NEW_HEADING):text.index(AFTER_NEW)]


def _sentences(text):
    return [s for s in re.split(r"(?<=\.) ", text.replace("\n", " ")) if s]


def _seat_section(text):
    start = text.index("## Score with the Cal-2027.01 seats\n")
    return text[start:text.index("\n## ", start + 1)]


class SeatPublicWordTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.table = json.loads(_read(sd.TABLE_FILE))
        cls.note = cls.table["calibrations"]["mcpk_note"]
        cls.block = ss.score_order_document(_read("data/seat_orders/order_l10.json"))["block_lines"]

    def test_new_files_have_no_barred_word(self):
        self.assertEqual(len(NEW_FILES), 23)
        texts = {rel: _read(rel) for rel in NEW_FILES}
        texts["README.md (new sections)"] = _readme_new_sections()
        data_readme = _read("data/README.md")
        texts["data/README.md (new section)"] = data_readme[data_readme.index(DATA_NEW_HEADING):]
        for rel, text in texts.items():
            self.assertEqual(seat_checks.barred_word_hits(text), [], rel)
        self.assertNotEqual(seat_checks.barred_word_hits(_read("README.md")), [])

    def test_mcpk_sentence_is_beside_every_mcpk_table(self):
        self.assertIn(MCPK_SENTENCE, _read("ui/severity_table/TABLE_NOTE.txt"))
        self.assertEqual(hashlib.sha256((TREE / "ui/severity_table/TABLE_NOTE.txt").read_bytes()).hexdigest(),
                         "0fb849256b570e5fd2cda5971d358102763eef4fcb1f9c7283f9428317d43e65")
        self.assertIn(MCPK_SENTENCE, self.block[9])
        self.assertTrue(self.note.startswith(MCPK_SENTENCE))
        seat = _seat_section(_read("README.md"))
        self.assertIn("- " + MCPK_SENTENCE, seat)
        self.assertEqual(seat_checks.mcpk_sentences(self.table)[0], MCPK_SENTENCE)

    def test_more_than_one_thing_sentence_is_beside_every_mcpk_display(self):
        self.assertTrue(self.block[9].endswith(MORE_SENTENCE))
        rm_n10 = [line for line in _read("README.md").split("\n") if line.startswith("- " + MCPK_SENTENCE)]
        self.assertEqual(len(rm_n10), 1)
        self.assertTrue(rm_n10[0].endswith(MORE_SENTENCE))
        self.assertIn(MORE_SENTENCE, self.note)
        self.assertEqual(seat_checks.mcpk_sentences(self.table)[2], MORE_SENTENCE)

    def test_sign_sentence_follows_every_negative_mcpk_statement(self):
        found = 0
        for name, text in (("README.md", _read("README.md")), ("mcpk_note", self.note)):
            sentences = _sentences(text)
            for i, sentence in enumerate(sentences):
                if "MCpk" in sentence and "negative" in sentence:
                    self.assertEqual(sentences[i + 1], SIGN_SENTENCE, (name, sentence))
                    found += 1
        self.assertEqual(found, 2)
        self.assertEqual(seat_checks.mcpk_sentences(self.table)[1], SIGN_SENTENCE)

    def test_no_text_says_best_first(self):
        phrase = "best" + " " + "first"
        for rel in NEW_FILES + CHANGED_FILES:
            self.assertNotIn(phrase, _read(rel).lower(), rel)

    def test_first_mention_of_the_scale_is_the_full_name(self):
        for rel in NEW_FILES + CHANGED_FILES:
            self.assertTrue(seat_checks.first_scale_mention_is_full(_read(rel)), rel)
        self.assertFalse(seat_checks.first_scale_mention_is_full("the " + "M" + "HC scale"))

    def test_new_json_files_are_ascii_and_canonical(self):
        self.assertEqual(len(NEW_JSON), 8)
        for rel in NEW_JSON:
            raw = (TREE / rel).read_bytes()
            raw.decode("ascii")
            self.assertTrue(seat_checks.is_canonical_json(raw.decode("ascii")), rel)
        replay = json.loads(_read("tests/seat_replay.json"))

        def sorted_everywhere(value):
            if isinstance(value, dict):
                return list(value) == sorted(value) and all(sorted_everywhere(v) for v in value.values())
            if isinstance(value, list):
                return all(sorted_everywhere(v) for v in value)
            return True

        for pair in replay["pairs"]:
            self.assertTrue(sorted_everywhere(pair["result"]), pair["name"])

    def test_utc_literals_in_the_readme_equal_table_instants(self):
        readme = _read("README.md")
        instants = seat_checks.table_instants_utc(self.table)
        self.assertEqual(len(instants), 3)
        run_ends = set(re.findall(r"--run-end (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)", readme))
        literals = seat_checks.utc_literals(readme)
        for literal in literals:
            self.assertTrue(literal in instants or literal in run_ends, literal)
        self.assertEqual(seat_checks.table_instants_utc(sd.load_seat_data()), instants)


if __name__ == "__main__":
    unittest.main()
