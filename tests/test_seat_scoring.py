"""Tests of seat scoring, aim.deploy.seat_scoring: every row of tests/seat_vectors.json, the conversion of a seat, the
engine, the standard error rule and the range. Standard library unittest only; no network, no clock, no key."""
import hashlib
import inspect
import json
import math
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

import numpy as np                            # noqa: E402
from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402
from aim.deploy import severity               # noqa: E402
from aim.deploy import engine_loader          # noqa: E402

TOL = 1e-9
# sha256 of the release 1 bytes of the sealed scoring files this part must not change.
SEALED_SHA256 = {
    "aim/deploy/severity.py": "e2a6c1915773cac207b550e04271918a35f6b9ac5f19a280ff3e4a03fad7af7c",
    "aim/deploy/sequential_test.py": "27dba2145559196cff06aa57a9254d23cb139a1824644795c4d2632ed9935b89",
    "aim/deploy/engine_loader.py": "94256ffb1ece2050a6ed6e8b4967e2716abd2d97197eeb92bb6a49b38101ea01",
    "aim/deploy/pinned_engine/engine.py": "df60df265242e8bd875b20d7e4e050edce54c71e8cefbdbeb945a7ff05065357",
    "aim/deploy/pinned_engine/artifact.py": "c3ad313267e9458286e5f5ecf9c4c5de7f677e02ba88ecdc2f5b339335b192f1",
}


def _vectors():
    return json.loads((TREE / "tests" / "seat_vectors.json").read_text(encoding="utf-8"))


def _identity(data, level, rank):
    (seat,) = [s for (_i, lv), s in data.seats.items() if lv == level and s.rank_within_order == rank]
    return seat.identity


def _order(level, judges):
    """judges: [(identity, [categories])] -> an order mapping."""
    return {"schema": ss.ORDER_SCHEMA, "level": level,
            "ratings": [{"identity": i, "category": k} for i, cats in judges for k in cats]}


def _example(level):
    return (TREE / "data" / "seat_orders" / ("order_l%d.json" % level)).read_text(encoding="utf-8")


class SeatScoringTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.vectors = _vectors()
        cls.docs = []
        for row in cls.vectors["vectors"]:
            judges = [(_identity(cls.data, row["level"], j["rank_within_order"]), j["categories"])
                      for j in row["judges"]]
            cls.docs.append(ss.score_order_document(_order(row["level"], judges)))

    def _scored(self):
        return [(row, doc) for row, doc in zip(self.vectors["vectors"], self.docs) if row["expect"] == "scored"]

    def test_vectors_locations_within_1e_9(self):
        self.assertEqual(self.vectors["table_sha256"], sd.TABLE_SHA256)
        self.assertEqual(self.vectors["step_values_sha256"], sd.STEP_FILE_SHA256)
        cells = set()
        for row, doc in self._scored():
            self.assertTrue(doc["scored"], row)
            self.assertLessEqual(abs(doc["location"] - row["location"]), TOL)
            if len(row["judges"]) == 1:
                cells.add((row["level"], row["judges"][0]["rank_within_order"]))
        self.assertEqual(len(cells), 66)
        self.assertEqual({lv for lv, _r in cells}, set(sd.LEVELS))

    def test_vectors_se_engine_within_1e_9(self):
        for row, doc in self._scored():
            self.assertLessEqual(abs(doc["se_engine"] - row["se_engine"]), TOL)

    def test_vectors_se_reported_within_1e_9(self):
        for row, doc in self._scored():
            self.assertLessEqual(abs(doc["se_independence"] - row["se_reported"]), TOL)
            self.assertGreaterEqual(doc["se"], doc["se_independence"] - TOL)

    def test_vectors_refusals_have_the_stated_code(self):
        refused = 0
        for row, doc in zip(self.vectors["vectors"], self.docs):
            got = "scored" if doc["scored"] else doc["refusal"]["code"]
            self.assertEqual(got, row["expect"], row)
            refused += not doc["scored"]
        self.assertEqual(refused, sum(1 for r in self.vectors["vectors"] if r["expect"] != "scored"))
        self.assertGreater(refused, 0)

    def test_route_equals_public_entry_with_zero_lambda(self):
        for level in sd.LEVELS:
            for s in [s for (_i, lv), s in self.data.seats.items() if lv == level and s.severity_se is not None]:
                cats = [4, 5, 4, 5]
                doc = ss.score_order_document(_order(level, [(s.identity, cats)]))
                t = list(s.thresholds())
                theta, se, _flag = severity.estimate_theta([(t, k, 0.0) for k in cats])
                self.assertEqual(doc["location"], theta)
                self.assertEqual(doc["se_engine"], se)
                entry = severity.estimate_theta_with_caller_severities([(s.identity, t, k) for k in cats],
                                                                        {s.identity: 0.0})
                self.assertEqual(entry[0], theta)

    def test_release_1_way_double_counts_the_reference_location(self):
        ref = json.loads((TREE / "data" / "step_values_oct25.json").read_text(encoding="utf-8"))["reference_location"]
        self.assertLess(abs(abs(ref) - 1.12), 0.01)
        # The two READMEs state the size of the double count; it is the reference location, to two decimals.
        said = "about %.2f logits" % abs(ref)
        readme = (TREE / "README.md").read_text(encoding="utf-8")
        data_readme = (TREE / "data" / "README.md").read_text(encoding="utf-8")
        self.assertIn("Loading a Cal-2027.01 value the release 1 way moves every result by " + said + ".", readme)
        self.assertIn("that counts the reference location twice, " + said + ".", data_readme)
        for level in sd.LEVELS:
            order = json.loads(_example(level))
            doc = ss.score_order_document(_example(level))
            identity = order["ratings"][0]["identity"]
            seat = self.data.seats[(identity, level)]
            mean = math.fsum(seat.steps) / 8.0
            release_1_steps = [s - mean + ref for s in seat.steps]
            theta_release_1 = severity.estimate_theta([(release_1_steps, r["category"], -seat.severity)
                                                for r in order["ratings"]])[0]
            self.assertLess(abs((theta_release_1 - doc["location"]) - ref), 1e-8)

    def test_engine_probabilities_match_the_closed_form_within_1e_12(self):
        engine = engine_loader.pinned_engine()
        thetas = [-6.0 + 0.5 * i for i in range(25)]
        for s in self.data.seats.values():
            t = s.thresholds()
            got = engine._pcm_category_probs(np.array(thetas), np.asarray(t, dtype=float))
            for g, theta in enumerate(thetas):
                logits = [0.0]
                for k in range(8):
                    logits.append(logits[-1] + theta - t[k])
                top = max(logits)
                weights = [math.exp(x - top) for x in logits]
                total = math.fsum(weights)
                for k in range(9):
                    self.assertLessEqual(abs(got[g][k] - weights[k] / total), 1e-12)
        self.assertEqual(len(self.data.seats), 69)

    def test_per_judge_information_reproduces_the_engine_se(self):
        for _row, doc in self._scored():
            total = sum(j["information"] for j in doc["judges"])
            self.assertLessEqual(abs(1.0 / math.sqrt(total) - doc["se_engine"]), TOL)

    def test_reported_se_is_widen_se_of_engine_se_and_seat_se(self):
        for _row, doc in self._scored():
            info = {j["identity"]: j["information"] for j in doc["judges"]}
            seat_se = {j["identity"]: j["seat_se"] for j in doc["judges"]}
            self.assertEqual(doc["se_independence"], severity.widen_se(doc["se_engine"], info, seat_se))
            self.assertGreaterEqual(doc["se"], doc["se_independence"])
            self.assertGreaterEqual(doc["se"], doc["se_engine"])

    def test_one_judge_se_is_root_sum_of_squares(self):
        n = 0
        for _row, doc in self._scored():
            if len(doc["judges"]) == 1:
                n += 1
                (j,) = doc["judges"]
                self.assertEqual(j["weight"], 1.0)
                self.assertLessEqual(abs(doc["se_independence"] - math.sqrt(doc["se_engine"] ** 2 + j["seat_se"] ** 2)), 1e-12)
        self.assertGreater(n, 0)

    def test_two_judge_weights_sum_to_one(self):
        n = 0
        for _row, doc in self._scored():
            if len(doc["judges"]) == 2:
                n += 1
                total = sum(j["information"] for j in doc["judges"])
                self.assertLessEqual(abs(sum(j["weight"] for j in doc["judges"]) - 1.0), 1e-12)
                for j in doc["judges"]:
                    self.assertEqual(j["weight"], j["information"] / total)
        self.assertGreater(n, 0)

    def test_range_is_location_plus_minus_two_se(self):
        for _row, doc in self._scored():
            self.assertEqual(doc["range_low"], doc["location"] - 2.0 * doc["se"])
            self.assertEqual(doc["range_high"], doc["location"] + 2.0 * doc["se"])
            self.assertEqual(doc["range_words"], ss.RANGE_WORDS)

    def test_fixed_row_seat_uses_oct25_value_not_own_estimate(self):
        order = json.loads(_example(10))
        identity = order["ratings"][0]["identity"]
        seat = self.data.seats[(identity, 10)]
        self.assertEqual(seat.role, "FIXED_ROW")
        doc = ss.score_order_document(_example(10))
        (j,) = doc["judges"]
        self.assertEqual(j["seat_severity"], seat.severity)
        self.assertLessEqual(abs(math.fsum(seat.steps) / 8.0 - j["seat_severity"]), 1e-12)
        self.assertNotEqual(j["seat_severity"], j["own_estimate"])
        mean = math.fsum(seat.steps) / 8.0
        own_way = severity.estimate_theta([([s - mean + seat.own_estimate for s in seat.steps], r["category"], 0.0)
                                           for r in order["ratings"]])[0]
        self.assertGreater(abs(own_way - doc["location"]), 0.1)

    def test_scorer_has_no_date_check(self):
        cut = [s for s in self.data.seats.values() if s.not_pickable_after is not None and s.severity_se is not None]
        self.assertTrue(cut)
        for s in cut:
            doc = ss.score_order_document(_order(s.level, [(s.identity, [4, 5, 4, 5])]))
            self.assertTrue(doc["scored"], (s.identity, s.level))
        source = (TREE / "aim" / "deploy" / "seat_scoring.py").read_text(encoding="utf-8")
        for line in source.splitlines():
            words = line.split()
            self.assertFalse(words[:2] in (["import", "datetime"], ["import", "time"], ["from", "datetime"],
                                           ["from", "time"]), line)
        self.assertEqual(list(inspect.signature(ss.score_order_document).parameters), ["order", "data"])

    def test_level_never_comes_from_the_estimate(self):
        two = [k for k, s in self.data.seats.items() if s.severity_se is not None]
        identity = next(i for i, lv in two if (i, lv + 1) in two)
        level = next(lv for i, lv in two if i == identity and (i, lv + 1) in two)
        a = ss.score_order_document(_order(level, [(identity, [5, 6, 5, 5])]))
        b = ss.score_order_document(_order(level + 1, [(identity, [5, 6, 5, 5])]))
        self.assertEqual(a["level_named_by_caller"], level)
        self.assertEqual(b["level_named_by_caller"], level + 1)
        self.assertIn("Level: L%d, the level the caller named." % level, a["block_lines"][8])
        self.assertIn("Level: L%d, the level the caller named." % (level + 1), b["block_lines"][8])

    def test_sealed_engine_files_unchanged(self):
        for rel, want in SEALED_SHA256.items():
            self.assertEqual(hashlib.sha256((TREE / rel).read_bytes()).hexdigest(), want, rel)
        engine_dir = TREE / "aim" / "deploy" / "pinned_engine"
        self.assertEqual(engine_loader.git_blob_sha((engine_dir / "engine.py").read_bytes()),
                         engine_loader.ENGINE_BLOB_SHA)
        self.assertEqual(engine_loader.git_blob_sha((engine_dir / "artifact.py").read_bytes()),
                         engine_loader.ARTIFACT_PY_BLOB_SHA)


if __name__ == "__main__":
    unittest.main()
