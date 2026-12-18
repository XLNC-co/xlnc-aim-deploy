"""The decision status of a one-judge result is SEE_STOP_STATUS, not UNCERTIFIED and not CERTIFIED; the reader reads
stop_status. Standard library unittest only; no network, no keys. Run from the tree root: python3 -B -m unittest discover -s tests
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
BULLET = ("- The key certified_levels, in data/stop_config/open_pack_r1.json and in the frozen pack file, is a field name. "
          "It lists the levels that the file covers. It does not mean that a result at those levels is certified, and it says nothing "
          "about a result read from one judge. For a one-judge stop, read stop_status.")


@dataclasses.dataclass
class Est:
    theta: object
    se_test: object
    se_widened: object
    finite: bool


def clears(k):
    return float(CUTS.lower(k)) + 2.55 * (0.2 ** 2 + float(CUTS.se(k)) ** 2) ** 0.5


def run(level, theta, judges, scored=True):
    stop = LD.open_pack_stop_config(SQ.MODE_FULL)
    n = {"i": 0}

    def nxt(lv, reads):
        n["i"] += 1
        return "item%d" % n["i"] if n["i"] <= 40 else None

    def read_one(item):
        j = judges[int(item[4:]) % len(judges)]
        return LD.OpenRead(j, 2, None, item) if scored else LD.OpenRead(j, None, "NS", item)
    with mock.patch.object(LD, "HOLD_FIX_LANDED", True):
        return LD.run_between((10, 11, 12), CUTS, stop, level=level, next_item=nxt, read_one=read_one,
                              estimator=lambda lv, reads: Est(theta, 0.2, 0.3, True))


class DecisionStatusSeeStopStatus(unittest.TestCase):

    def mid(self, level):
        return (clears(level) + clears(level + 1)) / 2

    def test_one_in_scope_mistral_l10_stop(self):
        out = run(10, self.mid(10), [M])
        self.assertEqual(out["stop_status"], "IN_SIMULATION_STUDY_SCOPE")
        self.assertEqual(out["decision"]["label"], "BOUNDARY_SOURCE_DIGEST_ONE_JUDGE")
        self.assertEqual(out["decision"]["status"], "SEE_STOP_STATUS")

    def test_one_out_of_scope_stop(self):
        out = run(11, self.mid(11), [G])
        self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP")
        self.assertEqual(out["decision"]["label"], "BOUNDARY_SOURCE_DIGEST_ONE_JUDGE")
        self.assertEqual(out["decision"]["status"], "SEE_STOP_STATUS")

    def test_one_zero_scored_stop(self):
        out = run(11, self.mid(11), [M], scored=False)
        self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP")
        self.assertEqual(out["decision"]["label"], "BOUNDARY_SOURCE_DIGEST_ONE_JUDGE")
        self.assertEqual(out["decision"]["status"], "SEE_STOP_STATUS")

    def test_the_status_rule_and_the_unchanged_cases(self):
        self.assertEqual(SQ.STATUS_SEE_STOP_STATUS, "SEE_STOP_STATUS")
        full = LD.open_pack_stop_config(SQ.MODE_FULL)
        d = SQ.decide(0.0, 0.2, 0.0, 4, 2, full, level=10)
        self.assertEqual((d.label, d.to_dict()["status"]), ("CERTIFIED_BOUNDARY", "CERTIFIED"))
        nom = SQ.OneSidedStopConfig.nominal_uncertified(SQ.MODE_FULL, look_every_n_steps=1, look_schedule_source="test",
                                                        min_reads=4, min_distinct_judges=1, max_reads=40)
        d = SQ.decide(0.0, 0.2, 0.0, 4, 1, nom, level=10)
        self.assertEqual(nom.certified_levels, ())
        # level 10 is not listed by this nominal config, so label_at gives UNCERTIFIED_LEVEL
        self.assertEqual((d.label, d.to_dict()["status"]), (SQ.LABEL_UNCERTIFIED_LEVEL, SQ.STATUS))
        # a nominal config that lists the level: the nominal label, for one judge and for two; the one-judge digest label is only for
        # certificate-digest sources
        listed = dataclasses.replace(nom, certified_levels=(10, 11))
        for dj in (1, 2):
            d = SQ.decide(0.0, 0.2, 0.0, 4, dj, listed, level=10)
            self.assertEqual((d.label, d.to_dict()["status"]), (SQ.LABEL_NOMINAL, SQ.STATUS), dj)
        d = SQ.decide(0.0, 0.2, 0.0, 4, 1, dataclasses.replace(full, boundary_source="UNCERTIFIED:ref"), level=10)
        self.assertEqual((d.label, d.to_dict()["status"]), (SQ.LABEL_UNCERTIFIED, SQ.STATUS))
        self.assertEqual(SQ.STATUS, "UNCERTIFIED")

    def test_the_readme_bullets_follow_the_stop_settings_bullet_in_order(self):
        # anchored on the bullet text, not on fixed line indexes
        readme = (TREE / "README.md").read_text(encoding="utf-8").splitlines()
        starts = [i for i, l in enumerate(readme) if l.startswith("- Stop settings. This open pack ships its own stop config")]
        self.assertEqual(len(starts), 1)
        i = starts[0]
        self.assertTrue(readme[i + 1].startswith("- Judge counts covered by the simulation study."), readme[i + 1])
        self.assertEqual(readme[i + 2], BULLET)
        self.assertTrue(readme[i + 3].startswith("- NOT_SHOWN means not shown to meet the level's cut."), readme[i + 3])
        self.assertIs(LD.ONE_JUDGE_WORDING_APPROVED, True)

if __name__ == "__main__":
    unittest.main()
