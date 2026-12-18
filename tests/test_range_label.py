"""Range formula and the ordered range-line rule (the Mode 1 range rule).
Standard library unittest only (also runs under pytest).
Run from the tree root: python3 -B -m unittest discover -s tests

Covers: the formula theta +/- 2.3 x sqrt(SE_test^2 + 0.715^2); the walk (steps in order, first match stops, exactly one of L4a to L4e);
the three label cases (Deploy pair, L11 pair, stop paths not covered -> not yet calibrated); measurement mode; an unrecorded mode is
L4e; the 0.3 logit boundary with nonzero cuts; before N1 (the far-from-cut simulation check, ladder.N1_FAR_FROM_CUT_SIM_CONFIRMED) closes a step-4 result is L4c; the 2,000 reference partition-walk rows as vectors
(range_line_vectors_r4.json, from the reference partition walk script, which is not part of this release). The lock is untouched."""
import inspect
import json
import math
import sys
import unittest
from pathlib import Path

for _up in Path(__file__).resolve().parents:
    if (_up / "aim" / "deploy" / "ladder.py").is_file():
        TREE = _up
        break
sys.path.insert(0, str(TREE))

from aim.deploy import ladder as LD            # noqa: E402
from aim.deploy import sequential_test as SQ   # noqa: E402

try:
    from aim.deploy import cut_se as CSE       # noqa: E402  (the public tree only)
except ImportError:
    CSE = None

D, L11, L12, NOROW = LD.PAIR_DEPLOY, LD.PAIR_CERT_L11, LD.PAIR_CERT_L12, LD.PAIR_NO_ROW
HYP, MEAS = LD.MODE_HYPOTHESIS, LD.MODE_MEASUREMENT
ST, RL = LD.STOP_RULE_STOPPING_TEST, LD.STOP_RULE_READ_LIMIT
CUT = -0.642
VECTORS = Path(__file__).resolve().parent / "range_line_vectors_r4.json"


def walk(mode=HYP, theta=CUT + 0.1, se=0.3, cut_se=0.46, cut=CUT, pair=D, stop=ST, n1=True):
    return LD.range_line(mode, theta, se, cut_se, cut, pair, stop, n1_closed=n1)


