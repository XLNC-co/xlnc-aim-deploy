"""End-to-end score_order tests for pack-manifest rho_cal_by_level: a pack that publishes the field scores a
multi-judge order of estimated seats with the corrected standard error, and a missing field or missing level refuses
with typed RHO_CAL_MISSING. Standard library unittest only."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import math
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import rho_cal_se as rc          # noqa: E402
from aim.deploy import seat_data as sd           # noqa: E402
from aim.deploy import seat_scoring as ss        # noqa: E402

R4 = "cal_2027_01_b9offset_only_r4"
RHO3 = {8: 0.204, 9: 0.458, 10: 0.538, 11: 0.685, 12: 0.385}
PATTERN = (4, 5)
TOL = 1e-12


def _seats(data, level):
    return sorted((s for (_i, lv), s in data.seats.items() if lv == level and s.severity_se is not None),
                  key=lambda s: s.rank_within_order)


def _ratings(judges, per_judge=4):
    return [(j, PATTERN[i % 2]) for j in judges for i in range(per_judge)]


def _estimated_pair(data, level):
    est = [s.identity for s in _seats(data, level) if s.role != "FIXED_ROW"]
    return est[:2]


def _expected_se(level, result, rho_cal):
    judges = list(result.judges)
    total = sum(j.information for j in judges)
    engine = 0.0
    for j in judges:
        engine += j.information * (1.0 + (j.n_ratings - 1) * 0.974)
    for a, i in enumerate(judges):
        for k in judges[a + 1:]:
            rho_b = 0.295 if i.family_group == k.family_group else 0.0
            cross = ss.RHO_B_CROSS_FAMILY[level]
            rho = max(rho_b, cross) if i.family_group == k.family_group else cross
            engine += 2.0 * rho * math.sqrt(i.n_ratings * i.information) * math.sqrt(k.n_ratings * k.information)
    engine /= total * total
    seat = 0.0
    for j in judges:
        seat += (j.information / total * j.seat_se) ** 2
    for a, i in enumerate(judges):
        for k in judges[a + 1:]:
            if i.role == "FIXED_ROW" or k.role == "FIXED_ROW":
                continue
            seat += 2.0 * rho_cal * (i.information / total) * (k.information / total) * i.seat_se * k.seat_se
    return math.sqrt(engine + seat)


class ScoreOrderRhoCalTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.default = sd.load_seat_data()
        cls.r4 = sd.load_seat_data(pack_id=R4)
        cls.l8 = sd.load_seat_data(pack_id="cal_2027_01_l8l12")

    def test_r4_manifest_publishes_rho_cal_by_level(self):
        self.assertEqual(self.r4.rho_cal_by_level, RHO3)
        self.assertEqual(self.default.rho_cal_by_level, {8: 0.211, 9: 0.495, 10: 0.501, 11: 0.707, 12: 0.406})
        self.assertIsNone(self.l8.rho_cal_by_level)

    def test_score_order_uses_manifest_rho_cal_and_succeeds(self):
        for level in sd.LEVELS:
            pair = _estimated_pair(self.r4, level)
            self.assertEqual(len(pair), 2, level)
            result = ss.score_order(level, _ratings(pair), data=self.r4)
            self.assertEqual(len(result.judges), 2)
            want = max(_expected_se(level, result, RHO3[level]), result.se_independence)
            self.assertLessEqual(abs(result.se - want), TOL, level)
            info = {j.identity: j.information for j in result.judges}
            seats = {s.identity: s for s in _seats(self.r4, level)}
            self.assertGreater(ss.corrected_seat_variance(level, info, {i: seats[i] for i in info},
                                                          self.r4.rho_cal_by_level),
                               sum((info[i] / sum(info.values()) * seats[i].severity_se) ** 2 for i in info))

    def test_missing_rho_cal_by_level_refuses_typed(self):
        pair = _estimated_pair(self.l8, 8)
        with self.assertRaises(ss.SeatRefusal) as caught:
            ss.score_order(8, _ratings(pair), data=self.l8)
        self.assertEqual(caught.exception.code, "RHO_CAL_MISSING")
        self.assertTrue(caught.exception.message.startswith("RHO_CAL_MISSING: "))
        doc = ss.score_order_document(
            json.dumps({"schema": ss.ORDER_SCHEMA, "level": 8,
                        "ratings": [{"identity": i, "category": 4} for i in pair]}),
            data=self.l8)
        self.assertFalse(doc["scored"])
        self.assertEqual(doc["refusal"]["code"], "RHO_CAL_MISSING")
        self.assertEqual(doc["refusal"]["kind"], "order")
        self.assertEqual(doc["refusal"]["exit_status"], 3)

    def test_missing_level_in_rho_cal_refuses_typed(self):
        import dataclasses
        partial = dict(self.r4.rho_cal_by_level)
        del partial[10]
        data = dataclasses.replace(self.r4, rho_cal_by_level=partial)
        pair = _estimated_pair(self.r4, 10)
        doc = ss.score_order_document(
            json.dumps({"schema": ss.ORDER_SCHEMA, "level": 10,
                        "ratings": [{"identity": i, "category": 4} for i in pair]}),
            data=data)
        self.assertFalse(doc["scored"])
        self.assertEqual(doc["refusal"]["code"], "RHO_CAL_MISSING")
        self.assertNotIn("KeyError", doc["refusal"]["message"])

    def test_malformed_manifest_field_is_seat_data_invalid(self):
        with self.assertRaises(rc.RhoCalManifestInvalid) as caught:
            rc.validate_manifest_rho_cal({"rho_cal_by_level": {"8": 1.2}, "levels": [8]})
        self.assertEqual(caught.exception.code, "SEAT_DATA_INVALID")

    def test_same_family_disclosure_is_published(self):
        self.assertIn("same family group", rc.SAME_FAMILY_DISCLOSURE)
        self.assertIn("no same-family rho_cal is published", rc.SAME_FAMILY_DISCLOSURE)


if __name__ == "__main__":
    unittest.main()
