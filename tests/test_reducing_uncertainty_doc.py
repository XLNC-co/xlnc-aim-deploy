"""Tests of docs/REDUCING_UNCERTAINTY.md: the page exists and README.md and docs/CERTAINTY.md link to it, every number in
its two tables is recomputed with the picker and the seat scorer of this repository, it keeps one judge at L10 and L11,
it states the limits that stay in place, and it holds no barred word, private path or money sign.
Standard library unittest only (the scorer needs numpy, as for every seat test); no network, no clock, no key."""
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import unittest

TREE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import seat_checks                            # noqa: E402
from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402

DOC = TREE / "docs" / "REDUCING_UNCERTAINTY.md"
README = TREE / "README.md"
CERTAINTY = TREE / "docs" / "CERTAINTY.md"
PACK = TREE / "packs" / "cal_2027_01_l8l12" / "CAL_2027_01_L8L12.json"
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
PICKER = ("--pack", "packs/cal_2027_01_l8l12/CAL_2027_01_L8L12.json", "--routes",
          "packs/cal_2027_01_l8l12/ROUTES_HOSTED.json", "--listing", "packs/cal_2027_01_l8l12/LISTING_EXAMPLE.json")
RUN_END = "2026-12-19T00:00:00Z"
L12_CHANGE = "2026-12-28T00:00:00Z"
AFTER_L12_CHANGE = "2026-12-29T00:00:00Z"
PATTERN = (4, 5)
TWO_SEAT_LEVELS = (8, 9, 12)
ONE_SEAT_LEVELS = (10, 11)
HEADER = "| Level | 1 judge, 4 ratings (default) | 1 judge, 8 ratings | 2 judges, 4 ratings | 2 judges, 8 ratings | Use |"
# sha256 of the lower-case words this page may not hold (vendor, tool, internal and personal names, and one word the
# project does not use); stored as digests so the tree does not spell them out.
BARRED_WORD_SHA256 = frozenset((
    "07ae38b93d8054d84aac37039c71ad114a8685a3857084d568f260ce69f0737f",
    "1082bcba56fdfab8506aaecb436b01ab2acfebf7421668b84328b7e5de8985d2",
    "26a05370613ccf56c10ddc2439e319dc808aa9cd14ea8e1b64bde0fc602d3c9d",
    "3ca800b667fe40d7579f7420fa497ccd8106be4581b0c364deacb74ae053ea2c",
    "4f31fa50e5bd5ff45684e560fc24aeee527a43739ab611c49c51098a33e2b469",
    "add92b9cde2bdbf3daaf65a0db79e9b1a7fa428b71b4d6ce38c742eb6dca0c1c",
    "c70eca6b0f88f44d81a41311647e50fda1ac454ec04ffd442b0eb4743a993131",
    "c857d09db23e6822e3600bc06ad8d58f92ed62bc8efd81c753f77048662cb97d",
    "d94077a84b77f60277805960c10c76557daa016f599a6aa577739d78881cda6d",
))
# sha256 of a two-word phrase this page may not hold.
BARRED_PHRASE_SHA256 = "dc36cc12f665537143b90714ea8a71f20916c0691f1f493b53d969422f602567"
# sha256 of the lower-case words of eight spellings the page may not use, for US spelling.
NON_US_SPELLING_SHA256 = frozenset((
    "554af0672faf8426c267e1cdb5ebf60dfa8a467e73cee970a6f15a115c208970",
    "661666ed532b818806359a770a52144eb2b4ed2ea7fa880325e317c562807b09",
    "aafe609f4f899a2470d9e6b3ac553ad60b83c94697ccab288f819b44461983e1",
    "d41852293ee0e17d2362b21a90381422d765ca47e4117a2fd51d028537dd9f8b",
    "d6838c357444c5ad16992daa4e21303cb3bca71e3b17a3dbdc4c91613d2fe0c6",
    "d9019ff220a47ff8fc99a817e65ded92f7920f0a1e26acf02163d28d10b1f9f0",
    "f97c2c8733f22d35535697220356a5a546b9a2272177d67881d32e2c452f9a37",
    "fa25baee7bacec5c8ca24faa2ff579d51a0243bafd4aef18b911dbd67cbd9ad0",
))


def _doc():
    return DOC.read_text(encoding="utf-8")


