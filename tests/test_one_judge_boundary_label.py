"""A result read from fewer than two distinct judges never carries the CERTIFIED_BOUNDARY label. Standard library unittest only;
no network, no keys. Run from the tree root: python3 -B -m unittest discover -s tests

In sequential_test.py the word "certified" in CERTIFIED_BOUNDARY means only that the boundary source is a certificate digest (the two-judge
boundary table). A one-judge L10 or L11 stop in the open pack printed it next to stop_status IN_SIMULATION_STUDY_SCOPE or
UNCERTIFIED_ONE_JUDGE_STOP. Such a result now carries BOUNDARY_SOURCE_DIGEST_ONE_JUDGE, and, since a later change, the decision status SEE_STOP_STATUS.
A result read from two or more distinct judges is unchanged.
"""
import dataclasses
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import cut_se as CSE            # noqa: E402
from aim.deploy import ladder as LD             # noqa: E402
from aim.deploy import sequential_test as SQ    # noqa: E402

M, G, D17 = "mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash", "deepseek-v4-1-flash-1017"
CUTS = CSE.load_cut_se()
OLD = "CERTIFIED_BOUNDARY"
NEW = "BOUNDARY_SOURCE_DIGEST_ONE_JUDGE"


@dataclasses.dataclass
class Est:
    theta: object
    se_test: object
    se_widened: object
    finite: bool


def clears(k):
    return float(CUTS.lower(k)) + 2.55 * (0.2 ** 2 + float(CUTS.se(k)) ** 2) ** 0.5


def run(level, theta, judges, stop="shipped", items=40, scored=True):
    if stop == "shipped":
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


def labels(out):
    got = [out["decision"]["label"]]
    for row in (out["ladder"] or {}).get("per_level", []):
        got.append(row["label"])
    return got


def thetas(level):
    mid = (clears(level) + clears(level + 1)) / 2
    return (("claim", mid), ("below the boundary", float(CUTS.lower(10)) - 3.0), ("at the cut, read cap", float(CUTS.lower(10))))


class OneJudgeResultsNeverCarryTheCertifiedBoundaryLabel(unittest.TestCase):

    def assert_one_judge_labels(self, out, ctx):
        self.assertNotIn(OLD, json.dumps(out, default=repr), ctx)
        self.assertNotEqual(out["decision"]["status"], "CERTIFIED", ctx)
        self.assertEqual(out["decision"]["status"], SQ.STATUS_SEE_STOP_STATUS, ctx)
        self.assertEqual(out["decision"]["label"], NEW, ctx)
        for lab in labels(out):
            self.assertIn(lab, (NEW, SQ.LABEL_UNCERTIFIED_LEVEL), ctx)

    def test_a_one_judge_in_scope_result(self):
        for level in (10, 11):
            for name, theta in thetas(level):
                for judges in ([M], [M, M]):
                    out = run(level, theta, judges)
                    self.assertEqual(out["stop_status"], LD.ONE_JUDGE_STOP_STATUS_IN_SCOPE, (level, name))
                    self.assert_one_judge_labels(out, (level, name, judges))

    def test_a_one_judge_uncertified_result(self):
        for level in (10, 11):
            for name, theta in thetas(level):
                for judges in ([G], [D17]):
                    out = run(level, theta, judges)
                    self.assertEqual(out["stop_status"], LD.ONE_JUDGE_STOP_STATUS, (level, name, judges))
                    self.assert_one_judge_labels(out, (level, name, judges))
                out = run(level, theta, [M], stop=LD.open_pack_stop_config(SQ.MODE_FAST))
                self.assertEqual(out["stop_status"], LD.ONE_JUDGE_STOP_STATUS, (level, name, "fast"))
                self.assert_one_judge_labels(out, (level, name, "fast"))

    def test_a_run_with_no_scored_read(self):
        for level in (10, 11):
            out = run(level, clears(level), [M], scored=False)
            self.assertEqual(out["stop_status"], LD.ONE_JUDGE_STOP_STATUS, level)
            self.assert_one_judge_labels(out, (level, "no scored read"))

    def test_a_one_judge_run_that_runs_out_of_items(self):
        out = run(11, float(CUTS.lower(10)), [M], items=3)
        self.assertEqual(out["decision"]["reason"], LD.ITEMS_EXHAUSTED)
        self.assert_one_judge_labels(out, "items exhausted")

    def test_the_readme_names_the_in_scope_status_with_no_candidate_prefix(self):
        self.assertIs(LD.ONE_JUDGE_WORDING_APPROVED, True)
        readme = (TREE / "README.md").read_text(encoding="utf-8")
        i = readme.index("- Stop settings. This open pack ships its own stop config")
        bullet = readme[i:readme.index("\n", i)]
        self.assertIn("A stop inside that scope carries the status IN_SIMULATION_STUDY_SCOPE.", bullet)
        self.assertNotIn(OLD, readme)
        self.assertNotIn(NEW, readme)


class MultiJudgeResultsAreUnchanged(unittest.TestCase):

    def test_a_two_judge_certified_result_keeps_its_label_and_status(self):
        for level in (10, 11):
            for name, theta in thetas(level):
                for judges in ([M, G], [G, M], [M, G, D17]):
                    out = run(level, theta, judges)
                    self.assertNotIn("stop_status", out)
                    self.assertEqual(out["decision"]["label"], OLD, (level, name, judges))
                    self.assertEqual(out["decision"]["status"], "CERTIFIED", (level, name, judges))
                    self.assertNotIn(NEW, json.dumps(out, default=repr))

    def test_the_label_rule(self):
        full = LD.open_pack_stop_config(SQ.MODE_FULL)
        self.assertEqual(full.label, OLD)
        for k in (10, 11):
            self.assertEqual(full.label_at(k), OLD)
            self.assertEqual(full.label_at(k, 2), OLD)
            self.assertEqual(full.label_at(k, 3), OLD)
            self.assertEqual(full.label_at(k, 1), NEW)
            self.assertEqual(full.label_at(k, 0), NEW)
        self.assertEqual(full.label_at(12, 1), SQ.LABEL_UNCERTIFIED_LEVEL)
        self.assertEqual(full.label_at(12, 2), SQ.LABEL_UNCERTIFIED_LEVEL)
        self.assertEqual(SQ.LABEL_BOUNDARY_SOURCE_DIGEST_ONE_JUDGE, NEW)
        self.assertNotIn("CERTIFIED", NEW)
        d = SQ.decide(0.0, 0.2, 0.0, 4, 1, full, level=10)
        self.assertEqual((d.label, d.to_dict()["status"]), (NEW, SQ.STATUS_SEE_STOP_STATUS))
        d = SQ.decide(0.0, 0.2, 0.0, 4, 2, full, level=10)
        self.assertEqual((d.label, d.to_dict()["status"]), (OLD, "CERTIFIED"))


if __name__ == "__main__":
    unittest.main()
