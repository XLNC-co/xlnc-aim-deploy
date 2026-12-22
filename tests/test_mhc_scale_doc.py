"""Tests of docs/MHC_SCALE.md: the page exists, README.md and docs/CERTAINTY.md link to it, it covers levels L8 to L13
and rating categories 0 to 8, it leaves the cut values out, and it holds no barred word, private path or money sign.
Standard library unittest only; no network, no clock, no key."""
import hashlib
import pathlib
import re
import sys
import unittest

TREE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import seat_checks                            # noqa: E402

DOC = TREE / "docs" / "MHC_SCALE.md"
README = TREE / "README.md"
CERTAINTY = TREE / "docs" / "CERTAINTY.md"
LINK = "[docs/MHC_SCALE.md](docs/MHC_SCALE.md)"

LEVELS = (("L8", "Primary"), ("L9", "Concrete"), ("L10", "Abstract"), ("L11", "Formal"), ("L12", "Systematic"),
          ("L13", "Metasystematic"))
CATEGORIES = ("Order 5 (Nominal) or lower", "Order 6 (Sentential)", "Order 7 (Preoperational)", "Order 8 (Primary)",
              "Order 9 (Concrete)", "Order 10 (Abstract)", "Order 11 (Formal)", "Order 12 (Systematic)",
              "Order 13 (Metasystematic) or higher")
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


def _table_rows(text, header):
    lines = text.split("\n")
    start = lines.index(header)
    rows = []
    for line in lines[start + 2:]:
        if not line.startswith("|"):
            break
        rows.append([cell.strip() for cell in line.strip("|").split("|")])
    return rows


class MhcScaleDocTests(unittest.TestCase):
    def test_page_exists_and_names_the_scale_in_full_first(self):
        self.assertTrue(DOC.is_file())
        self.assertTrue(seat_checks.first_scale_mention_is_full(_doc()))

    def test_readme_links_the_page_from_the_scale_section_and_the_seat_section(self):
        readme = README.read_text(encoding="utf-8")
        scale = readme[readme.index("## The MHC scale"):readme.index("## The Oct 25 trial calibration")]
        self.assertIn(LINK, scale)
        level_lines = [line for line in readme.split("\n") if line.startswith("- The level is the level you named.")]
        self.assertEqual(len(level_lines), 1)
        self.assertIn(LINK, level_lines[0])

    def test_certainty_doc_points_to_the_page_for_the_categories(self):
        lines = [line for line in CERTAINTY.read_text(encoding="utf-8").split("\n") if "0 to 8" in line]
        self.assertTrue(any("[docs/MHC_SCALE.md](MHC_SCALE.md)" in line for line in lines))
        self.assertFalse(any("does not publish the rule" in line for line in lines))

    def test_levels_l8_to_l13_in_order_with_their_names(self):
        rows = _table_rows(_doc(), "| Level | Name | In plain words |")
        self.assertEqual([(r[0], r[1]) for r in rows], list(LEVELS))
        for row in rows:
            self.assertGreater(len(row[2]), 40, row[0])

    def test_rating_categories_0_to_8_in_order(self):
        rows = _table_rows(_doc(), "| Category | Order the judge read in the text |")
        self.assertEqual([r[0] for r in rows], [str(k) for k in range(9)])
        self.assertEqual(tuple(r[1] for r in rows), CATEGORIES)

    def test_limits_stay_in_place(self):
        text = _doc()
        for words in ("Mode 1 results stay held", "above L11", "not a level claim", "No result is scored\nat L13",
                      "no result is a credential", "No live judge calls are made"):
            self.assertIn(words, text)

    def test_cut_values_left_out(self):
        text = _doc()
        self.assertNotIn("cut band", text.lower())
        for line in text.split("\n"):
            if "doi.org" in line:
                continue
            self.assertIsNone(re.search(r"\d\.\d", line), line)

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


if __name__ == "__main__":
    unittest.main()
