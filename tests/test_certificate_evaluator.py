# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Synthetic tests for evaluator cross-check z and zeta scores."""
from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

import numpy as np

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import certificate as CERT  # noqa: E402
from aim.deploy import certificate_evaluator as EV  # noqa: E402


def _panel(shifts, u=0.12):
    return [{"judge": f"judge-{i:02d}", "mean": float(s), "posterior_sd": u, "n": 100} for i, s in enumerate(shifts)]


class EvaluatorCrosscheckTests(unittest.TestCase):
    def test_scores_match_definitions(self):
        shifts = [-0.05, -0.02, -0.01, 0.0, 0.01, 0.02, 0.03, 0.04, 0.06]
        res = EV.score_panel(_panel(shifts, u=0.10))
        v = np.asarray(shifts)
        med = float(np.median(v))
        sd = float(np.std(v, ddof=1))
        rsd = 1.4826 * float(np.median(np.abs(v - med)))
        self.assertAlmostEqual(res["reference"]["robust_median"], med, places=12)
        self.assertAlmostEqual(res["reference"]["sd_across_judges"], sd, places=12)
        self.assertAlmostEqual(res["reference"]["robust_sd_norm_mad"], rsd, places=12)
        for row, x in zip(res["judges"], shifts):
            self.assertAlmostEqual(row["z_vs_zero_panel_sd"], x / sd, places=12)
            self.assertAlmostEqual(row["z_vs_robust_median"], (x - med) / rsd, places=12)
            self.assertAlmostEqual(row["zeta_vs_zero"], x / 0.10, places=12)
            self.assertAlmostEqual(row["e_n"], row["zeta_vs_zero"] / 2.0, places=12)
        self.assertEqual(res["primary_score"], "zeta_vs_zero")

    def test_action_limits(self):
        self.assertEqual(EV.classify_score(2.0), "satisfactory")
        self.assertEqual(EV.classify_score(-2.0), "satisfactory")
        self.assertEqual(EV.classify_score(2.0001), "warning")
        self.assertEqual(EV.classify_score(-2.78), "warning")
        self.assertEqual(EV.classify_score(2.9999), "warning")
        self.assertEqual(EV.classify_score(3.0), "action")
        self.assertEqual(EV.classify_score(-3.5), "action")

    def test_warning_flagged_for_review_only(self):
        shifts = [0.0, 0.01, -0.01, 0.005, -0.005, 0.002, -0.002, 0.003, -0.2]
        res = EV.score_panel(_panel(shifts))
        flagged = {f["judge"] for f in res["review_flags"]}
        self.assertIn("judge-08", flagged)
        for f in res["review_flags"]:
            self.assertTrue(f["review_only"])

    def test_zeta_smaller_than_z_when_posterior_sd_exceeds_panel_sd(self):
        shifts = [-0.03, -0.01, 0.0, 0.01, 0.03, 0.02, -0.02]
        res = EV.score_panel(_panel(shifts, u=0.15))
        for row in res["judges"]:
            if row["mean"] != 0.0:
                self.assertLess(abs(row["zeta_vs_zero"]), abs(row["z_vs_zero_panel_sd"]))

    def test_rejects_bad_input(self):
        with self.assertRaises(CERT.CertificateError):
            EV.score_panel(_panel([0.1]))
        with self.assertRaises(CERT.CertificateError):
            EV.score_panel(_panel([0.1, 0.2], u=0.0))
        dup = _panel([0.1, 0.2])
        dup[1]["judge"] = dup[0]["judge"]
        with self.assertRaises(CERT.CertificateError):
            EV.score_panel(dup)
        bad = _panel([0.1, 0.2])
        bad[0]["mean"] = math.nan
        with self.assertRaises(CERT.CertificateError):
            EV.score_panel(bad)

    def test_multiple_sources(self):
        doc = EV.score_sources({"a": _panel([0.0, 0.01, -0.01]), "b": _panel([0.02, -0.02, 0.0, 0.01])})
        self.assertEqual(set(doc["sources"]), {"a", "b"})
        self.assertEqual(doc["sources"]["b"]["reference"]["n_judges"], 4)


if __name__ == "__main__":
    unittest.main()
