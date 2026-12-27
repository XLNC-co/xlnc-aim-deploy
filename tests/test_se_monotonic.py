# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Minimum-variance scoring and the single-sample diminishing-returns stop."""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aim.deploy import multi_item_adaptive as mia
from aim.deploy.mhc_items import load_item_bank
from aim.deploy.seat_data import load_seat_data
from tests.test_stdlib_mle_fallback import without_numpy


class TestMinimumVarianceScoring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bank = load_item_bank()
        cls.data = load_seat_data()
        cls.level = 11
        cls.seats = {j: s for (j, lv), s in cls.data.seats.items() if lv == cls.level}
        cls.judges = sorted(cls.seats)

    def reads(self, n=24):
        items = [it["item_id"] for it in self.bank["items"]]
        pairs = [(it, j) for it in items for j in self.judges]
        pairs.sort(key=lambda p: (self.judges.index(p[1]) + items.index(p[0]), p))
        return [
            {"item_id": it, "judge": j, "category": (5, 6, 6, 7, 5, 6)[i % 6]}
            for i, (it, j) in enumerate(pairs[:n])
        ]

    def check_sequence(self):
        reads = self.reads()
        previous = float("inf")
        for k in range(1, len(reads) + 1):
            prepared = mia.prepare_reads(self.bank, self.level, reads[:k], self.seats)
            var = mia.honest_variance(
                self.bank, self.level, prepared, 0.1, self.seats, self.data.rho_cal_by_level
            )
            w = var["weights"]
            self.assertTrue(all(x >= 0.0 for x in w))
            self.assertAlmostEqual(sum(w), 1.0, places=10)
            self.assertLessEqual(var["se_target"], previous + 1e-8)
            previous = var["se_target"]
            total = var["var_engine"] + var["var_judge_cal"] + var["var_item_cal"]
            self.assertAlmostEqual(var["se_target"], max(math.sqrt(total), var["se_independence"]), places=10)
            doc = mia.score_reads(self.bank, self.level, reads[:k], self.seats, self.data.rho_cal_by_level)
            self.assertTrue(doc["scored"])
            residual = 0.0
            for read, weight, info in zip(prepared, doc["weights"], [mia.fisher_information(doc["variance_theta"], r["thresholds"]) for r in prepared]):
                if weight:
                    probs = mia.pcm_category_probs(doc["location"], read["thresholds"])
                    expected = sum(c * p for c, p in enumerate(probs))
                    residual += weight / info * (read["category"] - expected)
            self.assertAlmostEqual(residual, 0.0, places=7)

    def test_monotonic_correlated_reads_with_default_engine(self):
        self.check_sequence()

    def test_monotonic_correlated_reads_without_numpy(self):
        with without_numpy():
            self.check_sequence()

    def test_numpy_and_stdlib_results_match(self):
        reads = self.reads(12)
        normal = mia.score_reads(self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level)
        with without_numpy():
            fallback = mia.score_reads(self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level)
        self.assertAlmostEqual(normal["location"], fallback["location"], places=7)
        self.assertAlmostEqual(normal["se"], fallback["se"], places=7)

    def test_simplex_solver_handles_singular_covariance(self):
        self.assertEqual(mia.simplex_min_variance([]), [])
        self.assertEqual(mia.simplex_min_variance([[2.0]]), [1.0])
        w = mia.simplex_min_variance([[1.0, 1.0], [1.0, 1.0]])
        self.assertAlmostEqual(sum(w), 1.0)
        w = mia.simplex_min_variance([[1.0, 0.0], [0.0, 3.0]])
        self.assertAlmostEqual(w[0], 0.75, places=5)
        self.assertAlmostEqual(w[1], 0.25, places=5)

    def test_selector_uses_same_calibration_correlation(self):
        reads = self.reads(8)
        prepared = mia.prepare_reads(self.bank, self.level, reads, self.seats)
        doc = mia.score_reads(self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level)
        theta = doc["variance_theta"]
        base = mia.honest_variance(self.bank, self.level, prepared, theta, self.seats, self.data.rho_cal_by_level)
        used = {(r["item_id"], r["judge"]) for r in reads}
        item_id, judge = mia.candidate_pairs(self.bank, self.judges, used)[0]
        extra = {"item_id": item_id, "judge": judge, "category": 4}
        trial = mia.prepare_reads(self.bank, self.level, [extra], self.seats)[0]
        projected = mia._candidate_variance(
            self.bank, self.level, prepared, base, trial, self.seats, theta, self.data.rho_cal_by_level
        )
        full = mia.honest_variance(
            self.bank, self.level, prepared + [trial], theta, self.seats, self.data.rho_cal_by_level
        )
        self.assertAlmostEqual(projected, full["se_target"], places=7)
        _, details, _ = mia._rank_candidates(
            self.bank, self.level, self.judges, self.seats, used, reads,
            rho_cal_by_level=self.data.rho_cal_by_level,
        )
        self.assertAlmostEqual(details["se_before"], doc["se"], places=10)

    def test_floor_requires_eight_reads_and_small_gain(self):
        reads = self.reads(24)
        used = {(r["item_id"], r["judge"]) for r in reads}
        _, early, _ = mia._rank_candidates(
            self.bank, self.level, self.judges, self.seats,
            {(r["item_id"], r["judge"]) for r in reads[:2]}, reads[:2],
            rho_cal_by_level=self.data.rho_cal_by_level,
        )
        self.assertFalse(mia.floor_reached(early))
        # A pool whose judges have already read most items offers little new information.
        pool = sorted({r["judge"] for r in reads})
        _, late, _ = mia._rank_candidates(
            self.bank, self.level, pool, self.seats, used, reads,
            rho_cal_by_level=self.data.rho_cal_by_level,
        )
        self.assertLess(late["expected_se_drop"], 0.003)
        self.assertTrue(mia.floor_reached(late))
        base = {"scored": True, "n_reads": 8, "expected_se_drop": 0.0029}
        self.assertTrue(mia.floor_reached(base))
        self.assertFalse(mia.floor_reached(dict(base, n_reads=7)))
        self.assertFalse(mia.floor_reached(dict(base, expected_se_drop=0.003)))
        self.assertFalse(mia.floor_reached(dict(base, scored=False)))

    def test_outlier_rating_remains_in_scoring_input(self):
        reads = self.reads(8)
        reads[-1] = dict(reads[-1], category=0)
        doc = mia.score_reads(self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level)
        self.assertEqual(doc["n_reads"], 8)
        self.assertEqual(len(doc["weights"]), 8)
        self.assertEqual(reads[-1]["category"], 0)


if __name__ == "__main__":
    unittest.main()
