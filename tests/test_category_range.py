"""Category range fix: the public scorer refuses a rating category that is not a whole number from 0 to the number of
that item's steps (0 to 8 for every published judge row), with a clear one-line error, and scores valid ratings exactly
as before. Standard library unittest only. Run from the tree root: python3 -B -m unittest discover -s tests
"""
import json
import sys
import unittest
from pathlib import Path

import numpy as np

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import severity as SV  # noqa: E402

STEPS = json.loads((TREE / "data" / "step_values_oct25.json").read_text())["judges"]
JUDGE = "mistral-small-3-2-24b-instruct"
ROW = STEPS[JUDGE]["steps_scoring"]
README_EXAMPLE = (-0.9338885790739966, 0.46744289823548063, "mle")


def ratings_for(cats, steps=None):
    return [(JUDGE, ROW if steps is None else steps, c) for c in cats]


def score(cats, steps=None, sev=0.0):
    return SV.estimate_theta_with_caller_severities(ratings_for(cats, steps), {JUDGE: sev})


def plain(cats, sev=0.0):
    """The same ratings through the unvalidated engine path, the reference for 'same as before'."""
    return SV.estimate_theta([(ROW, c, sev) for c in cats])


class CategoryRange(unittest.TestCase):
    def test_every_judge_row_has_eight_steps_so_the_range_is_0_to_8(self):
        for name, row in STEPS.items():
            self.assertEqual(len(row["steps_scoring"]), 8, name)

    def test_nine_and_minus_one_are_refused(self):
        for bad in (9, -1):
            with self.assertRaises(SV.RatingCategoryOutOfRange) as ctx:
                score((bad,))
            err = ctx.exception
            self.assertIsInstance(err, ValueError)
            self.assertIsInstance(err, SV.IntakeRowInvalid)
            self.assertEqual(err.code, "RATING_CATEGORY_OUT_OF_RANGE")
            msg = str(err)
            self.assertNotIn("\n", msg)
            self.assertIn(repr(bad), msg)
            self.assertIn("0 to 8", msg)
            self.assertIn("rating 1", msg)

    def test_far_out_values_are_refused(self):
        for bad in (10, 100, -100, 10 ** 400, np.int64(9), np.int64(-1)):
            with self.assertRaises(SV.RatingCategoryOutOfRange):
                score((bad,))

    def test_a_huge_value_gives_a_short_one_line_message(self):
        with self.assertRaises(SV.RatingCategoryOutOfRange) as ctx:
            score((10 ** 400,))
        self.assertLess(len(str(ctx.exception)), 200)
        self.assertNotIn("\n", str(ctx.exception))

    def test_not_whole_numbers_are_refused(self):
        for bad in (4.5, 0.5, 7.999, -0.5, float("nan"), float("inf"), float("-inf"), np.float64(2.5),
                    True, False, "5", None, (5,), [5]):
            with self.assertRaises(SV.RatingCategoryOutOfRange, msg=repr(bad)):
                score((bad,))

    def test_the_bad_rating_is_named_by_position(self):
        with self.assertRaises(SV.RatingCategoryOutOfRange) as ctx:
            score((5, 6, 9, 4))
        self.assertIn("rating 3", str(ctx.exception))
        self.assertNotIn("\n", str(ctx.exception))

    def test_one_bad_rating_refuses_the_whole_call(self):
        with self.assertRaises(SV.RatingCategoryOutOfRange):
            score((0, 8, -1))
        with self.assertRaises(SV.RatingCategoryOutOfRange):
            score((0, 8, 9))

    def test_boundary_values_just_inside_are_accepted(self):
        for ok in (0, 1, 7, 8):
            res = score((ok, 4))
            self.assertEqual(tuple(res), tuple(plain((ok, 4))), ok)
            self.assertEqual(res.result_label, SV.RESULT_LABEL)
        self.assertEqual(tuple(score((0,))), tuple(plain((0,))))
        self.assertEqual(tuple(score((8,))), tuple(plain((8,))))

    def test_whole_number_forms_give_the_same_score_as_the_int(self):
        want = tuple(plain((5, 6, 4)))
        for cats in ((5.0, 6.0, 4.0), (np.int64(5), np.int32(6), np.int8(4)), (np.float64(5.0), 6, 4)):
            self.assertEqual(tuple(score(cats)), want, cats)

    def test_readme_example_is_unchanged(self):
        self.assertEqual(tuple(score((5, 6, 4))), README_EXAMPLE)
        self.assertEqual(str(score((5, 6, 4))), "-0.9338885790739966 0.46744289823548063 mle\n" + SV.RESULT_LABEL)

    def test_every_valid_pattern_of_two_matches_the_plain_path(self):
        for a in range(0, 9):
            for b in range(0, 9):
                self.assertEqual(tuple(score((a, b))), tuple(plain((a, b))), (a, b))

    def test_range_follows_the_item_steps(self):
        short = ROW[:3]
        self.assertEqual(len(short), 3)
        for ok in (0, 3):
            self.assertEqual(len(tuple(score((ok,), steps=short))), 3)
        for bad in (4, 8, -1):
            with self.assertRaises(SV.RatingCategoryOutOfRange):
                score((bad,), steps=short)
        with self.assertRaises(SV.RatingCategoryOutOfRange) as ctx:
            score((4,), steps=short)
        self.assertIn("0 to 3", str(ctx.exception))

    def test_earlier_refusals_come_first_and_are_unchanged(self):
        with self.assertRaises(SV.CallerSeveritiesRequired):
            SV.estimate_theta_with_caller_severities([], {JUDGE: 0.0})
        with self.assertRaises(SV.CallerSeveritiesRequired):
            SV.estimate_theta_with_caller_severities(ratings_for((9,)), None)
        with self.assertRaises(SV.CallerSeveritiesRequired):
            SV.estimate_theta_with_caller_severities(ratings_for((9,)), {})

    def test_the_engine_path_and_the_calibration_data_are_not_changed(self):
        self.assertEqual(SV.estimate_theta.__module__, "aim.deploy.severity")
        self.assertEqual(SV.MHC_ORDERS, range(7, 14))
        self.assertEqual(SV.DEFAULT_GRID, (-6.0, 6.0, 0.025))


if __name__ == "__main__":
    unittest.main()
