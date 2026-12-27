"""Offline tests of the MHC item-bank loader and the items-by-judges adaptive engine."""
import dataclasses
import json
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import mhc_items  # noqa: E402
from aim.deploy import multi_item_adaptive as mia  # noqa: E402
from aim.deploy import seat_data as sd  # noqa: E402
from aim.deploy import seat_scoring as ss  # noqa: E402

FIXTURE = TREE / "tests" / "fixtures" / "mhc_canonical_items_v1.json"


def _judges(data, level, n=3):
    seats = [s for (_i, lv), s in data.seats.items() if lv == level and s.seat_scoring == "SCORED" and s.severity_se is not None]
    seats.sort(key=lambda s: (s.rank_within_order, s.identity))
    return seats[:n]


class ItemBankLoaderTests(unittest.TestCase):
    def tearDown(self):
        mhc_items.set_items_path_override(None)

    def test_missing_file_falls_back_to_holistic(self):
        missing = TREE / "tests" / "fixtures" / "does-not-exist-mhc-items.json"
        self.assertIsNone(mhc_items.load_item_bank(missing))
        self.assertEqual(mhc_items.item_count_or_holistic(missing), 1)
        shipped = mhc_items.load_item_bank()
        self.assertIsNotNone(shipped)
        self.assertEqual(shipped["item_count"], 8)

    def test_fixture_loads_schema_v1(self):
        bank = mhc_items.load_item_bank(FIXTURE)
        self.assertEqual(bank["schema"], "aim.deploy.mhc_items.v1")
        self.assertEqual(bank["item_count"], 3)
        self.assertTrue(bank["uncalibrated"])
        self.assertEqual(bank["items"][0]["item_id"], "MHC-L10-D1")

    def test_bad_schema_is_refused(self):
        with self.assertRaises(mhc_items.ItemBankError):
            mhc_items.validate_item_bank({"schema": "nope", "items": []})


class MultiItemEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.bank = mhc_items.load_item_bank(FIXTURE)
        cls.level = 10
        cls.seats_list = _judges(cls.data, cls.level, 3)
        cls.seats = {s.identity: s for s in cls.seats_list}
        cls.judges = [s.identity for s in cls.seats_list]

    def test_thresholds_match_seat_scoring_sign_convention(self):
        seat = self.seats_list[0]
        plain = seat.thresholds()
        shifted = mia.item_judge_thresholds(seat.steps, seat.severity, 0.0)
        for a, b in zip(plain, shifted):
            self.assertAlmostEqual(a, b, places=12)
        harder = mia.item_judge_thresholds(seat.steps, seat.severity, 0.5)
        self.assertGreater(harder[0], plain[0])

    def test_eap_warm_start_then_unbiased_mle(self):
        item = self.bank["items"][0]["item_id"]
        reads = [
            {"item_id": item, "judge": self.judges[0], "category": 0},
            {"item_id": item, "judge": self.judges[1], "category": 8},
        ]
        warm = mia.score_reads(self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level)
        self.assertEqual(warm["estimator"], "mle")
        self.assertIsNotNone(warm["location"])
        extreme = [{"item_id": item, "judge": self.judges[0], "category": 8}]
        early = mia.score_reads(self.bank, self.level, extreme, self.seats, self.data.rho_cal_by_level)
        self.assertEqual(early["estimator"], "eap_warm_start")
        self.assertIsNone(early["location"])
        self.assertIsNotNone(early["selection_theta"])
        interior = reads + [{"item_id": self.bank["items"][1]["item_id"], "judge": self.judges[0], "category": 4}]
        mle = mia.score_reads(self.bank, self.level, interior, self.seats, self.data.rho_cal_by_level)
        self.assertEqual(mle["estimator"], "mle")
        self.assertTrue(mle["scored"])
        self.assertNotEqual(mle["location"], mle["eap"]["theta"])

    def test_m1_equivalence_with_seat_scoring(self):
        seat = self.seats_list[0]
        other = self.seats_list[1]
        bank = {
            "schema": "aim.deploy.mhc_items.v1",
            "item_count": 1,
            "uncalibrated": False,
            "rho_item_within_text": 0.0,
            "rho_item_cross_judge": 0.0,
            "items": [{
                "item_id": "HOLISTIC",
                "target_level": 10,
                "dimension": "D1_structural_coordination",
                "delta_i": 0.0,
                "se_delta_i": 0.0,
            }],
        }
        cats = {seat.identity: 5, other.identity: 4}
        order = {
            "schema": ss.ORDER_SCHEMA,
            "level": self.level,
            "ratings": [{"identity": ident, "category": cat} for ident, cat in cats.items()],
            "ratings_are": "distinct_items",
        }
        # score_order_document may ignore unknown keys; use the public scorer on the two ratings.
        doc = ss.score_order_document({
            "schema": ss.ORDER_SCHEMA,
            "level": self.level,
            "ratings": [{"identity": ident, "category": cat} for ident, cat in cats.items()],
        })
        self.assertTrue(doc["scored"], doc)
        reads = [{"item_id": "HOLISTIC", "judge": ident, "category": cat} for ident, cat in cats.items()]
        scored = mia.score_reads(bank, self.level, reads, {seat.identity: seat, other.identity: other}, self.data.rho_cal_by_level)
        self.assertTrue(scored["scored"])
        # Calibration uncertainty changes the minimum-variance weights. The reported
        # location must solve the corresponding weighted PCM score equation.
        seats = {seat.identity: seat, other.identity: other}
        prepared = mia.prepare_reads(bank, self.level, reads, seats)
        residual = 0.0
        for read, weight in zip(prepared, scored["weights"]):
            info = mia.fisher_information(scored["variance_theta"], read["thresholds"])
            probs = mia.pcm_category_probs(scored["location"], read["thresholds"])
            expected = sum(k * prob for k, prob in enumerate(probs))
            residual += weight / info * (read["category"] - expected)
        self.assertAlmostEqual(residual, 0.0, places=8)
        self.assertLessEqual(scored["se"], doc["se"] + 1e-9)

        # Without calibration uncertainty, independent reads retain the seat estimate.
        exact = {ident: dataclasses.replace(value, severity_se=0.0) for ident, value in seats.items()}
        with mock.patch.object(mia, "pair_correlation", return_value=0.0):
            plain = mia.score_reads(bank, self.level, reads, exact, None)
        self.assertLessEqual(abs(plain["location"] - doc["location"]), 1e-9)
        prepared = mia.prepare_reads(bank, self.level, reads, exact)
        infos = [mia.fisher_information(doc["location"], r["thresholds"]) for r in prepared]
        self.assertAlmostEqual(plain["se"], 1.0 / math.sqrt(sum(infos)), places=8)

    def test_gls_covariance_pooling_and_no_repeat_pairs(self):
        reads = []
        used = set()
        for item in self.bank["items"]:
            for judge in self.judges:
                pair = mia.select_next_pair(
                    self.bank, self.level, self.judges, self.seats, used, reads,
                    target_level=10,
                    judge_meta={j: {"mcpk": self.seats[j].mcpk, "seat_se": self.seats[j].severity_se} for j in self.judges},
                )
                self.assertIsNotNone(pair)
                self.assertNotIn(pair, used)
                used.add(pair)
                reads.append({"item_id": pair[0], "judge": pair[1], "category": 3 + (len(reads) % 3)})
        self.assertEqual(len(used), self.bank["item_count"] * len(self.judges))
        self.assertEqual(mia.max_reads_for(self.bank, self.judges), 9)
        self.assertIsNone(mia.select_next_pair(self.bank, self.level, self.judges, self.seats, used, reads))
        scored = mia.score_reads(self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level)
        self.assertTrue(scored["scored"])
        self.assertIsNotNone(scored["gls"])
        self.assertGreater(scored["gls"]["variance"], 0.0)
        self.assertEqual(len(scored["gls"]["weights"]), len(reads))
        self.assertAlmostEqual(sum(scored["gls"]["weights"]), 1.0, places=6)

    def test_exceedance_matches_95_ci_overlap_rule(self):
        cuts = mia.load_cut_table()
        self.assertIn("10", cuts)
        cut = cuts["10"]["cut"]
        se_cut = cuts["10"]["cut_se"]
        theta = cut + 2.0
        se_target = 0.20
        se_combined = math.sqrt(se_target ** 2 + se_cut ** 2)
        p = mia.exceedance_probability(theta, se_combined, cut)
        clears = abs(theta - cut) > 1.96 * se_combined
        self.assertTrue(clears)
        self.assertGreater(p, 0.975)
        theta_overlap = cut + 0.1
        p2 = mia.exceedance_probability(theta_overlap, se_combined, cut)
        clears2 = abs(theta_overlap - cut) > 1.96 * se_combined
        self.assertFalse(clears2)
        self.assertLess(p2, 0.975)
        self.assertGreater(p2, 0.025)

    def test_all_extreme_stop_is_not_scored(self):
        item = self.bank["items"][0]["item_id"]
        reads = [{"item_id": item, "judge": judge, "category": 8} for judge in self.judges]
        scored = mia.score_reads(self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level)
        self.assertFalse(scored["scored"])
        self.assertIsNone(scored["location"])
        self.assertEqual(scored["reason"], "OUT_OF_GRID")
