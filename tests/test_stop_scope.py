"""A one-judge stop is inside XLNC's simulation study only when it was made by the stopping test after at least 4 scored reads
or at the 40-read cap (the study scope, ladder.STOP_STUDY_REASONS). Any other stop reason is outside it. Standard library unittest only;
no network, no keys. Run from the tree root: python3 -B -m unittest discover -s tests
"""
import dataclasses
import sys
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import cut_se as CSE            # noqa: E402
from aim.deploy import ladder as LD             # noqa: E402
from aim.deploy import sequential_test as SQ    # noqa: E402

M, G = "mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash"
CUTS = CSE.load_cut_se()
MARK = ""      # ONE_JUDGE_WORDING_APPROVED is True, so the run output carries no CANDIDATE marker
IN_SCOPE_STATUS, OUT_STATUS = "IN_SIMULATION_STUDY_SCOPE", "UNCERTIFIED_ONE_JUDGE_STOP"


@dataclasses.dataclass
class Est:
    theta: object
    se_test: object
    se_widened: object
    finite: bool


def clears(k):
    return float(CUTS.lower(k)) + 2.55 * (0.2 ** 2 + float(CUTS.se(k)) ** 2) ** 0.5


def run(level, theta, judges, items=40, scored=True):
    stop = LD.open_pack_stop_config(SQ.MODE_FULL)
    n = {"i": 0}

    def nxt(lv, reads):
        n["i"] += 1
        return "item%d" % n["i"] if n["i"] <= items else None

    def read_one(item):
        j = judges[int(item[4:]) % len(judges)]
        return LD.OpenRead(j, 2, None, item) if scored else LD.OpenRead(j, None, "NS", item)
    with mock.patch.object(LD, "HOLD_FIX_LANDED", True):
        return LD.run_between((10, 11, 12), CUTS, stop, level=level, next_item=nxt, read_one=read_one,
                              estimator=lambda lv, reads: Est(theta, 0.2, 0.3, True))


def mistral_reads(n):
    return [LD.OpenRead(M, 2, None, "item%d" % k) for k in range(1, n + 1)]


