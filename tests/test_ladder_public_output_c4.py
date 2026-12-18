"""Condition C4 of the Mode 1 multi-cut stop certificate (CERT.md section 6): public output may report only
highest_cleared_level and the walk-gated `claim`; `raw_claim` and `z_claim_on_reads_in_hand` are internal and are not claims.

Not pinned. Standard library unittest only, offline, $0. Run from the public tree root:
python3 -B -m unittest discover -s tests -p 'test_ladder_public_output_c4.py'

The public output under test is what run_between returns (the open-edition driver). decide_ladder is documented as internal
(data/README.md: "decide_ladder is internal. Its results are not release 1 output"), so its record is not tested as output.
While the panel offset hold is on, run_between refuses (MODE1_HELD). Only after the hold is lifted (patched in memory here, never in
the file) does it return a record; that record is the one checked. The hold flag (HOLD_FIX_LANDED) in the file stays False."""
import dataclasses
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import cut_se as CSE          # noqa: E402
from aim.deploy import ladder as LD           # noqa: E402
from aim.deploy import sequential_test as SQ  # noqa: E402

INTERNAL_KEYS = ("raw_claim", "z_claim_on_reads_in_hand")
CUTS = CSE.load_cut_se()
STOP = SQ.OneSidedStopConfig.nominal_uncertified(SQ.MODE_FULL, look_every_n_steps=1, look_schedule_source="test",
                                                 min_reads=4, min_distinct_judges=3, max_reads=40)


@dataclasses.dataclass
class Est:
    theta: object
    se_test: object
    se_widened: object
    finite: bool


