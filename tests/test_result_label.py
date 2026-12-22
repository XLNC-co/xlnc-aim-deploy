"""Result label: the public score carries "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)."
Standard library unittest only. Run from the tree root: python3 -B -m unittest discover -s tests
"""
import hashlib
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import cut_se as CSE          # noqa: E402
from aim.deploy import ladder as LD           # noqa: E402
from aim.deploy import sequential_test as SQ  # noqa: E402
from aim.deploy import severity as SV         # noqa: E402

LABEL = "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)."
LABEL_BYTES = b"COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)."

STEPS = json.loads((TREE / "data" / "step_values_oct25.json").read_text())["judges"]
JUDGE = "mistral-small-3-2-24b-instruct"
# name -> (ratings categories, caller severity, expected (theta, se, method) computed on the unchanged tree)
CASES = {
    "readme_example": ((5, 6, 4), 0.0,
                       (-0.9338885790739966, 0.46744289823548063, "mle")),
    "readme_example_severity_half": ((5, 6, 4), 0.5, None),
    "low_categories": ((1, 2, 0), 0.0, None),
    "high_categories": ((8, 7, 8), -0.3, None),
}


def ratings_for(cats):
    return [(JUDGE, STEPS[JUDGE]["steps_scoring"], c) for c in cats]


def score(cats, sev):
    return SV.estimate_theta_with_caller_severities(ratings_for(cats), {JUDGE: sev})


class ResultLabel(unittest.TestCase):
    def test_label_constant_is_byte_exact(self):
        self.assertEqual(SV.RESULT_LABEL.encode("utf-8"), LABEL_BYTES)
        self.assertEqual(SV.RESULT_LABEL, LABEL)

    def test_returned_score_carries_the_label(self):
        for name, (cats, sev, _) in CASES.items():
            res = score(cats, sev)
            self.assertEqual(getattr(res, "result_label", None), LABEL, name)

    def test_str_of_returned_score_prints_values_then_label(self):
        cats, sev, want = CASES["readme_example"]
        res = score(cats, sev)
        self.assertEqual(str(res).encode("utf-8"),
                         b"-0.9338885790739966 0.46744289823548063 mle\n"
                         b"COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).")
        for name, (cats, sev, _) in CASES.items():
            res = score(cats, sev)
            lines = str(res).split("\n")
            self.assertEqual(len(lines), 2, name)
            self.assertEqual(lines[0], f"{res[0]} {res[1]} {res[2]}", name)
            self.assertEqual(lines[1].encode("utf-8"), LABEL_BYTES, name)
            self.assertEqual(str(res).encode("utf-8"),
                             f"{res[0]} {res[1]} {res[2]}".encode("utf-8") + b"\n" + LABEL_BYTES, name)
            self.assertFalse(str(res).endswith("\n"), name)

    def test_print_of_result_writes_exactly_the_two_lines_and_a_trailing_newline(self):
        cats, sev, _ = CASES["readme_example"]
        result = score(cats, sev)
        theta, se, method = result
        buf = io.StringIO()
        with redirect_stdout(buf):
            print(result)
        self.assertEqual(buf.getvalue().encode("utf-8"),
                         b"-0.9338885790739966 0.46744289823548063 mle\n"
                         b"COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).\n")
        self.assertEqual((theta, se, method), (-0.9338885790739966, 0.46744289823548063, "mle"))

    def test_scores_unpack_and_compare_as_the_plain_tuple(self):
        for name, (cats, sev, want) in CASES.items():
            res = score(cats, sev)
            theta, se, method = res
            self.assertEqual(len(res), 3, name)
            self.assertIsInstance(res, tuple, name)
            self.assertEqual(tuple(res), (theta, se, method), name)
            self.assertEqual(res, (theta, se, method), name)
            self.assertEqual(repr(res), repr((theta, se, method)), name)
            if want is not None:
                self.assertEqual((theta, se, method), want, name)
                self.assertEqual(repr((theta, se, method)),
                                 "(-0.9338885790739966, 0.46744289823548063, 'mle')", name)

    def test_readme_example_print_of_unpacked_values_is_unchanged_and_scoring_writes_no_stdout(self):
        cats, sev, _ = CASES["readme_example"]
        buf = io.StringIO()
        with redirect_stdout(buf):
            theta, se, method = score(cats, sev)
            print(theta, se, method)
        self.assertEqual(buf.getvalue(), "-0.9338885790739966 0.46744289823548063 mle\n")

    def test_refusals_are_unchanged(self):
        cats = (5, 6, 4)
        for ratings, sev in (([], {JUDGE: 0.0}), (ratings_for(cats), None), (ratings_for(cats), {}),
                             (ratings_for(cats), {"other-judge": 0.0})):
            with self.assertRaises(SV.CallerSeveritiesRequired):
                SV.estimate_theta_with_caller_severities(ratings, sev)

    def test_protected_lines_unchanged(self):
        lad = (TREE / "aim" / "deploy" / "ladder.py").read_text().split("\n")
        self.assertEqual(lad[79], 'RANGE_LABEL = "interval (not yet calibrated for this case)"       # the Mode 1 range label unless range_line returns a calibrated one; never "certified"')
        self.assertEqual(lad[86], "HOLD_FIX_LANDED = False")
        seq = (TREE / "aim" / "deploy" / "sequential_test.py").read_text().split("\n")
        self.assertIn('The reported interval is theta +/- 2.3 x sqrt(SE_test^2 + u_offset^2). Its coverage was checked in simulation only, and the label states that coverage per judge pair.', seq[18])
        self.assertEqual(hashlib.sha256((TREE / "aim" / "deploy" / "sequential_test.py").read_bytes()).hexdigest(),
                         "27dba2145559196cff06aa57a9254d23cb139a1824644795c4d2632ed9935b89")
        self.assertIs(LD.HOLD_FIX_LANDED, False)
        self.assertEqual(LD.RANGE_LABEL, 'interval (not yet calibrated for this case)')
        self.assertFalse(hasattr(LD, "WIDENED_LABEL"))
        self.assertIs(LD.N1_FAR_FROM_CUT_SIM_CONFIRMED, False)
        self.assertTrue(hasattr(SQ, "decide_on_reads"))
        cuts = CSE.load_cut_se()
        self.assertIsNotNone(cuts)


if __name__ == "__main__":
    unittest.main()
