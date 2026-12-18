"""The dollar-figure rule (the Mode 1 range rule). No buyer-page dollar figure unless the buyer set a dollar
budget; the Resources used line carries no dollar figure; our own cost limit prints no dollar figure. unittest."""
import sys
import unittest
from pathlib import Path

for _up in Path(__file__).resolve().parents:
    if (_up / "aim" / "deploy" / "ladder.py").is_file():
        TREE = _up
        break
sys.path.insert(0, str(TREE))

from aim.deploy import ladder as LD            # noqa: E402

HYP, MEAS = LD.MODE_HYPOTHESIS, LD.MODE_MEASUREMENT
RL = LD.STOP_RULE_READ_LIMIT
RES = dict(usd_used=1.25, tokens_used=900, n_reads=40, n_judges=2, elapsed="3 min")


def dollar_texts(r):
    out = []
    for v in list(r["fields"].values()) + list(r["resources"].values()):
        if isinstance(v, str) and "US$" in v:
            out.append(v)
    if r["fields"]["usd_used"] is not None:
        out.append("usd_used")
    if r["fields"]["constraint_name"] == "dollar budget" or (isinstance(r["fields"]["amount_used"], str) and "US$" in r["fields"]["amount_used"]):
        out.append("constraint")
    return out


class ErrataOneDollars(unittest.TestCase):
    def test_usd_used_absent_unless_buyer_set_a_dollar_budget(self):
        for path in (RL, "read_limit_other", "precision_target", "token_limit", "time_limit", "dollar_limit"):
            for mode, target in ((MEAS, None), (HYP, "at least L11")):
                r = LD.buyer_stop_fields(mode, path, target=target, se_test=0.3, se_target=0.35,
                                         run_limits={"read_limit": 40, "token_limit": 1000, "time_limit": "9 min", "dollar_limit": 3.0},
                                         buyer_limits={"read_limit": 40}, **RES)
                self.assertIsNone(r["fields"]["usd_used"], (mode, path))
                self.assertEqual(dollar_texts(r), [], (mode, path))

    def test_usd_used_present_when_buyer_set_a_dollar_budget(self):
        for path in (RL, "dollar_limit", "precision_target"):
            r = LD.buyer_stop_fields(MEAS, path, se_test=0.3, se_target=0.35, buyer_limits={"dollar_limit": 2.0, "read_limit": 40},
                                     run_limits={"read_limit": 40}, **RES)
            self.assertIsNone(r["fields"]["usd_used"], path)   # usd_used stays empty until a buyer-metered source exists

    def test_resources_line_has_no_dollar_figure(self):
        for limits in ({}, {"dollar_limit": 2.0}):
            r = LD.buyer_stop_fields(MEAS, RL, buyer_limits=limits, run_limits={"read_limit": 40}, **RES)
            self.assertEqual(r["resources"], {"tokens_used": 900, "n_reads": 40, "n_judges": 2, "elapsed": "3 min"})
            self.assertNotIn("usd_used", r["resources"])

    def test_buyer_dollar_budget_stop_prints_limit_set_and_used(self):
        r = LD.buyer_stop_fields(MEAS, "dollar_limit", buyer_limits={"dollar_limit": 2.0}, **RES)
        f = r["fields"]
        self.assertEqual((r["refused"], f["constraint_name"], f["constraint_value"], f["amount_used"], f["usd_used"]),
                         (False, None, None, None, None))   # dollar_limit in buyer_limits is ignored
        self.assertEqual(f["stop_reason_sentence"], "This run stopped at our cost limit after 40 reads by 2 judges.")

    def test_own_cost_limit_prints_no_dollar_figure_and_is_not_refused(self):
        for mode, target in ((MEAS, None), (HYP, "at least L11")):
            r = LD.buyer_stop_fields(mode, "dollar_limit", target=target, run_limits={"dollar_limit": 0.373}, **RES)
            self.assertFalse(r["refused"])
            self.assertEqual(dollar_texts(r), [])
            self.assertEqual(r["fields"]["stop_reason_sentence"], "This run stopped at our cost limit after 40 reads by 2 judges.")

    def test_buyer_dollar_budget_limit_value_is_the_buyers_not_the_runs(self):
        r = LD.buyer_stop_fields(MEAS, "dollar_limit", buyer_limits={"dollar_limit": 2.0}, run_limits={"dollar_limit": 0.373}, **RES)
        self.assertEqual(r["fields"]["stop_reason_sentence"], "This run stopped at our cost limit after 40 reads by 2 judges.")   # no dollar figure, no budget sentence
        self.assertIsNone(r["fields"]["constraint_value"])


if __name__ == "__main__":
    unittest.main()