class StopScopeByReason(unittest.TestCase):

    def mid(self, level):
        return (clears(level) + clears(level + 1)) / 2

    def assert_out(self, out, reason, ctx):
        self.assertEqual(out["decision"]["reason"], reason, ctx)
        self.assertEqual(out["stop_status"], OUT_STATUS, ctx)
        self.assertEqual(out["stop_sentence"], MARK + LD.ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE, ctx)
        self.assertEqual(out["decision"]["label"], "BOUNDARY_SOURCE_DIGEST_ONE_JUDGE", ctx)
        self.assertEqual(out["decision"]["status"], "SEE_STOP_STATUS", ctx)

    def test_the_constants(self):
        self.assertEqual(LD.STOP_STUDY_MIN_READS, 4)
        self.assertEqual(LD.STOP_STUDY_REASONS, (SQ.REASON_ONE_SIDED, SQ.REASON_READ_CAP))
        self.assertEqual((SQ.REASON_ONE_SIDED, SQ.REASON_READ_CAP), ("ONE_SIDED_BOUNDARY_CROSSED", "READ_CAP_REACHED"))
        self.assertEqual(LD.ITEMS_EXHAUSTED, "ITEMS_EXHAUSTED")

    def test_items_exhausted_at_3_reads_is_out_of_scope(self):
        for level in (10, 11):
            out = run(level, float(CUTS.lower(10)), [M], items=3)
            self.assertEqual(out["reads"], 3)
            self.assert_out(out, LD.ITEMS_EXHAUSTED, level)

    def test_items_exhausted_at_4_or_more_reads_is_out_of_scope_too(self):
        for items in (4, 10, 39):
            out = run(10, float(CUTS.lower(10)), [M], items=items)
            self.assertEqual(out["reads"], items)
            self.assert_out(out, LD.ITEMS_EXHAUSTED, items)

    def test_a_cost_stop_is_out_of_scope(self):
        full = LD.open_pack_stop_config(SQ.MODE_FULL)
        d = SQ.decide(0.0, 0.2, 0.0, 4, 1, full, level=10, cost_stop_reached=True)
        self.assertEqual(d.reason, SQ.REASON_COST_STOP)
        reads = mistral_reads(6)
        self.assertFalse(LD.stop_in_study_scope(reads, 10, SQ.MODE_FULL, reason=d.reason))
        self.assertEqual(LD.one_judge_stop_sentence(reads, 10, SQ.MODE_FULL, reason=d.reason), MARK + LD.ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE)
        # the same reads with a stopping-test reason are in scope: only the reason differs
        self.assertTrue(LD.stop_in_study_scope(reads, 10, SQ.MODE_FULL, reason=SQ.REASON_ONE_SIDED))

    def test_an_se_backstop_stop_is_out_of_scope(self):
        full = LD.open_pack_stop_config(SQ.MODE_FULL)
        d = SQ.decide(0.0, 0.2, 0.0, 4, 1, full, level=10)
        self.assertEqual(d.reason, SQ.REASON_SE_BACKSTOP)
        reads = mistral_reads(6)
        self.assertFalse(LD.stop_in_study_scope(reads, 10, SQ.MODE_FULL, reason=d.reason))
        self.assertEqual(LD.one_judge_stop_sentence(reads, 10, SQ.MODE_FULL, reason=d.reason), MARK + LD.ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE)
        self.assertTrue(LD.stop_in_study_scope(reads, 10, SQ.MODE_FULL, reason=SQ.REASON_READ_CAP))

    def test_engine_halts_and_no_reason_are_out_of_scope(self):
        reads = mistral_reads(6)
        for halt in LD._ENGINE_HALTS:
            self.assertFalse(LD.stop_in_study_scope(reads, 10, SQ.MODE_FULL, reason=halt), halt)
        for reason in (None, "", SQ.REASON_NOT_A_LOOK, "SOMETHING_ELSE"):
            self.assertFalse(LD.stop_in_study_scope(reads, 10, SQ.MODE_FULL, reason=reason), reason)
        self.assertFalse(LD.stop_in_study_scope(reads, 10, SQ.MODE_FULL))      # no reason given: closed

    def test_a_boundary_crossed_at_4_or_more_reads_is_in_scope(self):
        for level in (10, 11):
            out = run(level, self.mid(level), [M])
            self.assertEqual(out["decision"]["reason"], SQ.REASON_ONE_SIDED, level)
            self.assertGreaterEqual(out["reads"], 4, level)
            self.assertLess(out["reads"], 40, level)
            self.assertEqual(out["stop_status"], IN_SCOPE_STATUS, level)
            self.assertEqual(out["stop_sentence"], MARK + LD.ONE_JUDGE_STOP_SENTENCE_IN_SCOPE, level)
            self.assertEqual(out["decision"]["status"], "SEE_STOP_STATUS", level)

    def test_a_boundary_crossed_under_4_reads_is_out_of_scope_and_not_reachable_in_the_shipped_config(self):
        full = LD.open_pack_stop_config(SQ.MODE_FULL)
        self.assertEqual(full.min_reads, 4)
        for n in (1, 2, 3):
            d = SQ.decide(10.0, 0.2, 0.0, n, 1, full, level=10)
            self.assertEqual(d.outcome, SQ.CONTINUE, n)       # no look is made under min_reads: no boundary stop is reachable
            self.assertFalse(LD.stop_in_study_scope(mistral_reads(n), 10, SQ.MODE_FULL, reason=SQ.REASON_ONE_SIDED), n)
        self.assertTrue(LD.stop_in_study_scope(mistral_reads(4), 10, SQ.MODE_FULL, reason=SQ.REASON_ONE_SIDED))

    def test_a_read_cap_stop_is_in_scope(self):
        for level in (10, 11):
            out = run(level, float(CUTS.lower(10)), [M])
            self.assertEqual(out["decision"]["reason"], SQ.REASON_READ_CAP, level)
            self.assertEqual(out["reads"], 40, level)
            self.assertEqual(out["stop_status"], IN_SCOPE_STATUS, level)
            self.assertEqual(out["stop_sentence"], MARK + LD.ONE_JUDGE_STOP_SENTENCE_IN_SCOPE, level)

    def test_the_other_scope_conditions_still_apply_to_a_stopping_test_stop(self):
        reads = mistral_reads(6)
        for level, mode, ok in ((10, "full", True), (11, "full", True), (12, "full", False), (10, "fast", False)):
            self.assertIs(LD.stop_in_study_scope(reads, level, mode, reason=SQ.REASON_ONE_SIDED), ok, (level, mode))
        self.assertFalse(LD.stop_in_study_scope(reads, 10, "full", shipped_full=False, reason=SQ.REASON_ONE_SIDED))
        self.assertFalse(LD.stop_in_study_scope([LD.OpenRead(G, 2, None, "item%d" % k) for k in range(1, 7)], 10, "full", reason=SQ.REASON_ONE_SIDED))
        out = run(10, self.mid(10), [G])
        self.assertEqual(out["stop_status"], OUT_STATUS)

    def test_the_readme_lines_148_and_149_carry_the_final_text_with_no_candidate_prefix(self):
        # anchored on the bullet text, not on line indexes
        readme = (TREE / "README.md").read_text(encoding="utf-8").splitlines()
        starts = [i for i, l in enumerate(readme) if l.startswith("- Stop settings")]
        self.assertEqual(len(starts), 1)
        i = starts[0]
        stop = readme[i]
        self.assertTrue(stop.startswith("- Stop settings. This open pack ships its own stop config"))
        self.assertIn("with the 95% one-sided stopping test, for a judge-by-text share of read variance of 0.5 or lower.", stop)
        self.assertIn("That share has not been measured, and the study assumed no bias in the estimate. The study checked stops made by the stopping test "
                      "after at least 4 reads, and stops at the 40-read cap. A stop for any other reason, such as running out of items or reaching the "
                      "cost stop, is outside that scope. A stop inside that scope carries the status IN_SIMULATION_STUDY_SCOPE.", stop)
        self.assertNotIn("in the Full setting", stop)
        self.assertTrue(readme[i + 1].startswith("- Judge counts covered by the simulation study."))
        self.assertIn("It used the 95% one-sided stopping test, a share of read variance", readme[i + 1])
        self.assertNotIn("Full stopping setting", readme[i + 1])
        self.assertIs(LD.ONE_JUDGE_WORDING_APPROVED, True)


if __name__ == "__main__":
    unittest.main()
