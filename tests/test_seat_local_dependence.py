"""Tests of the local-dependence correction of the reported standard error in aim.deploy.seat_scoring: one seat,
repeat calls against distinct items, two to four judges of different or the same family group, FIXED_ROW seats, the
reported standard error against se_independence, and the band values. Standard library unittest only."""
import json
import math
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402

TOL = 1e-12
PATTERN = (4, 5)
CROSS = {8: 0.251, 9: 0.326, 10: 0.146, 11: 0.061, 12: 0.337}
CAL = {8: 0.204, 9: 0.458, 10: 0.538, 11: 0.685, 12: 0.385}
R4 = "cal_2027_01_b9offset_only_r4"


def _seats(data, level):
    return sorted((s for (_i, lv), s in data.seats.items() if lv == level and s.severity_se is not None),
                  key=lambda s: s.rank_within_order)


def _ratings(judges, per_judge=4):
    return [(j, PATTERN[i % 2]) for j in judges for i in range(per_judge)]


def _order_text(level, judges, per_judge=4, ratings_are=None):
    doc = {"schema": ss.ORDER_SCHEMA, "level": level,
           "ratings": [{"identity": j, "category": k} for j, k in _ratings(judges, per_judge)]}
    if ratings_are is not None:
        doc["ratings_are"] = ratings_are
    return json.dumps(doc)


def _expected(level, result, rho_w, rho_b=None, rho_cal=None):
    """Recompute the corrected standard error from the judges of a result, with the ruled values."""
    judges = list(result.judges)
    total = sum(j.information for j in judges)
    engine = 0.0
    for j in judges:
        engine += j.information * (1.0 + (j.n_ratings - 1) * rho_w)
    for a, i in enumerate(judges):
        for k in judges[a + 1:]:
            if rho_b is not None:
                rho = rho_b
            elif i.family_group == k.family_group:
                rho = max(0.295, CROSS[level])
            else:
                rho = CROSS[level]
            engine += 2.0 * rho * math.sqrt(i.n_ratings * i.information) * math.sqrt(k.n_ratings * k.information)
    engine /= total * total
    seat = 0.0
    for j in judges:
        seat += (j.information / total * j.seat_se) ** 2
    for a, i in enumerate(judges):
        for k in judges[a + 1:]:
            if i.role == "FIXED_ROW" or k.role == "FIXED_ROW":
                continue
            rc = CAL[level] if rho_cal is None else rho_cal
            seat += 2.0 * rc * (i.information / total) * (k.information / total) * i.seat_se * k.seat_se
    return math.sqrt(engine + seat)


class LocalDependenceTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.r4 = sd.load_seat_data(pack_id=R4)

    def test_band_values_are_the_ruled_values(self):
        self.assertEqual(ss.RHO_W_REPEAT_CALLS, 0.974)
        self.assertEqual(ss.RHO_B_CROSS_FAMILY, CROSS)
        self.assertEqual(ss.RHO_B_SAME_FAMILY, 0.295)
        self.assertEqual(self.r4.rho_cal_by_level, CAL)
        self.assertEqual(self.data.rho_cal_by_level, {8: 0.211, 9: 0.495, 10: 0.501, 11: 0.707, 12: 0.406})
        for level in sd.LEVELS:
            self.assertEqual(ss.rho_b_for(level, "A", "B"), CROSS[level])
            self.assertEqual(ss.rho_b_for(level, "A", "A"), max(0.295, CROSS[level]))
            self.assertGreaterEqual(ss.rho_b_for(level, "A", "A"), ss.rho_b_for(level, "A", "B"))
        self.assertEqual(ss.rho_b_for(9, "A", "A"), 0.326)
        self.assertEqual(ss.rho_b_for(12, "A", "A"), 0.337)

    def test_single_seat_single_rating_is_the_independence_value(self):
        n = 0
        for level in sd.LEVELS:
            for seat in _seats(self.data, level):
                for category in range(1, 8):
                    try:
                        r = ss.score_order(level, [(seat.identity, category)])
                    except ss.SeatRefusal:
                        continue
                    n += 1
                    self.assertEqual(r.n_ratings, 1)
                    self.assertLessEqual(abs(r.se - r.se_independence), TOL, (level, seat.identity, category))
                    doc = ss.score_order_document(json.dumps({"schema": ss.ORDER_SCHEMA, "level": level, "ratings": [{"identity": seat.identity, "category": category}]}))
                    self.assertEqual(doc["se"], r.se)
                    self.assertEqual(doc["se_independence"], r.se_independence)
        self.assertGreater(n, 100)

    def test_repeat_calls_and_distinct_items(self):
        for level in sd.LEVELS:
            seat = _seats(self.data, level)[0].identity
            for count in (2, 4, 8):
                repeat = ss.score_order(level, _ratings([seat], count))
                distinct = ss.score_order(level, _ratings([seat], count), ratings_are="distinct_items")
                self.assertLessEqual(abs(repeat.se - _expected(level, repeat, 0.974)), TOL)
                self.assertLessEqual(abs(distinct.se - distinct.se_independence), TOL)
                self.assertEqual(repeat.se_independence, distinct.se_independence)
                self.assertGreater(repeat.se, distinct.se)
                via_text = ss.score_order_text(_order_text(level, [seat], count, "distinct_items"))
                self.assertEqual(via_text.se, distinct.se)
                via_doc = ss.score_order_document(_order_text(level, [seat], count, "repeat_calls"))
                self.assertEqual(via_doc["se"], repeat.se)
            four = ss.score_order(level, _ratings([seat], 4))
            eight = ss.score_order(level, _ratings([seat], 8))
            self.assertLess(four.se - eight.se, 0.01)
            self.assertGreater(four.se_independence - eight.se_independence, 0.05)

    def test_ratings_are_refuses_other_values(self):
        bad = ss.score_order_document(_order_text(8, [_seats(self.data, 8)[0].identity], 4, "something"))
        self.assertFalse(bad["scored"])
        self.assertEqual(bad["refusal"]["code"], "ORDER_MALFORMED")
        self.assertIsNone(bad["se_independence"])
        with self.assertRaises(ValueError):
            ss.score_order(8, _ratings([_seats(self.data, 8)[0].identity]), ratings_are="other")

    def _cross_family(self, level, count):
        chosen, families = [], set()
        for s in _seats(self.r4, level):
            if s.family_group not in families:
                chosen.append(s.identity)
                families.add(s.family_group)
            if len(chosen) == count:
                return chosen
        self.fail("no %d judges of different family groups at L%d" % (count, level))

    def test_two_to_four_cross_family_against_same_family(self):
        for level in sd.LEVELS:
            for count in (2, 3, 4):
                judges = self._cross_family(level, count)
                r = ss.score_order(level, _ratings(judges), data=self.r4)
                self.assertEqual(len(r.judges), count)
                self.assertLessEqual(abs(r.se - max(_expected(level, r, 0.974), r.se_independence)), TOL,
                                     (level, count))
                self.assertGreater(r.se, r.se_independence)
        # Same family group: two NVIDIA seats at L8, and two Alibaba seats at L11.
        for level, family in ((8, "NVIDIA"), (11, "Alibaba"), (9, "Anthropic"), (12, "Anthropic")):
            pair = [s.identity for s in _seats(self.r4, level) if s.family_group == family][:2]
            self.assertEqual(len(pair), 2)
            r = ss.score_order(level, _ratings(pair), data=self.r4)
            self.assertEqual(r.judges[0].family_group, r.judges[1].family_group)
            self.assertLessEqual(abs(r.se - max(_expected(level, r, 0.974), r.se_independence)), TOL, level)
            as_cross = _expected(level, r, 0.974, rho_b=CROSS[level])
            if max(0.295, CROSS[level]) > CROSS[level]:
                self.assertGreater(r.se, as_cross, level)

    def test_fixed_row_seat_is_independent_of_estimated_seat_calibration_error(self):
        seen = 0
        for level in sd.LEVELS:
            fixed = [s for s in _seats(self.data, level) if s.role == "FIXED_ROW"]
            others = [s for s in _seats(self.data, level) if s.role != "FIXED_ROW"]
            for f in fixed:
                judges = [f.identity, others[0].identity]
                r = ss.score_order(level, _ratings(judges))
                seen += 1
                self.assertLessEqual(abs(r.se - max(_expected(level, r, 0.974), r.se_independence)), TOL, level)
                with_cal = _expected(level, r, 0.974, rho_cal=CAL[level])
                # rho_cal is skipped for the FIXED_ROW pair, so a nonzero rho_cal would give a different value
                # only if the pair were both estimated; check the seat term directly.
                info = {j.identity: j.information for j in r.judges}
                seats = {s.identity: s for s in _seats(self.data, level)}
                self.assertLessEqual(abs(ss.corrected_seat_variance(level, info, seats_for(seats, info),
                                                                   self.data.rho_cal_by_level)
                                         - sum((info[i] / sum(info.values()) * seats[i].severity_se) ** 2
                                               for i in info)), TOL)
                self.assertGreater(with_cal, 0.0)
        self.assertGreater(seen, 0)
        # Two estimated seats do carry rho_cal.
        est = [s.identity for s in _seats(self.r4, 8) if s.role != "FIXED_ROW"][:2]
        r = ss.score_order(8, _ratings(est), data=self.r4)
        info = {j.identity: j.information for j in r.judges}
        seats = {s.identity: s for s in _seats(self.r4, 8)}
        total = sum(info.values())
        plain = sum((info[i] / total * seats[i].severity_se) ** 2 for i in info)
        self.assertGreater(ss.corrected_seat_variance(8, info, seats_for(seats, info), self.r4.rho_cal_by_level), plain)

    def test_reported_se_is_never_below_the_independence_audit_value(self):
        n = 0
        for level in sd.LEVELS:
            seats = [s.identity for s in _seats(self.r4, level)]
            for count in range(1, min(4, len(seats)) + 1):
                for per in (1, 2, 4, 6):
                    for ratings_are in ("repeat_calls", "distinct_items"):
                        try:
                            r = ss.score_order(level, _ratings(seats[:count], per), data=self.r4,
                                               ratings_are=ratings_are)
                        except ss.SeatRefusal:
                            continue
                        n += 1
                        self.assertGreaterEqual(r.se, r.se_independence - TOL)
                        self.assertLessEqual(abs(r.range_high - r.location - 2.0 * r.se), 1e-9)
                        self.assertLessEqual(abs(r.location - r.range_low - 2.0 * r.se), 1e-9)
                        self.assertIn("se_independence", r.to_dict())
        self.assertGreater(n, 100)

    def test_default_stays_one_seat_per_order(self):
        pack = json.loads((TREE / "packs" / "cal_2027_01_l8l12" / "CAL_2027_01_L8L12.json").read_text())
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


def seats_for(seats, info):
    return {i: seats[i] for i in info}


if __name__ == "__main__":
    unittest.main()
