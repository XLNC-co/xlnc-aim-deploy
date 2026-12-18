"""Release 1 wording test for ladder outputs (the claim-wording rule). Standard library unittest only.

Renders ladder records with decide_ladder for a theta below L8 and a few other thetas, and checks:
  1. "below" (case-insensitive) never appears in a per_cut claim value, in a gate_claim string, or in a public claim
     sentence (the walk outcome, the decision wording and next_level_status);
  2. the only key in a rendered record whose value contains "below" is location_zone;
  3. claim values are only ABOVE, NOT_SHOWN, OPEN or NOT_REACHED.
Cuts are the certified cuts from cut_se.load_cut_se: decide_ladder now runs the certification gate itself and refuses a
hand-built cuts object, so the earlier synthetic cuts cannot be used. The panel offset hold is not touched: decide_ladder builds the
record in memory only, nothing here prints or writes it, and it is not release 1 output.
"""
import dataclasses
import json
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import cut_se as CSE          # noqa: E402
from aim.deploy import ladder as LD           # noqa: E402
from aim.deploy import sequential_test as SQ  # noqa: E402

ALLOWED_CLAIMS = {LD.CLAIM_ABOVE, LD.CLAIM_NOT_SHOWN, LD.CLAIM_OPEN, LD.CLAIM_NOT_REACHED}
CLAIM_KEYS = ("claim", "raw_claim", "z_claim_on_reads_in_hand")
BELOW_ALLOWED_KEYS = {"location_zone"}

CUTS = CSE.load_cut_se()
STOP = SQ.OneSidedStopConfig.nominal_uncertified(SQ.MODE_FULL, look_every_n_steps=1, look_schedule_source="test",
                                                 min_reads=4, min_distinct_judges=3, max_reads=40)
READS = [LD.OpenRead(f"j{i % 3}", 2, None, f"item{i}") for i in range(1, 9)]

# name -> theta. The first is below L8 (below the L8 cut, -2.33).
SCENARIOS = {
    "theta_below_L8": -3.0,
    "theta_just_under_L10_cut": -1.5,
    "theta_mid_between_cuts": -0.9,
    "theta_high_clears_all": 5.0,
}


@dataclasses.dataclass
class Est:
    theta: object
    se_test: object
    se_widened: object
    finite: bool


def render(theta):
    est = Est(theta, 0.2, 0.3, True)
    decision, rec = LD.decide_ladder((10, 11, 12), CUTS, READS, STOP, est)
    return decision, rec


def walk(obj, path=()):
    """Yield (path, key, value) for every leaf; key is the nearest dict key."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from walk(v, path + (k,))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            yield from walk(v, path + (i,))
    else:
        yield path, (path[-1] if path and isinstance(path[-1], str) else None), obj


class LadderClaimWords(unittest.TestCase):
    def test_theta_below_L8_is_rendered_with_location_zone_below_the_scale(self):
        _, rec = render(SCENARIOS["theta_below_L8"])
        self.assertEqual(rec["location_level"], 7)
        self.assertEqual(rec["location_zone"], "below the scale (L8)")

    def test_below_never_in_claim_values_or_public_claim_sentences(self):
        for name, theta in SCENARIOS.items():
            decision, rec = render(theta)
            for row in rec["per_cut"]:
                for key in CLAIM_KEYS:
                    self.assertNotIn("below", str(row[key]).lower(), f"{name}: per_cut {key}")
            for k in (10, 11, 12):
                self.assertNotIn("below", LD.gate_claim(k, rec["per_level"]).lower(), f"{name}: gate_claim L{k}")
            sentences = [decision.outcome, getattr(decision, "wording", None), rec.get("next_level_status")]
            sentences += [r.get("outcome") for r in rec["per_level"]]
            for s in sentences:
                if s is not None:
                    self.assertNotIn("below", str(s).lower(), f"{name}: public claim sentence {s!r}")

    def test_only_location_zone_may_contain_below(self):
        for name, theta in SCENARIOS.items():
            decision, rec = render(theta)
            whole = {"decision": dataclasses.asdict(decision), "ladder": rec}
            for path, key, value in walk(json.loads(json.dumps(whole, default=str))):
                if isinstance(value, str) and "below" in value.lower():
                    self.assertIn(key, BELOW_ALLOWED_KEYS, f"{name}: 'below' at {path}: {value!r}")

    def test_claim_values_only_from_the_four_words(self):
        self.assertEqual(ALLOWED_CLAIMS, {"ABOVE", "NOT_SHOWN", "OPEN", "NOT_REACHED"})
        for name, theta in SCENARIOS.items():
            _, rec = render(theta)
            for row in rec["per_cut"]:
                for key in CLAIM_KEYS:
                    self.assertIn(row[key], ALLOWED_CLAIMS, f"{name}: per_cut {key} = {row[key]!r}")
            for k in (10, 11, 12):
                self.assertIn(LD.gate_claim(k, rec["per_level"]), ALLOWED_CLAIMS, f"{name}: gate_claim L{k}")

    def test_all_four_scenarios_render_and_cover_the_claim_words(self):
        seen = set()
        for theta in SCENARIOS.values():
            _, rec = render(theta)
            seen |= {row["claim"] for row in rec["per_cut"]}
        self.assertTrue({"ABOVE", "NOT_SHOWN"} <= seen, seen)


if __name__ == "__main__":
    unittest.main()