def _tables(text, header):
    """Each table under header in text, as rows of cells."""
    lines = text.split("\n")
    out = []
    for start, line in enumerate(lines):
        if line != header:
            continue
        rows = []
        for row in lines[start + 2:]:
            if not row.startswith("|"):
                break
            rows.append([cell.strip() for cell in row.strip("|").split("|")])
        out.append(rows)
    return out


def _seated(level, run_end, seats):
    args = [sys.executable, "-B", "-m", "aim.deploy.tools.seat_picker", *PICKER, "--level", str(level),
            "--run-end", run_end, "--seats", str(seats)]
    out = subprocess.run(args, cwd=str(TREE), capture_output=True, env=ENV)
    assert out.returncode == 0, out.stderr.decode("utf-8")
    doc = json.loads(out.stdout.decode("utf-8"))
    assert doc["seats_seated"] == seats, doc["seats_seated"]
    return doc["order_status"][str(level)]["seated"]


def _result(level, judges, n_ratings):
    per_judge = n_ratings // len(judges)
    ratings = [(judge, PATTERN[i % len(PATTERN)], None) for judge in judges for i in range(per_judge)]
    return ss.score_order(level, ratings)


def _row(level, run_end):
    one, two = _seated(level, run_end, 1), _seated(level, run_end, 2)
    values = [_result(level, one, 4).se, _result(level, one, 8).se, _result(level, two, 4).se,
              _result(level, two, 8).se]
    use = "2 judges, 8 ratings" if level in TWO_SEAT_LEVELS else "1 judge, 8 ratings"
    return ["L%d" % level] + ["%.3f" % v for v in values] + [use], values


class ReducingUncertaintyDocTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()

    def test_page_exists_and_is_linked_from_the_picker_section_and_the_certainty_doc(self):
        self.assertTrue(DOC.is_file())
        readme = README.read_text(encoding="utf-8")
        picker = readme[readme.index("## The Cal-2027.01 judge picker"):readme.index("## The six release 1 cells")]
        self.assertIn("[docs/REDUCING_UNCERTAINTY.md](docs/REDUCING_UNCERTAINTY.md)", picker)
        self.assertIn("--seats 2", picker)
        certainty = CERTAINTY.read_text(encoding="utf-8")
        part = certainty[certainty.index("## Where the standard error comes from"):
                         certainty.index("## Simulation: the model checked against itself")]
        self.assertIn("[docs/REDUCING_UNCERTAINTY.md](REDUCING_UNCERTAINTY.md)", part)

    def test_default_stays_one_seat_per_order(self):
        pack = json.loads(PACK.read_text(encoding="utf-8"))
        found = []

        def walk(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key == "seats_per_order":
                        found.append(value)
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)
        walk(pack)
        self.assertEqual(found, [1])
        self.assertIn("is 1 in ", _doc())

    def test_main_table_equals_the_scorer(self):
        tables = _tables(_doc(), HEADER)
        self.assertEqual(len(tables), 2)
        expected = [_row(level, RUN_END)[0] for level in sd.LEVELS]
        self.assertEqual(tables[0], expected)

    def test_l12_table_after_the_cutoff_equals_the_scorer(self):
        tables = _tables(_doc(), HEADER)
        self.assertEqual(tables[1], [_row(12, AFTER_L12_CHANGE)[0]])
        self.assertNotEqual(_seated(12, RUN_END, 1), _seated(12, AFTER_L12_CHANGE, 1))
        rank_one = next(s for (i, lv), s in self.data.seats.items() if lv == 12 and s.rank_within_order == 1)
        self.assertEqual(seat_checks.table_instants_utc(
            {"calibrations": {"releases": [None, {"rows": [{"not_pickable_after": rank_one.not_pickable_after}]}]}}),
            [L12_CHANGE])
        self.assertIn("From %s the rank 1 judge at L12 is no longer pickable" % L12_CHANGE, _doc())

    def test_recommendation_is_the_smallest_standard_error_of_8_ratings(self):
        for level in sd.LEVELS:
            _cells, (one4, one8, two4, two8) = _row(level, RUN_END)
            self.assertLess(one8, one4)
            if level in TWO_SEAT_LEVELS:
                self.assertLess(two4, one4, level)
                self.assertLess(two8, one8, level)
            else:
                self.assertGreater(two4, one4, level)
                self.assertGreater(two8, one8, level)

    def test_short_version_table(self):
        rows = _tables(_doc(), "| Level | Judges to seat | Ratings per text |")
        self.assertEqual(len(rows), 1)
        for cells in rows[0]:
            level = int(cells[0][1:])
            if level in TWO_SEAT_LEVELS:
                self.assertEqual(cells[1:], ["2, from different family groups (`--seats 2`)", "8, 4 from each judge"])
            else:
                self.assertEqual(cells[1:], ["1, the default (`--seats 1` or no `--seats`)", "8 from the one judge"])
        self.assertEqual([int(c[0][1:]) for c in rows[0]], list(sd.LEVELS))

    def test_one_judge_at_l10_and_l11(self):
        text = _doc()
        self.assertIn("Do not seat two judges at L10 or L11.", text)
        for level in ONE_SEAT_LEVELS:
            first, second = _seated(level, RUN_END, 2)
            rank_one = self.data.seats[(first, level)]
            self.assertEqual(rank_one.role, "FIXED_ROW")
            self.assertIn("%.3f" % rank_one.severity_se, text)
            self.assertIn("%.3f" % self.data.seats[(second, level)].severity_se, text)
            self.assertIn("%.3f" % (rank_one.own_estimate - rank_one.severity), text)
            _cells, (one4, _one8, two4, _two8) = _row(level, RUN_END)
            self.assertIn("from %.3f to %.3f at L%d" % (one4, two4, level), text)

    def test_two_judges_are_of_different_family_groups(self):
        for level in TWO_SEAT_LEVELS:
            for run_end in (RUN_END, AFTER_L12_CHANGE):
                first, second = _seated(level, run_end, 2)
                self.assertNotEqual(self.data.seats[(first, level)].family_group,
                                    self.data.seats[(second, level)].family_group)

    def test_engine_part_ranges(self):
        text = _doc()
        four, eight = [], []
        for level in sd.LEVELS:
            judges = _seated(level, RUN_END, 1)
            four.append(_result(level, judges, 4).se_engine)
            eight.append(_result(level, judges, 8).se_engine)
        self.assertEqual(("%.2f" % min(four), "%.2f" % max(four)), ("0.38", "0.40"))
        self.assertEqual(("%.2f" % min(eight), "%.2f" % max(eight)), ("0.27", "0.28"))
        self.assertIn("about 0.38 to 0.40", text)
        self.assertIn("about 0.27 to 0.28", text)

    def test_cutoffs_and_seat_counts_match_the_certainty_doc(self):
        text = _doc()
        self.assertEqual(sorted(set(seat_checks.utc_literals(text)) - {RUN_END}),
                         seat_checks.table_instants_utc(self.data))
        sentence = "From the last instant the picker can seat 15, 5, 12, 14 and 11 judges at L8 to L12."
        self.assertIn(sentence, text)
        self.assertIn(sentence.replace("From", "from", 1), CERTAINTY.read_text(encoding="utf-8"))
        self.assertIn("L9 then has only 5 judges", text)

    def test_limits_stay_in_place(self):
        text = _doc()
        for words in ("Judge independence is not measured.", "upper bound on the gain until dependence is measured",
                      "Mode 1 results stay held", "The L11 ceiling stays: no level above L11 is claimed.",
                      "No live judge calls are made.", "A result is not a credential."):
            self.assertIn(words, text)
        self.assertIn("No dependence between judges was measured", CERTAINTY.read_text(encoding="utf-8"))

    def test_no_barred_word_private_path_or_money_sign(self):
        text = _doc()
        words = [w.lower() for w in re.findall(r"[A-Za-z]+", text)]
        self.assertEqual([w for w in words if hashlib.sha256(w.encode("ascii")).hexdigest() in BARRED_WORD_SHA256], [])
        pairs = {" ".join(words[i:i + 2]) for i in range(len(words) - 1)}
        self.assertNotIn(BARRED_PHRASE_SHA256, {hashlib.sha256(p.encode("ascii")).hexdigest() for p in pairs})
        self.assertEqual(seat_checks.barred_word_hits(text), [])
        self.assertIsNone(re.search(r"/(Users|home|workspace|tmp)/", text))
        for mark in ("$", "USD", "%"):
            self.assertNotIn(mark, text)
        self.assertEqual([w for w in words if hashlib.sha256(w.encode("ascii")).hexdigest() in NON_US_SPELLING_SHA256], [])

    def test_page_names_no_judge(self):
        text = _doc()
        for identity in self.data.table_identities:
            self.assertNotIn(identity, text)


if __name__ == "__main__":
    unittest.main()
