"""Range label additions: the internal range log, page sentence for an unusable score or
SE_test, pair mapping (remapped or deprecated models fall to no_row), stop-path mapping (read limit covered only at max_reads 40),
L4d numbers from range_interval_k2, and the stop fields of the buyer payload. Standard library unittest only."""
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

for _up in Path(__file__).resolve().parents:
    if (_up / "aim" / "deploy" / "ladder.py").is_file():
        TREE = _up
        break
sys.path.insert(0, str(TREE))

from aim.deploy import ladder as LD            # noqa: E402
from aim.deploy import sequential_test as SQ   # noqa: E402

D, L11, L12, NOROW = LD.PAIR_DEPLOY, LD.PAIR_CERT_L11, LD.PAIR_CERT_L12, LD.PAIR_NO_ROW
HYP, MEAS = LD.MODE_HYPOTHESIS, LD.MODE_MEASUREMENT
ST, RL = LD.STOP_RULE_STOPPING_TEST, LD.STOP_RULE_READ_LIMIT
CUT = -0.642
MISTRAL, GLM = "mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash"
# Made-up ids for the cert_l11 and cert_l12 rows: the shipped table has no judge ids for them, so these tests patch the table in memory.
JA, JB, JC = "test-judge-a", "test-judge-b", "test-judge-c"
JB_REMAP, JC_REMAP, JA_ALIAS = "test-judge-b-v2", "test-judge-c-v2", "test-judge-a-alias"


def walk(**kw):
    a = dict(mode=HYP, theta=CUT + 0.1, se=0.3, cut_se=0.46, cut=CUT, pair=D, stop=ST, n1=True)
    a.update(kw)
    return LD.range_line(a["mode"], a["theta"], a["se"], a["cut_se"], a["cut"], a["pair"], a["stop"], n1_closed=a["n1"])


class InternalRangeLog(unittest.TestCase):
    def setUp(self):
        LD.INTERNAL_RANGE_LOG.clear()

    def test_zero_or_negative_se_test_is_l4e_logged_and_never_raised(self):
        for bad in (0.0, 0, -0.2, -1e-12):
            r = walk(se=bad)
            self.assertEqual((r["line"], r["step"], r["triggers"], r["internal_codes"]), ("L4e", 1, ["SE_test not positive"], ["SE_TEST_NOT_POSITIVE"]))
        self.assertEqual([e["code"] for e in LD.INTERNAL_RANGE_LOG], ["SE_TEST_NOT_POSITIVE"] * 4)
        self.assertEqual([e["se_test"] for e in LD.INTERNAL_RANGE_LOG], [0.0, 0, -0.2, -1e-12])

    def test_nothing_is_logged_for_other_results(self):
        for kw in ({}, {"se": float("nan")}, {"pair": L12}, {"theta": None}, {"mode": MEAS}):
            walk(**kw)
        self.assertEqual(LD.INTERNAL_RANGE_LOG, [])

    def test_the_internal_code_is_not_in_any_buyer_text(self):
        for t in (LD.L4A_TEXT, LD.L4B_TEXT, LD.L4C_HYPOTHESIS_TEXT, LD.L4C_MEASUREMENT_TEXT, LD.L4D_TEXT, LD.NO_SCORE_SENTENCE):
            self.assertNotIn("SE_TEST_NOT_POSITIVE", t)
            self.assertNotIn("L4", t)

    def test_page_prints_the_no_score_sentence_in_place_of_score_and_se(self):
        self.assertEqual(LD.NO_SCORE_SENTENCE, "No score could be computed from the reads taken.")
        for theta, se in ((None, 0.3), (float("nan"), 0.3), (0.5, None), (0.5, float("inf")), (0.5, 0.0), (0.5, -0.2), (None, None)):
            self.assertEqual(LD.page_score_fields(theta, se), {"score": None, "se": None, "sentence": LD.NO_SCORE_SENTENCE}, (theta, se))
        self.assertEqual(LD.page_score_fields(0.5, 0.3), {"score": 0.5, "se": 0.3, "sentence": None})
        self.assertEqual(LD.page_score_fields(0.5, 1e-12)["sentence"], None)      # a tiny positive SE_test is usable


