"""The scorer takes ratings from any number of judges. This test scores ratings from 36 judges, none of them listed in
data/step_values_oct25.json, with each judge's severity supplied by the caller.
Standard library unittest only. Run from the tree root: python3 -B -m unittest discover -s tests
"""
import json
import math
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import severity as SV  # noqa: E402

DATA = json.loads((TREE / "data" / "step_values_oct25.json").read_text())
# The common steps are shared values, not a judge row: scoring steps for a common-step judge are these plus the intercept term.
COMMON_SCORING_STEPS = [s + DATA["reference_intercept_term"] for s in DATA["common_steps_1_to_8"]]

N_JUDGES = 36
NAMES = ["customer-judge-%02d" % i for i in range(N_JUDGES)]
SEVERITIES = {nm: ((i % 7) - 3) * 0.15 for i, nm in enumerate(NAMES)}
RATINGS = [(nm, COMMON_SCORING_STEPS, (i * 3 + k * 2) % 9) for i, nm in enumerate(NAMES) for k in range(2)]


class ManyJudgesTest(unittest.TestCase):
    def test_more_than_30_judges_none_in_the_published_file(self):
        self.assertGreaterEqual(len(set(NAMES)), 30)
        self.assertGreater(len(set(NAMES)), 23)
        self.assertFalse(set(NAMES) & set(DATA["judges"]))
        self.assertEqual(len({r[0] for r in RATINGS}), N_JUDGES)

    def test_scores_ratings_from_all_the_judges(self):
        theta, se, method = SV.estimate_theta_with_caller_severities(RATINGS, SEVERITIES)
        self.assertTrue(math.isfinite(theta))
        self.assertTrue(math.isfinite(se) and se > 0)
        self.assertEqual(method, "mle")
        self.assertAlmostEqual(theta, -1.4716129092746701, places=6)
        self.assertAlmostEqual(se, 0.08374581257042474, places=6)

    def test_rating_order_does_not_change_the_score(self):
        a = SV.estimate_theta_with_caller_severities(RATINGS, SEVERITIES)
        b = SV.estimate_theta_with_caller_severities(list(reversed(RATINGS)), SEVERITIES)
        self.assertAlmostEqual(a[0], b[0], places=9)
        self.assertAlmostEqual(a[1], b[1], places=9)

    def test_one_missing_severity_among_many_judges_is_refused_by_name(self):
        sev = dict(SEVERITIES)
        del sev[NAMES[17]]
        with self.assertRaises(SV.CallerSeveritiesRequired) as cm:
            SV.estimate_theta_with_caller_severities(RATINGS, sev)
        self.assertIn(NAMES[17], str(cm.exception))


if __name__ == "__main__":
    unittest.main()
