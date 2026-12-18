"""Range label additions: our own cost-limit sentence (STOP_SENTENCE_OWN_COST_LIMIT), one limit value for the sentence and
Limit set, Mapping imported, usd_used empty, dollar_limit kept out of buyer_limits, no read of spent_usd or internal_cost_usd."""
import ast
import sys
import typing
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
COST = "This run stopped at our cost limit after 40 reads by 2 judges."
LADDER = TREE / "aim" / "deploy" / "ladder.py"


def trio(r):
    f = r["fields"]
    return (f["constraint_name"], f["constraint_value"], f["amount_used"])


class OwnCostLimit(unittest.TestCase):
    def test_sentence_is_the_own_cost_limit_sentence_word_for_word(self):
        self.assertEqual(LD.STOP_SENTENCE_OWN_COST_LIMIT, "This run stopped at our cost limit after <N_READS> reads by <N_JUDGES> judges.")
        for mode, target in ((MEAS, None), (HYP, "at least L11")):
            for limits in ({}, {"dollar_limit": 2.0}):
                r = LD.buyer_stop_fields(mode, "dollar_limit", target=target, buyer_limits=limits, run_limits={"dollar_limit": 0.373}, **RES)
                self.assertFalse(r["refused"])
                self.assertEqual(r["fields"]["stop_reason_sentence"], COST)
                self.assertEqual(trio(r), (None, None, None))
                self.assertIsNone(r["fields"]["usd_used"])
                self.assertNotIn("dollar budget", r["fields"]["stop_reason_sentence"])
                self.assertNotIn("US$", r["fields"]["stop_reason_sentence"])
                self.assertNotIn("sentence_open", r)

    def test_refused_if_reads_or_judges_missing(self):
        for missing in ("n_reads", "n_judges"):
            kw = dict(RES)
            kw[missing] = None
            r = LD.buyer_stop_fields(MEAS, "dollar_limit", **kw)
            self.assertTrue(r["refused"], missing)
            self.assertIsNone(r["fields"]["stop_reason_sentence"])

    def test_other_counts_are_filled(self):
        r = LD.buyer_stop_fields(MEAS, "dollar_limit", **dict(RES, n_reads=17, n_judges=3))
        self.assertEqual(r["fields"]["stop_reason_sentence"], "This run stopped at our cost limit after 17 reads by 3 judges.")


class SameLimitValue(unittest.TestCase):
    def test_buyer_set_limit_uses_the_buyer_value_in_sentence_and_limit_set(self):
        # A buyer-set limit fills both the sentence and Limit set: never "1200 of 4000" with Limit set 5000 when run_limits holds 4000 and buyer_limits 5000.
        r = LD.buyer_stop_fields(MEAS, "token_limit", buyer_limits={"token_limit": 5000}, run_limits={"token_limit": 4000},
                                 **dict(RES, tokens_used=1200))
        self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the token budget was reached (1200 of 5000 tokens).")
        self.assertEqual(r["fields"]["constraint_value"], 5000)
        r = LD.buyer_stop_fields(MEAS, RL, buyer_limits={"read_limit": 40}, run_limits={"read_limit": 30}, **RES)
        self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the read limit was reached (40 of 40 reads).")
        self.assertEqual(r["fields"]["constraint_value"], 40)
        r = LD.buyer_stop_fields(MEAS, "time_limit", buyer_limits={"time_limit": "10 min"}, run_limits={"time_limit": "8 min"}, **RES)
        self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the time limit was reached (3 min of 10 min).")
        self.assertEqual(r["fields"]["constraint_value"], "10 min")

    def test_limit_not_set_by_buyer_still_uses_the_run_value(self):
        r = LD.buyer_stop_fields(MEAS, "token_limit", run_limits={"token_limit": 4000}, **dict(RES, tokens_used=1200))
        self.assertEqual(r["fields"]["stop_reason_sentence"], "Stopped because: the token budget was reached (1200 of 4000 tokens).")
        self.assertEqual(trio(r), (None, None, None))


class MappingImported(unittest.TestCase):
    def test_mapping_is_imported_and_annotation_resolves(self):
        self.assertIs(LD.Mapping, typing.Mapping)
        hints = typing.get_type_hints(LD.buyer_stop_fields)
        self.assertIn("buyer_limits", hints)


class NoCostReads(unittest.TestCase):
    BANNED = ("spent_usd", "internal_cost_usd", "spent_by_kind", "cost_by_kind_usd")

    def names(self, path):
        tree = ast.parse(path.read_text())
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                found.add(node.id)
            elif isinstance(node, ast.Attribute):
                found.add(node.attr)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in self.BANNED:
                found.add(node.value)
        return found

    def test_ladder_never_reads_spent_usd_or_internal_cost_usd(self):
        self.assertEqual(self.names(LADDER) & set(self.BANNED), set())

    def test_usd_used_argument_is_never_read(self):
        tree = ast.parse(LADDER.read_text())
        fn = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "buyer_stop_fields"][0]
        loads = [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == "usd_used" and isinstance(n.ctx, ast.Load)]
        self.assertEqual(loads, [])
        for path in (RL, "dollar_limit", "precision_target"):
            r = LD.buyer_stop_fields(MEAS, path, se_test=0.3, se_target=0.35, buyer_limits={"dollar_limit": 9.0, "read_limit": 40},
                                     run_limits={"read_limit": 40}, **dict(RES, usd_used=123.456))
            self.assertIsNone(r["fields"]["usd_used"], path)


class DollarLimitOutOfBuyerLimits(unittest.TestCase):
    def test_dollar_limit_in_buyer_limits_changes_nothing(self):
        for path in (RL, "read_limit_other", "precision_target", "token_limit", "time_limit", "dollar_limit", LD.STOP_RULE_STOPPING_TEST):
            for mode, target in ((MEAS, None), (HYP, "at least L11")):
                base = dict(se_test=0.3, se_target=0.35, run_limits={"read_limit": 40, "token_limit": 1000, "time_limit": "9 min"}, **RES)
                a = LD.buyer_stop_fields(mode, path, target=target, buyer_limits={"read_limit": 40}, **base)
                b = LD.buyer_stop_fields(mode, path, target=target, buyer_limits={"read_limit": 40, "dollar_limit": 2.0}, **base)
                self.assertEqual(a, b, (mode, path))
                self.assertNotEqual(b["fields"]["constraint_name"], "dollar budget")


if __name__ == "__main__":
    unittest.main()