class ShippedPairTable(unittest.TestCase):
    def test_the_shipped_table_lists_the_deploy_pair_only(self):
        self.assertEqual(LD.PAIR_JUDGE_SETS, {frozenset((MISTRAL, GLM)): D})
        self.assertEqual(LD.pair_id_from_judges([MISTRAL, GLM]), D)
        self.assertEqual(LD.pair_id_from_judges([MISTRAL, JA]), NOROW)


class PairMapping(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(LD.PAIR_JUDGE_SETS, {frozenset((JA, JB)): L11, frozenset((JC, JA)): L12})
        p.start()
        self.addCleanup(p.stop)

    def test_exact_sets_pick_the_rows_in_any_order(self):
        self.assertEqual(LD.pair_id_from_judges([MISTRAL, GLM]), D)
        self.assertEqual(LD.pair_id_from_judges([GLM, MISTRAL]), D)
        self.assertEqual(LD.pair_id_from_judges((JA, JB)), L11)
        self.assertEqual(LD.pair_id_from_judges([JC, JA]), L12)

    def test_any_other_set_is_no_row_and_l4d(self):
        for ids in ([MISTRAL, JA], [GLM, JB], [JB, JC], [JB_REMAP, JA], [MISTRAL, GLM, JA]):
            self.assertEqual(LD.pair_id_from_judges(ids), NOROW, ids)
            self.assertEqual(walk(pair=LD.pair_id_from_judges(ids))["line"], "L4d", ids)

    def test_remapped_models_fall_to_no_row(self):
        # a judge remapped to a replacement model: the served id is the replacement
        self.assertEqual(LD.pair_id_from_judges([JA, JB_REMAP]), NOROW)
        self.assertEqual(LD.pair_id_from_judges([JA, JC_REMAP]), NOROW)
        # the asked ids are the CERT pair but the served ids differ: a remap
        self.assertEqual(LD.pair_id_from_judges([JA, JB_REMAP], asked_judge_ids=[JA, JB]), NOROW)
        self.assertEqual(LD.pair_id_from_judges([JA, JC_REMAP], asked_judge_ids=[JA, JC]), NOROW)
        self.assertEqual(LD.pair_id_from_judges([MISTRAL, JB], asked_judge_ids=[MISTRAL, GLM]), NOROW)
        # same set, any order, is not a remap
        self.assertEqual(LD.pair_id_from_judges([JB, JA], asked_judge_ids=[JA, JB]), L11)
        for ids in ([JA, JB_REMAP], [JA, JC_REMAP]):
            self.assertEqual(walk(pair=LD.pair_id_from_judges(ids))["line"], "L4d")

    def test_a_deprecated_judge_answered_by_another_model_is_no_row(self):
        # if a deprecated judge is answered by another model the served id differs
        self.assertEqual(LD.pair_id_from_judges([JA_ALIAS, JB], asked_judge_ids=[JA, JB]), NOROW)
        self.assertEqual(LD.pair_id_from_judges([JA_ALIAS, JB]), NOROW)
        self.assertEqual(LD.pair_id_from_judges([JA_ALIAS, JC]), NOROW)

    def test_unidentified_pair_is_none_and_l4e(self):
        for ids in (None, [], "mistral", [MISTRAL, None], [MISTRAL, ""]):
            self.assertIsNone(LD.pair_id_from_judges(ids), ids)
        self.assertEqual(walk(pair=LD.pair_id_from_judges(None))["line"], "L4e")

    def test_three_distinct_judges_are_no_row_even_if_two_form_a_pair(self):
        self.assertEqual(LD.pair_id_from_judges([MISTRAL, GLM, JA]), NOROW)


class OneJudgePanel(unittest.TestCase):
    """One distinct judge served is a panel with no coverage row (L4d), and never L4a or L4b."""

    def test_one_distinct_judge_is_no_row_and_l4d(self):
        for ids in ([MISTRAL], [MISTRAL, MISTRAL], (MISTRAL,)):
            self.assertEqual(LD.pair_id_from_judges(ids), NOROW, ids)
            r = walk(pair=LD.pair_id_from_judges(ids))
            self.assertEqual((r["line"], r["step"], r["label"], r["calibrated"]), ("L4d", 2, None, False))
            self.assertNotIn("95%", r["text"])
        self.assertEqual(LD.range_numbers("L4d", 0.5, 0.3), LD.range_interval_k2(0.5, 0.3))

    def test_a_one_judge_l4d_result_prints_no_coverage_figure(self):
        import re
        r = LD.range_line(HYP, CUT + 0.1, 0.3, 0.46, CUT, NOROW, ST, n1_closed=True, n_judges=1)
        self.assertEqual((r["line"], r["text"]), ("L4d", LD.candidate_text(LD.L4D_ONE_JUDGE_TEXT)))
        self.assertIn("coverage was not simulated for a one-judge panel", r["text"])
        for text in (LD.L4D_ONE_JUDGE_TEXT, LD.L4D_TEXT):
            self.assertNotIn("printed", text)
            self.assertNotIn("simulated coverage", text)
            self.assertIsNone(re.search(r"\d+(\.\d+)?%", text), text)
        # a no-row panel of two or more judges gets the generic text, which does not say it is one judge
        r2 = LD.range_line(HYP, CUT + 0.1, 0.3, 0.46, CUT, L12, ST, n1_closed=True, n_judges=2)
        self.assertEqual(r2["text"], LD.L4D_TEXT)
        self.assertNotIn("one judge", r2["text"])

    def test_no_ids_or_unusable_ids_stay_l4e(self):
        for ids in (None, [], "mistral", [MISTRAL, None], [MISTRAL, ""]):
            self.assertIsNone(LD.pair_id_from_judges(ids), ids)

    def test_a_one_judge_panel_never_gets_l4a_or_l4b_whatever_pair_id_the_caller_passes(self):
        for n1 in (True, False):
            for pair in (D, L11, L12, NOROW):
                one = LD.range_line(HYP, CUT + 0.1, 0.3, 0.46, CUT, pair, ST, n1_closed=n1, n_judges=1)
                self.assertEqual(one["line"], "L4d", (pair, n1))
                self.assertFalse(one["calibrated"])
        self.assertEqual(LD.range_line(HYP, CUT + 0.1, 0.3, 0.46, CUT, L11, ST, n1_closed=True, n_judges=2)["line"], "L4b")
        self.assertEqual(LD.range_line(HYP, CUT + 0.1, 0.3, 0.46, CUT, D, ST, n1_closed=True, n_judges=2)["line"], "L4a")

    def test_an_unusable_n_judges_is_l4e(self):
        for bad in (0, -1, True, "1", 1.0):
            self.assertEqual(LD.range_line(HYP, CUT + 0.1, 0.3, 0.46, CUT, L11, ST, n1_closed=True, n_judges=bad)["line"], "L4e", bad)


class StopPathMapping(unittest.TestCase):
    def test_stopping_test(self):
        self.assertEqual(LD.stop_path_from_engine(SQ.REASON_ONE_SIDED), ST)
        self.assertEqual(SQ.REASON_ONE_SIDED, "ONE_SIDED_BOUNDARY_CROSSED")

    def test_read_cap_is_covered_only_when_max_reads_is_40(self):
        self.assertEqual(SQ.REASON_READ_CAP, "READ_CAP_REACHED")
        self.assertEqual(LD.stop_path_from_engine(SQ.REASON_READ_CAP, 40), RL)
        for other in (20, 30, 41, 80, None, "40", 40.0, True):
            self.assertEqual(LD.stop_path_from_engine(SQ.REASON_READ_CAP, other), "read_limit_other", other)
        self.assertEqual(walk(stop=LD.stop_path_from_engine(SQ.REASON_READ_CAP, 40))["line"], "L4a")
        self.assertEqual(walk(stop=LD.stop_path_from_engine(SQ.REASON_READ_CAP, 20))["line"], "L4c")

    def test_every_other_end_is_not_covered(self):
        cases = {SQ.REASON_SE_BACKSTOP: "se_backstop", "SE_TARGET_MET": "precision_target", SQ.REASON_COST_STOP: "dollar_limit",
                 "COST_STOP_MEASUREMENT": "dollar_limit", "COST_STOP_RUN": "dollar_limit", "COST_STOP_KEY": "dollar_limit",
                 "STOPPED_AT_COST_LIMIT": "dollar_limit", "POOL_EXHAUSTED": "pool_exhaustion", "LANE_UNAVAILABLE": "halt",
                 "ITEMS_EXHAUSTED": "halt", "TRANSPORT_ERROR": "halt", "HOLD_NO_ELIGIBLE_JUDGE": "halt",
                 "BACKSTOP_SE_TEST_INVALID": "halt", "ORDER_PAUSED_ONE_SEAT": "halt", "SOMETHING_NEW": "halt"}
        for reason, want in cases.items():
            got = LD.stop_path_from_engine(reason, 40)
            self.assertEqual(got, want, reason)
            self.assertNotIn(got, LD.SIMULATED_STOP_RULES)
            self.assertEqual(walk(stop=got)["line"], "L4c", reason)

    def test_failover_to_another_pair_takes_priority(self):
        self.assertEqual(LD.stop_path_from_engine(SQ.REASON_ONE_SIDED, 40, failover_to_other_pair=True), "failover_other_pair")
        self.assertEqual(walk(stop="failover_other_pair")["line"], "L4c")

    def test_not_recorded_is_none_and_l4e(self):
        for r in (None, ""):
            self.assertIsNone(LD.stop_path_from_engine(r, 40))
        self.assertEqual(walk(stop=LD.stop_path_from_engine(None))["line"], "L4e")


class L4dNumbers(unittest.TestCase):
    def test_l4d_numbers_come_from_range_interval_k2(self):
        theta, se = 0.5, 0.3
        n = LD.range_numbers("L4d", theta, se)
        self.assertEqual(n, LD.range_interval_k2(theta, se))
        self.assertEqual(n["k"], 2)
        self.assertAlmostEqual(n["low"], theta - 2 * se, places=12)
        self.assertAlmostEqual(n["high"], theta + 2 * se, places=12)
        k23 = LD.range_interval(theta, se)
        self.assertNotAlmostEqual(n["high"] - n["low"], k23["high"] - k23["low"], places=6)

    def test_other_lines(self):
        self.assertEqual(LD.range_numbers("L4c", 0.5, 0.3), LD.range_interval(0.5, 0.3))
        self.assertEqual(LD.range_numbers("L4a", 0.5, 0.3, LD.RANGE_LABEL_DEPLOY)["label"], LD.RANGE_LABEL_DEPLOY)
        self.assertIsNone(LD.range_numbers("L4e", 0.5, 0.3))
        self.assertIsNone(LD.range_numbers("L4d", 0.5, 0.0))


class Change7StopFields(unittest.TestCase):
    RES = dict(usd_used=1.25, tokens_used=900, n_reads=40, n_judges=2, elapsed="3 min")

    def test_field_names(self):
        r = LD.buyer_stop_fields(MEAS, "precision_target", se_test=0.3, se_target=0.35, **self.RES)
        self.assertEqual(tuple(r["fields"]), LD.BUYER_STOP_FIELDS)
        self.assertEqual(LD.BUYER_STOP_FIELDS, ("mode", "target", "stop_reason_sentence", "constraint_name", "constraint_value",
                                                 "amount_used", "usd_used", "tokens_used", "n_reads", "n_judges", "elapsed"))
        self.assertEqual(r["internal"], {"stop_path": "precision_target"})
        self.assertNotIn("stop_path", r["fields"])

    def test_sentences_are_the_format_sentences(self):
        r = LD.buyer_stop_fields(MEAS, "precision_target", se_test=0.3, se_target=0.35, **self.RES)
        self.assertEqual(r["fields"]["stop_reason_sentence"],
                         "Stopped because: the standard error reached the precision target (0.3 at or below 0.35 logit).")
        # dollar_limit in buyer_limits is ignored; our own cost-limit sentence prints, no dollar figure.
        r = LD.buyer_stop_fields(MEAS, "dollar_limit", buyer_limits={"dollar_limit": 2.0}, **self.RES)
        self.assertEqual(r["fields"]["stop_reason_sentence"], "This run stopped at our cost limit after 40 reads by 2 judges.")
        self.assertEqual((r["fields"]["constraint_name"], r["fields"]["constraint_value"], r["fields"]["amount_used"]), (None, None, None))
        r = LD.buyer_stop_fields(MEAS, RL, buyer_limits={"read_limit": 40}, **self.RES)
        self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the read limit was reached (40 of 40 reads).")
        r = LD.buyer_stop_fields(MEAS, "token_limit", buyer_limits={"token_limit": 1000}, **self.RES)
        self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the token budget was reached (900 of 1000 tokens).")
        r = LD.buyer_stop_fields(MEAS, "time_limit", buyer_limits={"time_limit": "10 min"}, **self.RES)
        self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the time limit was reached (3 min of 10 min).")
        for x in (r,):
            self.assertFalse(x["refused"])

    def test_stopping_test_sentence_only_in_hypothesis_mode(self):
        r = LD.buyer_stop_fields(HYP, ST, target="at least L11", **self.RES)
        self.assertEqual((r["refused"], r["fields"]["stop_reason_sentence"], r["fields"]["target"]),
                         (False, "Stopped because: the stopping test reached a decision at the target", "at least L11"))
        self.assertTrue(LD.buyer_stop_fields(MEAS, ST, **self.RES)["refused"])

    def test_target_is_null_in_measurement_mode_and_required_in_hypothesis_mode(self):
        r = LD.buyer_stop_fields(MEAS, RL, target="ignored", buyer_limits={"read_limit": 40}, **self.RES)
        self.assertIsNone(r["fields"]["target"])
        self.assertTrue(LD.buyer_stop_fields(HYP, RL, buyer_limits={"read_limit": 40}, **self.RES)["refused"])
        self.assertTrue(LD.buyer_stop_fields(None, RL, buyer_limits={"read_limit": 40}, **self.RES)["refused"])

    def test_a_limit_the_buyer_did_not_set_is_not_printed_as_a_limit(self):
        # A limit the buyer did not set is not refused; the sentence carries the limit the run had, and
        # Limit set / Used stay empty.
        r = LD.buyer_stop_fields(MEAS, RL, run_limits={"read_limit": 40}, **self.RES)
        self.assertFalse(r["refused"])
        self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the read limit was reached (40 of 40 reads).")
        self.assertEqual((r["fields"]["constraint_name"], r["fields"]["constraint_value"], r["fields"]["amount_used"]), (None, None, None))
        # The precision target is a goal, not a limit, so Limit set stays empty; amount_used is the final SE_test.
        r = LD.buyer_stop_fields(MEAS, "precision_target", se_test=0.3, se_target=0.35, **self.RES)
        self.assertEqual((r["fields"]["constraint_name"], r["fields"]["constraint_value"], r["fields"]["amount_used"]), (None, None, 0.3))

    def test_ends_without_a_buyer_sentence_are_refused(self):
        for p in ("halt", "pool_exhaustion", "failover_other_pair", "se_backstop", None, "", "unrecorded"):
            r = LD.buyer_stop_fields(MEAS, p, **self.RES)
            self.assertTrue(r["refused"], p)
            self.assertIsNone(r["fields"]["stop_reason_sentence"])


if __name__ == "__main__":
    unittest.main()