class RangeFormula(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((LD.RANGE_K, LD.RANGE_OFFSET_ALLOWANCE, LD.RANGE_GATE_LOGIT), (2.3, 0.715, 0.3))

    def test_formula_theta_pm_2_3_x_sqrt_se_test_sq_plus_0_715_sq(self):
        for theta, se in ((0.95, 0.30), (-0.5, 0.2), (1.2, 0.01), (-2.0, 1.1)):
            r = LD.range_interval(theta, se)
            u_c = math.sqrt(se ** 2 + 0.715 ** 2)
            self.assertAlmostEqual(r["u_c"], u_c, places=12)
            self.assertAlmostEqual(r["low"], theta - 2.3 * u_c, places=12)
            self.assertAlmostEqual(r["high"], theta + 2.3 * u_c, places=12)
            self.assertEqual((r["k"], r["se"], r["u_offset"]), (2.3, "SE_test", 0.715))

    def test_the_spec_example_page_numbers(self):
        r = LD.range_interval(0.95, 0.30)         # worked example: u_c 0.78, interval -0.83 to 2.73
        self.assertEqual((round(r["u_c"], 2), round(r["low"], 2), round(r["high"], 2)), (0.78, -0.83, 2.73))

    def test_no_range_without_a_finite_positive_se_test(self):
        for bad in (None, float("nan"), float("inf"), -0.1, 0.0, True):
            self.assertIsNone(LD.range_interval(0.5, bad), bad)
            self.assertIsNone(LD.range_interval_k2(0.5, bad), bad)
        for bad in (None, float("nan"), float("inf"), True):
            self.assertIsNone(LD.range_interval(bad, 0.3))

    def test_l4d_range_is_k2_on_se_test(self):
        r = LD.range_interval_k2(0.5, 0.3)
        self.assertEqual((r["k"], r["se"], r["label"]), (2, "SE_test", None))
        self.assertAlmostEqual(r["low"], -0.1, places=12)
        self.assertAlmostEqual(r["high"], 1.1, places=12)

    def test_default_label_is_not_yet_calibrated_and_a_label_can_be_passed(self):
        self.assertEqual(LD.range_interval(0.0, 0.3)["label"], "interval (not yet calibrated for this case)")
        self.assertEqual(LD.range_interval(0.0, 0.3, LD.RANGE_LABEL_DEPLOY)["label"], "95% interval (simulation-checked)")

    def test_the_old_widened_se_names_are_gone(self):
        for name in ("WIDENED_LABEL", "widened_se_interval", "Z_WIDENED", "range_label"):
            self.assertFalse(hasattr(LD, name), name)


class OrderedRule(unittest.TestCase):
    def test_label_strings_are_exact(self):
        self.assertEqual(LD.RANGE_LABEL_DEPLOY, "95% interval (simulation-checked)")
        self.assertEqual(LD.RANGE_LABEL_L11, "interval (simulation-checked, about 95%)")
        self.assertEqual(LD.RANGE_LABEL, "interval (not yet calibrated for this case)")
        self.assertEqual(LD.RANGE_LABEL_MEASUREMENT, "Interval (k = 2.3)")
        self.assertEqual(LD.MEASUREMENT_CHECK, "Interval check: NOT YET CALIBRATED for this stopping rule")
        self.assertTrue(LD.L4A_TEXT.startswith("95% interval (simulation-checked). "))
        self.assertTrue(LD.L4B_TEXT.startswith("interval (simulation-checked, about 95%). "))
        self.assertTrue(LD.L4C_HYPOTHESIS_TEXT.startswith("interval (not yet calibrated for this case). "))
        self.assertTrue(LD.L4C_MEASUREMENT_TEXT.startswith("Interval (k = 2.3). "))
        self.assertIn(LD.MEASUREMENT_CHECK, LD.L4C_MEASUREMENT_TEXT)
        self.assertTrue(LD.L4D_TEXT.startswith("The range is theta +/- 2 x the standard error used by the stopping test."))

    def test_deploy_pair_is_l4a_once_n1_is_closed(self):
        for stop in (ST, RL):
            r = walk(pair=D, stop=stop)
            self.assertEqual((r["line"], r["step"], r["label"], r["text"], r["calibrated"]),
                             ("L4a", 4, "95% interval (simulation-checked)", LD.L4A_TEXT, True))

    def test_l11_pair_is_l4b_once_n1_is_closed(self):
        for stop in (ST, RL):
            r = walk(pair=L11, stop=stop)
            self.assertEqual((r["line"], r["step"], r["label"], r["calibrated"]),
                             ("L4b", 4, "interval (simulation-checked, about 95%)", True))

    def test_before_n1_closes_a_step_4_result_is_l4c_in_hypothesis_wording(self):
        self.assertIs(LD.N1_FAR_FROM_CUT_SIM_CONFIRMED, False)
        for pair in (D, L11):
            for r in (walk(pair=pair, n1=False), LD.range_line(HYP, CUT, 0.3, 0.46, CUT, pair, ST)):
                self.assertEqual((r["line"], r["step"], r["label"], r["text"], r["calibrated"]),
                                 ("L4c", 4, "interval (not yet calibrated for this case)", LD.L4C_HYPOTHESIS_TEXT, False))
        for v in (1, "yes", [1]):
            self.assertEqual(walk(n1=v)["line"], "L4c")

    def test_stop_paths_not_covered_are_l4c_not_yet_calibrated(self):
        for stop in ("precision_target", "dollar_limit", "token_limit", "time_limit", "halt", "pool_exhaustion",
                     "failover_to_different_pair", "anything else"):
            for pair in (D, L11):
                r = walk(pair=pair, stop=stop)
                self.assertEqual((r["line"], r["step"], r["label"]), ("L4c", 3, "interval (not yet calibrated for this case)"))
                self.assertIn("not yet calibrated", r["label"])

    def test_measurement_mode_is_l4c_not_yet_calibrated_for_this_stopping_rule(self):
        for pair in (D, L11):
            for stop in (ST, RL, "precision_target", "dollar_limit"):
                for n1 in (True, False):
                    r = walk(mode=MEAS, pair=pair, stop=stop, n1=n1, cut=None, cut_se=None)
                    self.assertEqual((r["line"], r["step"], r["label"], r["text"]), ("L4c", 3, "Interval (k = 2.3)", LD.L4C_MEASUREMENT_TEXT))
                    self.assertIn("NOT YET CALIBRATED for this stopping rule", r["text"])

    def test_l12_and_no_row_pairs_are_l4d_and_any_other_pair_id_too(self):
        for pair in (L12, NOROW, "some_other_pair"):
            for mode in (HYP, MEAS):
                r = walk(mode=mode, pair=pair, stop="dollar_limit")
                self.assertEqual((r["line"], r["step"], r["label"], r["text"]), ("L4d", 2, None, LD.L4D_TEXT))

    def test_step_1_beats_step_2_so_an_unidentified_pair_or_missing_input_is_l4e_even_for_l12(self):
        for kw in ({"theta": None}, {"se": None}, {"cut_se": None}, {"cut": None}, {"pair": None}, {"pair": ""}, {"stop": None},
                   {"stop": ""}, {"stop": "unrecorded"}, {"mode": None}):
            r = walk(pair=L12, **kw) if "pair" not in kw else walk(**kw)
            self.assertEqual((r["line"], r["step"], r["prints"], r["label"], r["text"], r["calibrated"]), ("L4e", 1, False, None, None, False), kw)

    def test_an_unrecorded_mode_is_l4e(self):
        for mode in (None, "", "Hypothesis", "hypothesis-test", 5, float("nan"), [], True):
            r = walk(mode=mode, pair=L12)
            self.assertEqual((r["line"], r["triggers"]), ("L4e", ["mode unrecorded"]), mode)

    def test_each_step_1_trigger_alone_gives_l4e(self):
        cases = {"score not finite": {"theta": float("nan")}, "SE_test not finite": {"se": float("inf")},
                 "cut SE not finite (target set)": {"cut_se": None}, "seated pair not identified": {"pair": None},
                 "cut not finite (hypothesis-test mode)": {"cut": float("-inf")}, "stop path not recorded": {"stop": None},
                 "mode unrecorded": {"mode": None}}
        for name, kw in cases.items():
            self.assertEqual(walk(**kw)["triggers"], [name], name)

    def test_measurement_mode_does_not_need_a_cut_or_a_cut_se(self):
        self.assertEqual(walk(mode=MEAS, cut=None, cut_se=None)["line"], "L4c")

    def test_exactly_one_line_and_l4e_prints_nothing(self):
        r = walk(theta=None)
        self.assertEqual(r["line"], "L4e")
        self.assertIsNone(r["text"])
        self.assertIsNone(r["label"])
        self.assertFalse(r["prints"])
        self.assertTrue(all(walk(**{"pair": p})["prints"] for p in (D, L11, L12)))

    def test_se_test_zero_or_negative_is_l4e_with_an_internal_code_and_never_raises(self):
        for bad in (0.0, 0, -0.2, -1e-12):
            for pair in (D, L11, L12, "no_row"):
                for mode in (HYP, MEAS):
                    r = walk(se=bad, pair=pair, mode=mode)
                    self.assertEqual((r["line"], r["step"], r["prints"]), ("L4e", 1, False))
                    self.assertIn("SE_test not positive", r["triggers"])
                    self.assertEqual(r["internal_codes"], ["SE_TEST_NOT_POSITIVE"])
                    self.assertIsNone(r["text"])
        self.assertEqual(walk(se=0.0, theta=None)["line"], "L4e")
        self.assertEqual(walk(se=float("nan"))["internal_codes"], [])             # not finite is its own trigger
        self.assertEqual(walk()["internal_codes"], [])

    def test_the_gate_takes_a_printed_score_never_a_true_value(self):
        params = list(inspect.signature(LD.range_line).parameters)
        self.assertEqual(params, ["mode", "theta", "se_test", "cut_se", "cut", "pair", "stop_path", "n1_closed", "n_judges"])


class Boundary(unittest.TestCase):
    """An exact 0.3 logit distance is near; tested with nonzero cuts, on unrounded float scores."""

    def test_float_subtraction_misreads_the_boundary_for_cut_minus_1_25(self):
        self.assertGreater(abs(-0.95 - (-1.25)), 0.3)             # 0.30000000000000004: why a plain float test is wrong
        self.assertEqual(walk(theta=-0.95, cut=-1.25)["line"], "L4a")

    def test_exact_0_3_is_near_and_just_above_is_far_for_many_nonzero_cuts(self):
        cuts = [-1.25, 2.7, -0.642, 1.1, 0.7, -2.33, 0.1, 3.3, -0.9, 0.0] + [i / 100 for i in range(-300, 301, 7)]
        for cut in cuts:
            for sign in (1, -1):
                at = cut + sign * 0.3                                   # raw float, may carry noise (2.7 - 0.3 = 2.4000000000000004)
                self.assertEqual(walk(theta=at, cut=cut)["line"], "L4a", (cut, sign, at))
                self.assertEqual(walk(theta=round(at, 6), cut=cut)["line"], "L4a", (cut, sign))
                for extra in (1e-9, 1e-7, 1e-3, 0.01):                  # just above 0.3
                    above = cut + sign * (0.3 + extra)
                    self.assertEqual(walk(theta=above, cut=cut)["line"], "L4c", (cut, sign, extra))
                    self.assertEqual(walk(theta=above, cut=cut)["step"], 3)
                for below in (0.299, 0.2999999, 0.0):
                    self.assertEqual(walk(theta=cut + sign * below, cut=cut)["line"], "L4a", (cut, sign, below))

    def test_distance_rounding_is_stated_and_integers_work(self):
        self.assertEqual(LD.RANGE_GATE_DECIMALS, 9)
        self.assertEqual(LD.gate_distance(-0.95, -1.25), 0.3)
        self.assertEqual(LD.gate_distance(2.4000000000000004, 2.7), 0.3)
        self.assertEqual(LD.gate_distance(1, -2), 3.0)
        self.assertGreater(LD.gate_distance(0.3000001, 0.0), 0.3)
        self.assertEqual(walk(theta=1, cut=1)["line"], "L4a")

    def test_the_example_page_is_far(self):
        r = walk(theta=0.95, cut=CUT)                               # range rule gate: abs(0.95 + 0.642) = 1.592 > 0.3
        self.assertEqual((r["line"], r["step"]), ("L4c", 3))


class Vectors(unittest.TestCase):
    """The reference partition walk (its script is not part of this release), 2,000 rows, run through range_line in both N1 states."""
    PAIRS = {"Deploy": D, "L11": L11, "L12": L12, "no row": NOROW, "pair missing": None}
    MODES = {"hypothesis-test": HYP, "measurement": MEAS, "mode unrecorded": None}

    def args(self, row):
        _, pair, mode, stop, gate, score, se, cut, _trig, _step, _a, _b = row
        theta = None if score == "theta missing" else (CUT + 1.0 if gate.startswith("far") else CUT + 0.1)
        return (self.MODES[mode], theta, None if se == "SE_test missing" else 0.3, None if se == "cut SE missing" else 0.46,
                None if cut == "cut missing" else CUT, self.PAIRS[pair],
                None if stop == "unrecorded" else stop.replace(" ", "_").replace("-", "_"))

    def test_every_row_matches_both_n1_states(self):
        data = json.loads(VECTORS.read_text())
        rows = data["rows"]
        self.assertEqual((len(rows), data["meta"]["source_md_sha256"][:8]), (2000, "4298a018"))
        seen_after, seen_before = {}, {}
        for row in rows:
            a = self.args(row)
            stop = row[3]
            if stop == "stopping test":
                a = a[:6] + (ST,)
            elif stop == "40-read limit":
                a = a[:6] + (RL,)
            after = LD.range_line(*a, n1_closed=True)
            before = LD.range_line(*a, n1_closed=False)
            default = LD.range_line(*a)
            self.assertEqual(after["line"], row[10], row)
            self.assertEqual(before["line"], row[11], row)
            self.assertEqual(default["line"], row[11], row)               # today (N1 open) is the before state
            self.assertEqual(after["step"], int(row[9]), row)
            self.assertEqual("; ".join(after["triggers"]) or "-", row[8], row)
            self.assertEqual(after["triggers"], before["triggers"])
            seen_after[row[10]] = seen_after.get(row[10], 0) + 1
            seen_before[row[11]] = seen_before.get(row[11], 0) + 1
        self.assertEqual(seen_after, {"L4a": 2, "L4b": 2, "L4c": 50, "L4d": 54, "L4e": 1892})
        self.assertEqual(seen_before, {"L4c": 54, "L4d": 54, "L4e": 1892})


class LockUntouched(unittest.TestCase):
    def test_the_mode1_hold_and_the_verdict_lock_are_unchanged(self):
        self.assertIs(LD.HOLD_FIX_LANDED, False)
        cfg = SQ.OneSidedStopConfig.nominal_uncertified(SQ.MODE_FULL, look_every_n_steps=1, look_schedule_source="test",
                                                        min_reads=4, min_distinct_judges=3, max_reads=40)
        self.assertEqual(cfg.buyer_verdict_unlock, {"rho_measured": False, "port_fix": False, "review_passed": False})
        self.assertFalse(cfg.verdict_unlocked)


@unittest.skipIf(CSE is None, "decide_ladder with the public cut file runs in the public tree only")
class DecideLadderRange(unittest.TestCase):
    def test_decide_ladder_range_uses_se_test_not_the_widened_se_and_the_default_label(self):
        import dataclasses

        @dataclasses.dataclass
        class Est:
            theta: object
            se_test: object
            se_widened: object
            finite: bool
        cuts = CSE.load_cut_se()
        stop = SQ.OneSidedStopConfig.nominal_uncertified(SQ.MODE_FULL, look_every_n_steps=1, look_schedule_source="test",
                                                         min_reads=4, min_distinct_judges=3, max_reads=40)
        reads = [LD.OpenRead("j%d" % (i % 3), 2, None, "item%d" % i) for i in range(1, 9)]
        _, rec = LD.decide_ladder((10, 11, 12), cuts, reads, stop, Est(-0.9, 0.2, 0.05, True), 99.0)
        u_c = math.sqrt(0.2 ** 2 + 0.715 ** 2)
        rg = rec["range"]
        self.assertEqual(rg["label"], "interval (not yet calibrated for this case)")
        self.assertAlmostEqual(rg["low"], -0.9 - 2.3 * u_c, places=12)
        self.assertAlmostEqual(rg["high"], -0.9 + 2.3 * u_c, places=12)
        self.assertEqual(rg["se"], "SE_test")
        for row in rec["per_cut"]:
            if row["range"] is not None:
                self.assertEqual(row["range"]["se"], "SE_test")
                self.assertEqual(row["range"]["label"], LD.RANGE_LABEL)


if __name__ == "__main__":
    unittest.main()
