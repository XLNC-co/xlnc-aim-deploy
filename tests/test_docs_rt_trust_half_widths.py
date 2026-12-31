# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks for the published half-widths and the bank weaknesses in README.md and docs/TRUST_AND_RIGOR.md.

Every number is recomputed from the shipped files in data/: a half-width is 2.5758 * sqrt(SE_reading^2 + SE_boundary^2).
"""
import json
import math
import re
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
DATA = TREE / "data"
Z99 = 2.5758
LEVELS = ("L8", "L9", "L10", "L11", "L12")
TRUST_ROW = re.compile(r"^\| (L\d+) \| (\d+) \| (\d+) \| \+/-(\d\.\d{4}) \| \+/-(\d\.\d{4}) "
                       r"\| \+/-(\d\.\d\d) \| \+/-(\d\.\d\d) \|$", re.M)
DISCLOSURE = ("These half-widths use the r5 boundary standard errors (data/mhc_boundary_se_r5_v1.json), an exploratory "
              "candidate set that is awaiting approval. With the Oct 25, 2026 cut standard errors that the Oct 25 cuts "
              "use (data/cut_se_cert_r2.json), the one-text half-widths with 4 judges and 16 item reads are ")


def load(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def prose(text):
    return " ".join(text.replace("**", "").replace(chr(96), "").split())


def section(text, heading):
    return text.split("\n## " + heading + "\n", 1)[1].split("\n## ", 1)[0]


class HalfWidthDocsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = (TREE / "README.md").read_text(encoding="utf-8")
        cls.trust = (TREE / "docs" / "TRUST_AND_RIGOR.md").read_text(encoding="utf-8")
        cls.bank = load("mhc_passive_narrowband_v3.json")
        cls.active = load("mhc_active_hybrid_v3.json")
        cls.r5 = load("mhc_boundary_se_r5_v1.json")
        cert = load("cut_se_cert_r2.json")
        cls.oct25_se = {row["boundary"]: row["cut_se"] for row in cert["ladder"].values()}
        cls.oct25_se.update({row["boundary"]: row["display_cut_se"] for row in cert["display_only"].values()})
        cls.rows = {}
        for row in cls.bank["single_output_se1_99pct_summary"]:
            for k in (12, 16):
                reading_se = row["se1_k%d" % k]
                cut = row["upper_cut"]
                cls.rows[row["stage"], row["J"], k, row["M"]] = {
                    "sealed": row["hw99_comb_k%d" % k],
                    "r5": Z99 * math.hypot(reading_se, cls.r5["boundaries"][cut]["se_cut_r5_logit"]),
                    "oct25": Z99 * math.hypot(reading_se, cls.oct25_se[cut]),
                }

    def oct25_one_text(self):
        return ["%.2f" % self.rows[level, 4, 16, 1]["oct25"] for level in LEVELS]

    def test_trust_table_shows_both_recomputed_columns(self):
        table = TRUST_ROW.findall(self.trust)
        self.assertEqual(len(table), 20)
        self.assertEqual({(s, int(j), int(k)) for s, j, k, *_ in table},
                         {(s, j, k) for s in LEVELS for j in (4, 8) for k in (12, 16)})
        for stage, judges, reads, r5_one, r5_two, oct_one, oct_two in table:
            for texts, r5_shown, oct_shown in ((1, r5_one, oct_one), (2, r5_two, oct_two)):
                with self.subTest(stage=stage, J=judges, K=reads, M=texts):
                    want = self.rows[stage, int(judges), int(reads), texts]
                    self.assertEqual(r5_shown, "%.4f" % want["sealed"])
                    # The sealed reading SE is rounded to 4 decimals, so the recomputed value can differ in the last one.
                    self.assertLess(abs(float(r5_shown) - want["r5"]), 0.0003)
                    self.assertEqual(oct_shown, "%.2f" % want["oct25"])

    def test_readme_shows_both_recomputed_sets(self):
        bullet = next(line for line in self.readme.splitlines() if line.startswith("- **Precision.**"))
        self.assertNotIn("Honest precision", self.readme)
        low = [self.rows[level, 4, 16, 1]["sealed"] for level in ("L8", "L9", "L10")]
        self.assertIn("+/-%.4f to +/-%.4f at L8 to L10, +/-%.4f at L11 and +/-%.4f at L12"
                      % (min(low), max(low), self.rows["L11", 4, 16, 1]["sealed"], self.rows["L12", 4, 16, 1]["sealed"]),
                      bullet)
        self.assertIn(DISCLOSURE + "+/-%s, %s, %s, %s and %s at L8 to L12." % tuple(self.oct25_one_text()), prose(bullet))

    def test_disclosure_matches_the_status_in_the_data(self):
        # If the r5 set is approved or withdrawn, this fails so the wording is changed with it.
        self.assertEqual(self.r5["status"], "EXPLORATORY_CANDIDATE_AWAITING_APPROVAL")
        trust = prose(section(self.trust, "Precision of the Passive MHC v3.0 bank"))
        self.assertIn(DISCLOSURE + "+/-%s, %s, %s, %s and %s at L8 to L12." % tuple(self.oct25_one_text()), trust)
        self.assertIn("as display only", trust)
        smallest = min(row["oct25"] for (_, _, _, texts), row in self.rows.items() if texts == 1)
        self.assertGreater(smallest, 1.0)
        self.assertIn("one text does not reach +/-1.00 at any level", trust)

    def test_active_bank_names_its_boundary_standard_errors(self):
        for cut, row in self.active["canonical_ruler"]["boundaries"].items():
            self.assertEqual(row["se_cut_logit"], self.r5["boundaries"][cut]["se_cut_r5_logit"])
        self.assertIn("uses the same r5 boundary standard errors",
                      prose(section(self.trust, "Precision of the Active MHC v3.0 Hybrid bank")))

    def test_known_weaknesses_match_the_data(self):
        text = prose(section(self.trust, "Known weaknesses"))
        items = self.bank["items"]
        disordered = sum(item["category_ordered"] is False for item in items)
        self.assertIn("%d of %d passive items have disordered category steps." % (disordered, len(items)), text)
        within = self.bank["q3_summary"]["v3_admitted_plus_anchors_within"]
        self.assertAlmostEqual(within["K"] / (1 + (within["K"] - 1) * within["mean_q3"]), within["k_eff"], places=2)
        self.assertIn("Within one judge, the mean residual correlation between items is %.2f and the largest is %.2f, so "
                      "%d item reads by that judge carry the information of about %.1f independent reads."
                      % (within["mean_q3"], within["max_q3"], within["K"], within["k_eff"]), text)
        largest = self.active["unidimensionality"]["q3_within_stage_max"]
        self.assertIn("largest within-stage residual correlation is %.4f" % largest, text)

    def test_replay_agreement_is_not_called_accuracy(self):
        replay = self.active["cat_efficiency_replay"]["Hybrid_TwoTier_Route1BARS_StrictAudited"]
        self.assertFalse([key for key in replay if key.startswith("n") or "accuracy_se" in key])
        for name, text in (("README.md", self.readme), ("docs/TRUST_AND_RIGOR.md", self.trust)):
            with self.subTest(doc=name):
                line = prose(next(row for row in text.splitlines() if "%.1f percent" % replay["cut_accuracy_pct"] in row))
                self.assertNotIn("percent cut accuracy", text)
                self.assertIn("agreed with the full-bank placement on the side of the cut for 87.5 percent of performers", line)
                self.assertIn("This is agreement with the same bank, not accuracy against an outside standard.", line)
                self.assertIn("The number of performers and a standard error for this figure are not published.", line)


if __name__ == "__main__":
    unittest.main()
