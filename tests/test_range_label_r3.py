"""Range label additions: limits the buyer did not set in buyer_stop_fields, fewer than two distinct
served judge ids is L4e at step 1, max_reads typing, amount_used decisions, the number-format hook. Standard library unittest."""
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

HYP, MEAS = LD.MODE_HYPOTHESIS, LD.MODE_MEASUREMENT
ST, RL = LD.STOP_RULE_STOPPING_TEST, LD.STOP_RULE_READ_LIMIT
MISTRAL, GLM = "mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash"
RES = dict(usd_used=1.25, tokens_used=900, n_reads=40, n_judges=2, elapsed="3 min")
EMPTY = (None, None, None)


def trio(r):
    f = r["fields"]
    return (f["constraint_name"], f["constraint_value"], f["amount_used"])


class LimitNotSetByBuyer(unittest.TestCase):
    def test_measurement_dollar_limit_not_set_by_buyer_is_served(self):
        # Dollar rule: our own cost limit ended the run: served, not refused, and no dollar figure; the sentence stays open.
        r = LD.buyer_stop_fields(MEAS, "dollar_limit", run_limits={"dollar_limit": 2.0}, **RES)
        self.assertFalse(r["refused"])
        self.assertEqual(r["fields"]["stop_reason_sentence"], "This run stopped at our cost limit after 40 reads by 2 judges.")   # our own cost-limit sentence
        self.assertIsNone(r["fields"]["usd_used"])
        self.assertEqual(trio(r), EMPTY)

    def test_read_limit_40_not_set_by_buyer_is_served(self):
        for path in (RL, "read_limit_other"):
            r = LD.buyer_stop_fields(MEAS, path, run_limits={"read_limit": 40}, **RES)
            self.assertFalse(r["refused"], path)
            self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the read limit was reached (40 of 40 reads).")
            self.assertEqual(trio(r), EMPTY)

    def test_token_and_time_limits_not_set_by_buyer_are_served(self):
        r = LD.buyer_stop_fields(MEAS, "token_limit", run_limits={"token_limit": 1000}, **RES)
        self.assertEqual((r["refused"], r["fields"]["stop_reason_sentence"], trio(r)),
                         (False, "Stopped because: the token budget was reached (900 of 1000 tokens).", EMPTY))
        r = LD.buyer_stop_fields(MEAS, "time_limit", run_limits={"time_limit": "10 min"}, **RES)
        self.assertEqual((r["refused"], r["fields"]["stop_reason_sentence"], trio(r)),
                         (False, "Stopped because: the time limit was reached (3 min of 10 min).", EMPTY))

    def test_hypothesis_mode_limit_not_set_by_buyer_is_served(self):
        r = LD.buyer_stop_fields(HYP, "dollar_limit", target="at least L11", run_limits={"dollar_limit": 2.0}, **RES)
        self.assertFalse(r["refused"])
        self.assertEqual(r["fields"]["stop_reason_sentence"], "This run stopped at our cost limit after 40 reads by 2 judges.")   # our own cost-limit sentence
        self.assertIsNone(r["fields"]["usd_used"])
        self.assertEqual(trio(r), EMPTY)

    def test_limit_set_by_buyer_prints_limit_set_and_used(self):
        r = LD.buyer_stop_fields(MEAS, "dollar_limit", buyer_limits={"dollar_limit": 2.0}, **RES)
        self.assertEqual((r["refused"], trio(r)), (False, (None, None, None)))   # dollar_limit in buyer_limits is ignored
        r = LD.buyer_stop_fields(MEAS, RL, buyer_limits={"read_limit": 40}, run_limits={"read_limit": 40}, **RES)
        self.assertEqual((r["refused"], trio(r)), (False, ("read limit", 40, 40)))
        r = LD.buyer_stop_fields(MEAS, "token_limit", buyer_limits={"token_limit": 1000}, **RES)
        self.assertEqual(trio(r), ("token budget", 1000, 900))
        r = LD.buyer_stop_fields(MEAS, "time_limit", buyer_limits={"time_limit": "10 min"}, **RES)
        self.assertEqual(trio(r), ("time limit", "10 min", "3 min"))

    def test_the_sentence_uses_the_limit_the_run_had(self):
        r = LD.buyer_stop_fields(MEAS, RL, buyer_limits={"dollar_limit": 5.0}, run_limits={"read_limit": 40}, **RES)
        self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the read limit was reached (40 of 40 reads).")
        self.assertEqual(trio(r), EMPTY)          # the buyer set a dollar budget, not the read limit

    def test_refused_only_when_the_limit_value_is_unknown(self):
        for path in (RL, "read_limit_other", "token_limit", "time_limit"):   # dollar_limit without a buyer budget: see the dollar-rule tests
            for kw in ({}, {"run_limits": {}}, {"run_limits": {"read_limit": None}}):
                r = LD.buyer_stop_fields(MEAS, path, **kw, **RES)
                self.assertTrue(r["refused"], (path, kw))
                self.assertIsNone(r["fields"]["stop_reason_sentence"])
        r = LD.buyer_stop_fields(MEAS, RL, run_limits={"read_limit": 40}, **dict(RES, n_reads=None))
        self.assertTrue(r["refused"])             # the amount used is missing: the sentence cannot be filled

    def test_ends_without_a_sentence_stay_refused(self):
        for p in ("halt", "pool_exhaustion", "failover_other_pair", "se_backstop"):
            self.assertTrue(LD.buyer_stop_fields(MEAS, p, run_limits={"read_limit": 40, "dollar_limit": 2}, **RES)["refused"], p)


