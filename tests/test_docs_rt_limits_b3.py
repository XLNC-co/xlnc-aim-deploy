# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of three limits stated in the documentation: the measured rho_e beside the fixed setting of the stop
rule, how to read the variance share of docs/CERTAINTY.md, and the failed unidimensionality gate.

Every number is read from the shipped files.
"""
import json
import re
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
PACK = TREE / "packs" / "cal_2027_01_b9offset_only_r5"
GET_STARTED = "\n## Get started\n"
VARIANCE_NOTE = "Reading the variance share in docs/CERTAINTY.md"


def read(name):
    return (TREE / name).read_text(encoding="utf-8")


def prose(text):
    return " ".join(text.replace("**", "").replace(chr(96), "").split())


def section(text, heading):
    return text.split("\n## " + heading + "\n", 1)[1].split("\n## ", 1)[0]


class StopRuleSettingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pooled = re.findall(r"pooled rho_e = (\d\.\d+)", (PACK / "MANIFEST.json").read_text(encoding="utf-8"))
        cls.record = re.findall(r"rho_e = (\d\.\d+) \(95% CI \[(\d\.\d+), (\d\.\d+)\]\)",
                                prose((PACK / "PROVENANCE.md").read_text(encoding="utf-8")))
        setting = json.loads(read("data/stop_config/rho_e_placeholder_0.5.json"))["rho_e"]
        cls.want = ("The stop rule uses rho_e %s, a fixed setting. The default pack reports a measured pooled rho_e of %s "
                    "(95%% CI %s to %s, Dec 22, 2026), which is higher. The stop rule stays UNCERTIFIED."
                    % ((setting,) + cls.record[0]))

    def test_the_pack_files_agree_on_the_measured_value(self):
        self.assertEqual(self.record, [("0.643", "0.502", "0.752")])
        self.assertEqual(self.pooled, ["0.643"])

    def test_the_unpinned_pages_state_the_measured_value(self):
        pages = {
            "README.md": section(read("README.md").split(GET_STARTED, 1)[0], "Trust & Rigor"),
            "PYPI_README.md": section(read("PYPI_README.md"), "Mode 1 and the ladder"),
            "docs/TROUBLESHOOTING.md": section(read("docs/TROUBLESHOOTING.md"), "SE and certainty stop behavior"),
        }
        for name, text in pages.items():
            with self.subTest(name=name):
                self.assertIn(self.want, prose(text))

    def test_the_package_page_does_not_call_the_term_a_placeholder(self):
        text = prose(read("PYPI_README.md"))
        self.assertNotIn("rho_e 0.5 (a placeholder, not measured)", text)
        self.assertNotIn("(rho_e 0.5) is a placeholder", text)


class VarianceShareTests(unittest.TestCase):
    def test_the_note_and_its_example(self):
        text = prose(section(read("docs/TRUST_AND_RIGOR.md"), VARIANCE_NOTE))
        self.assertIn("Variance share is 1 - (engine SE / reported SE)^2, the part of the reported variance added by the "
                      "seat standard error and the local-dependence correction together. For judges with a small seat "
                      "standard error, nearly all of it is the local-dependence correction.", text)
        # The values tools/certainty/se_share.py computes and checks against this file.
        n = json.loads(read("tools/certainty/expected_numbers.json"))["scripts"]["se_share"]
        engine, seat, reported = (n["order_l10_" + k] for k in ("se_engine", "seat_se", "se_reported"))
        self.assertAlmostEqual(n["order_l10_variance_share"], 1 - (engine / reported) ** 2, places=9)
        self.assertIn("For the example order data/seat_orders/order_l10.json, the engine SE is %.3f, the seat SE is %.3f "
                      "and the reported SE is %.3f. The variance share is %.3f, and the seat SE alone is %.3f of the "
                      "reported variance."
                      % (engine, seat, reported, n["order_l10_variance_share"], (seat / reported) ** 2), text)


class DimensionalityGateTests(unittest.TestCase):
    def test_the_failed_gate_is_stated(self):
        text = prose(section(read("docs/TRUST_AND_RIGOR.md"), "Known limits"))
        self.assertIn("In XLNC's confirmatory calibration study, five of six pre-registered gates passed and the "
                      "unidimensionality gate failed: the ratings may reflect more than one dimension. A check against "
                      "outside human experts is not complete.", text)
        self.assertIn("It is not a test of the packs or banks in this repository.", text)


if __name__ == "__main__":
    unittest.main()