def keys_in(obj, path=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path + (k,), k
            yield from keys_in(v, path + (k,))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from keys_in(v, path + (i,))


def run_public(theta):
    state = {"i": 0}

    def nxt(level, reads):
        state["i"] += 1
        return f"item{state['i']}" if state["i"] <= 40 else None

    def read_one(item):
        return LD.OpenRead(f"j{int(item[4:]) % 3}", 2, None, item)

    est = lambda level, reads: Est(theta, 0.2, 0.3, True)   # noqa: E731
    with mock.patch.object(LD, "HOLD_FIX_LANDED", True):    # in memory only; the file keeps False
        return LD.run_between((10, 11, 12), CUTS, STOP, level=11, next_item=nxt, read_one=read_one, estimator=est)


class PublicOutputC4(unittest.TestCase):
    def test_hold_is_on_and_run_between_refuses_while_held(self):
        self.assertIs(LD.HOLD_FIX_LANDED, False)
        try:
            LD.run_between((10, 11, 12), CUTS, STOP, level=11, next_item=lambda l, r: None, read_one=lambda i: None,
                           estimator=lambda l, r: Est(0.0, 0.2, 0.3, True))
        except LD.LadderError as e:
            self.assertEqual(e.code, LD.MODE1_HELD)
        else:
            self.fail("run_between did not refuse while the panel offset hold is on")

    def test_public_output_never_carries_raw_claim_or_z_claim_on_reads_in_hand(self):
        for theta in (-3.0, -1.5, -0.9, 0.5, 5.0):
            out = run_public(theta)
            bad = [p for p, k in keys_in(out) if k in INTERNAL_KEYS]
            self.assertEqual(bad, [], f"theta {theta}: internal z-rule keys in the public output: {bad}")

    def test_public_output_reports_highest_cleared_level_and_the_walk_gated_claim(self):
        out = run_public(0.5)
        rec = out["ladder"]
        self.assertIn("highest_cleared_level", rec)
        self.assertEqual([row["level"] for row in rec["per_cut"]], [10, 11])      # an L11 order is tested at L10 and L11 only (claim_ladder)
        for row in rec["per_cut"]:
            self.assertIn("claim", row)
            self.assertIn(row["claim"], {LD.CLAIM_ABOVE, LD.CLAIM_NOT_SHOWN, LD.CLAIM_OPEN, LD.CLAIM_NOT_REACHED})


# ------------------------------------------- the deep walk (C4 in the wider scope that ladder.py applies)
import re

VERDICT_WORDS = ("ABOVE", "NOT_SHOWN", "OPEN", "NOT_REACHED")
# The stop's own outcome codes and wording carry the same level verdicts (sequential_test ABOVE = "ABOVE_STANDARD",
# NOT_SHOWN = "NOT_SHOWN_TO_MEET_STANDARD", NOT_SHOWN_WORDING = "not shown to meet the standard at this confidence").
VERDICT_CODES = ("ABOVE_STANDARD", "NOT_SHOWN_TO_MEET_STANDARD")
NOT_SHOWN_PHRASE = "not shown to meet"
Z_RULE_KEYS = ("raw_claim", "z_claim_on_reads_in_hand")
Z_RULE_TEXT = ("raw_claim", "z_claim_on_reads_in_hand", "z rule", "z-rule")
REPORTED_KEYS = ("highest_cleared_level", "claim")
# Location prose, not a level verdict: ladder.zone_of says "above the scale (L12)" / "below the scale (L8)".
LOCATION_PROSE = re.compile(r"\b(above|below) the scale\b")


def leaves(obj, path=()):
    """Every (path, key, value); key is the nearest dict key (list items keep their list's key)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from leaves(v, path + (k,))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from leaves(v, path + (i,))
    else:
        key = next((p for p in reversed(path) if isinstance(p, str)), None)
        yield path, key, obj


def carries_verdict_word(value):
    if not isinstance(value, str):
        return False
    text = LOCATION_PROSE.sub(" ", value.lower()).replace("_", " ").replace("-", " ")
    words = set(re.findall(r"[a-z]+", text))
    return bool(words & {"above", "open"}) or "not shown" in text or "not reached" in text


def carries_z_rule_result(key, value):
    if key in Z_RULE_KEYS:
        return True
    return isinstance(value, str) and any(t in value.lower() for t in Z_RULE_TEXT)


SCENARIOS = ((-3.0, 0.05, 40, 3), (-1.5, 0.2, 40, 3), (-0.9, 0.2, 40, 3), (0.5, 0.2, 40, 3), (5.0, 0.2, 40, 3),
             (5.0, 0.2, 2, 3), (-3.0, 0.2, 8, 1), (0.0, 1.0, 3, 3), (1.0, 0.05, 8, 3))


def run_public_scenario(theta, se, n_max, judges):
    state = {"i": 0}

    def nxt(level, reads):
        state["i"] += 1
        return f"item{state['i']}" if state["i"] <= n_max else None

    def read_one(item):
        return LD.OpenRead(f"j{int(item[4:]) % judges}", 2, None, item)

    est = lambda level, reads: Est(theta, se, 0.3, True)   # noqa: E731
    with mock.patch.object(LD, "HOLD_FIX_LANDED", True):    # in memory only; the file keeps False
        return json.loads(json.dumps(LD.run_between((10, 11, 12), CUTS, STOP, level=11, next_item=nxt,
                                                    read_one=read_one, estimator=est), default=str))


class PublicOutputC4DeepWalk(unittest.TestCase):
    """Walks the WHOLE public run_between output: decision (decision.to_dict()), ladder, per_level, per_cut, reads."""

    def test_deep_walk_no_level_verdict_word_outside_highest_cleared_level_and_claim(self):
        seen_claim = False
        for sc in SCENARIOS:
            out = run_public_scenario(*sc)
            self.assertIn("decision", out)
            self.assertIn("per_level", out["ladder"])
            bad = []
            for path, key, value in leaves(out):
                if key == "claim":
                    seen_claim = True
                if carries_verdict_word(value) and key not in REPORTED_KEYS:
                    bad.append((path, value))
            self.assertEqual(bad, [], f"{sc}: level verdict words outside highest_cleared_level and claim")

    def test_deep_walk_no_key_carries_a_z_rule_result(self):
        for sc in SCENARIOS:
            out = run_public_scenario(*sc)
            bad = [(path, value) for path, key, value in leaves(out) if carries_z_rule_result(key, value)]
            bad += [(path, k) for path, k in keys_in(out) if k in Z_RULE_KEYS]
            self.assertEqual(bad, [], f"{sc}: z-rule results in the public output")

    def test_deep_walk_reported_claim_values_are_claim_words(self):
        for sc in SCENARIOS:
            out = run_public_scenario(*sc)
            for row in out["ladder"]["per_cut"]:
                self.assertIn(row["claim"], VERDICT_WORDS)


if __name__ == "__main__":
    unittest.main()