class AmountUsed(unittest.TestCase):
    def test_precision_target_amount_used_is_final_se_test_and_limit_set_empty(self):
        r = LD.buyer_stop_fields(MEAS, "precision_target", se_test=0.3, se_target=0.35, buyer_limits={"read_limit": 40}, **RES)
        f = r["fields"]
        self.assertEqual((r["refused"], f["amount_used"], f["constraint_name"], f["constraint_value"]), (False, 0.3, None, None))

    def test_stopping_test_amount_used_is_empty(self):
        r = LD.buyer_stop_fields(HYP, ST, target="at least L11", buyer_limits={"read_limit": 40}, **RES)
        self.assertEqual((r["refused"], trio(r)), (False, EMPTY))

    def test_constraint_names_are_the_format_words(self):
        got = []
        for path, key, val in (("token_limit", "token_limit", 1000), (RL, "read_limit", 40),
                               ("time_limit", "time_limit", "10 min")):
            got.append(LD.buyer_stop_fields(MEAS, path, buyer_limits={key: val}, **RES)["fields"]["constraint_name"])
        self.assertEqual(got, ["token budget", "read limit", "time limit"])   # no dollar budget until a buyer-metered source exists


class Decisions(unittest.TestCase):
    def test_no_ids_or_unusable_ids_is_l4e_at_step_1(self):
        # exactly one distinct judge served is no longer here: it is no_row, L4d (see test_range_label_r2.OneJudgePanel)
        for ids in (None, [], "mistral", [MISTRAL, None], [MISTRAL, ""]):
            pid = LD.pair_id_from_judges(ids)
            self.assertIsNone(pid, ids)
            r = LD.range_line(HYP, -0.5, 0.3, 0.46, -0.642, pid, ST, n1_closed=True)
            self.assertEqual((r["line"], r["step"], r["triggers"]), ("L4e", 1, ["seated pair not identified"]), ids)

    def test_only_plain_int_40_is_covered(self):
        self.assertEqual(LD.stop_path_from_engine(SQ.REASON_READ_CAP, 40), RL)
        for other in ("40", 40.0, True, False, None, 20, 30, 41, 80, 40.0000001):
            self.assertEqual(LD.stop_path_from_engine(SQ.REASON_READ_CAP, other), "read_limit_other", other)
            self.assertEqual(LD.range_line(HYP, -0.542, 0.3, 0.46, -0.642, LD.PAIR_DEPLOY,
                                           LD.stop_path_from_engine(SQ.REASON_READ_CAP, other), n1_closed=True)["line"], "L4c", other)

    def test_number_format_hook_exists_and_changes_nothing(self):
        for kind in ("dollar", "count", "se", "elapsed", "other"):
            self.assertEqual(LD.format_stop_value(kind, 4.87312), 4.87312)
        r = LD.buyer_stop_fields(MEAS, "token_limit", buyer_limits={"token_limit": 5000}, **dict(RES, tokens_used=4873.5))
        self.assertIn("4873.5 of 5000", r["fields"]["stop_reason_sentence"])   # as given: formatting is a serializer item


if __name__ == "__main__":
    unittest.main()
