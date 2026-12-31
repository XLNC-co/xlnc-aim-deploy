# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of how README.md and docs/TRUST_AND_RIGOR.md describe the two shipped item banks.

Every number is read from the shipped files in data/.
"""
import json
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
GET_STARTED = "\n## Get started\n"
PUBLIC_PROMPTS = ("The published bank prompts are public, so a model may have seen them in training. Use private hold-out "
                  "items where that matters.")


def read(name):
    return (TREE / name).read_text(encoding="utf-8")


def load(name):
    return json.loads((TREE / "data" / name).read_text(encoding="utf-8"))


def prose(text):
    return " ".join(text.replace("**", "").replace(chr(96), "").split())


def section(text, heading):
    return text.split("\n## " + heading + "\n", 1)[1].split("\n## ", 1)[0]


class BankWordingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.passive = load("mhc_passive_narrowband_v3.json")
        cls.active = load("mhc_active_hybrid_v3.json")
        cls.readme = read("README.md").split(GET_STARTED, 1)[0]
        cls.trust = read("docs/TRUST_AND_RIGOR.md")
        cls.pages = {"README.md": section(cls.readme, "Trust & Rigor"), "docs/TRUST_AND_RIGOR.md": cls.trust}

    def test_the_saving_is_not_credited_to_early_stopping(self):
        run = self.passive["cat_2stage_disjoint_summary"]
        # If a later bank does stop texts after stage 1, this fails so the wording is changed with it.
        self.assertEqual((run["cat_95_stage1_stop_rate"], run["cat_99_stage1_stop_rate"]), (0.0, 0.0))
        self.assertAlmostEqual(
            100 * (1 - run["cat_99_mean_calls"] / run["baseline_fully_crossed_calls_per_text"]),
            run["cat_99_call_reduction_pct"], delta=0.06)
        want = ("On %d texts, a two-stage design used %d calls per text against %d for the fully crossed baseline, "
                "%.1f percent fewer. No text stopped after stage 1, so the saving comes from the shorter design and not "
                "from early stopping. Against the 64-call placement from the same bank, the mean absolute difference was "
                "%.3f logits. That is agreement with the longer version of the same instrument, not accuracy against an "
                "outside standard."
                % (run["n_texts"], run["cat_99_mean_calls"], run["baseline_fully_crossed_calls_per_text"],
                   run["cat_99_call_reduction_pct"], run["cat_99_mae_vs_full_placement_logit"]))
        for name, text in self.pages.items():
            with self.subTest(name=name):
                self.assertIn(want, prose(text))
                self.assertNotIn("adaptive procedure", text)
                self.assertNotIn("mean absolute error", text)
        self.assertIn("At the 95 percent setting the mean was %.2f calls" % run["cat_95_mean_calls"], prose(self.trust))

    def test_the_audit_names_llm_raters(self):
        audit = self.passive["blind_sme_backtranslation_summary"]
        self.assertEqual(len(audit["raters"]), 3)
        records = json.dumps(load_seats())
        for rater in audit["raters"]:
            self.assertIn('"%s"' % rater, records)
        text = prose(section(self.trust, "Passive MHC v3.0 narrow-band bank"))
        self.assertIn("Three LLM raters that did not see the intended boundary audited %d of the %d items. They are also "
                      "judges in XLNC's calibrations, so this is not an independent or human expert review."
                      % (audit["n_items_audited"], len(self.passive["items"])), text)
        self.assertNotIn("blind raters", text.lower())
        self.assertIn("Agreement on the occupational code was %.4f" % audit["onet_cohen_kappa_mean"], text)
        self.assertIn("quadratic weighted kappa of %.4f" % audit["boundary_qwk_vs_intended_mean"], text)
        self.assertIn("under the key blind_sme_backtranslation_summary", text)
        self.assertIn("until the next bank version", text)

    def test_shipped_banks_are_called_published(self):
        for name, text in self.pages.items():
            with self.subTest(name=name):
                self.assertIn("two published, hash-pinned banks", text)
                self.assertIn(PUBLIC_PROMPTS, prose(text))
                self.assertIn("Both are Apache-2.0. Patent pending.", text)
        self.assertTrue(self.trust.startswith("# Trust and rigor of the published, hash-pinned v3.0 banks "))
        for name, text in (("README.md", self.readme), ("docs/TRUST_AND_RIGOR.md", self.trust),
                           ("docs/INTENDED_USE.md", read("docs/INTENDED_USE.md"))):
            with self.subTest(name=name):
                self.assertNotIn("sealed", text.lower())

    def test_figures_without_a_standard_error_are_named(self):
        replay = self.active["cat_efficiency_replay"]["Hybrid_TwoTier_Route1BARS_StrictAudited"]
        run = self.passive["cat_2stage_disjoint_summary"]
        want = ("These bank summary figures on this page are published without a standard error: %.1f percent, %.1f percent, "
                "%.3f logits, %.4f logits and the kappa of %.4f."
                % (replay["cut_accuracy_pct"], run["cat_99_call_reduction_pct"],
                   run["cat_99_mae_vs_full_placement_logit"], replay["rmse_vs_full_theta"],
                   self.passive["blind_sme_backtranslation_summary"]["boundary_qwk_vs_intended_mean"]))
        text = prose(section(self.trust, "Known weaknesses"))
        self.assertIn(want, text)
        self.assertIn("Every measured location carries its standard error and its calibration date.", text)


def load_seats():
    pack = TREE / "packs" / "cal_2027_01_b9offset_only_r5" / "PUBLISHED_SEVERITY_TABLE.json"
    return json.loads(pack.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
