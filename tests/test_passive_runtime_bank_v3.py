# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Offline tests for the default Passive MHC v3.0 runtime bank."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import copy
import json
import unittest
from pathlib import Path

from aim.deploy import mhc_items
from aim.deploy import mhc_passive_narrowband_v3 as v3
from aim.deploy import multi_item_adaptive as mia
from aim.deploy import passive_runtime_bank as runtime
from aim.deploy import portfolio_pooling as portfolio
from aim.deploy.seat_data import load_seat_data

ROOT = Path(__file__).resolve().parents[1]


def all_seats(data, level):
    seats = {}
    for lv in sorted(range(8, 13), key=lambda n: (abs(n - level), n)):
        for (judge, seat_level), seat in data.seats.items():
            if seat_level == lv:
                seats.setdefault(judge, seat)
    return seats


class TestPassiveRuntimeBankV3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load_seat_data(pack_id=v3.CALIBRATION_PACK_ID)
        cls.pack = v3.load_passive_narrowband_v3()
        cls.bank = runtime.select_runtime_bank(pack_id=v3.CALIBRATION_PACK_ID)

    def ids(self, bank):
        return [item["item_id"] for item in bank["items"]]

    def test_default_bank_has_nineteen_admissible_items(self):
        bank = mia.load_runtime_bank()
        self.assertEqual(bank["bank_id"], runtime.V3_ID)
        self.assertEqual(bank["item_count"], 19)
        self.assertEqual(len(bank["items"]), 19)
        source = {item["item_id"]: item for item in self.pack["items"]}
        for item in bank["items"]:
            self.assertEqual(item["admissibility_status"], "ADMISSIBLE")
            self.assertGreaterEqual(item["mcpk_item"], 0)
            self.assertEqual(item["delta_i"], source[item["item_id"]]["delta_i"])
            self.assertEqual(item["se_delta_i"], source[item["item_id"]]["se_delta_i"])

    def test_domain_filtering_uses_disclosed_routes(self):
        expected = {
            "banking_model_risk": 21,
            "clinical_protocols": 21,
            "multi_agent_rfcs": 20,
            "robotics_control": 21,
        }
        for domain, count in expected.items():
            with self.subTest(domain=domain):
                bank = runtime.select_runtime_bank(domain=domain, pack_id=v3.CALIBRATION_PACK_ID)
                self.assertEqual(bank["item_count"], count)
                wanted = []
                for item in self.pack["items"]:
                    route = (item.get("domain_dif") or {}).get(domain) or {}
                    if item["admissibility_status"] == "DISCLOSED_NON_ZERO_MARGIN" and route.get("status") == "route_around_domain":
                        continue
                    wanted.append(item["item_id"])
                self.assertEqual(self.ids(bank), wanted)
        pack = copy.deepcopy(self.pack)
        for item in pack["items"]:
            if item["admissibility_status"] == "DISCLOSED_NON_ZERO_MARGIN":
                item["domain_dif"] = {}
                item["dif_route_around_facets"] = []
        self.assertEqual(len(runtime.adapt_v3(pack, "banking_model_risk")["items"]), 24)
        disclosed = next(i for i in pack["items"] if i["admissibility_status"] == "DISCLOSED_NON_ZERO_MARGIN")
        disclosed["dif_route_around_facets"] = ["banking_model_risk"]
        filtered = runtime.adapt_v3(pack, "banking_model_risk")
        self.assertEqual(filtered["item_count"], 23)
        self.assertNotIn(disclosed["item_id"], self.ids(filtered))
        with self.assertRaises(runtime.BankSelectionError):
            runtime.select_runtime_bank(domain="unknown_domain", pack_id=v3.CALIBRATION_PACK_ID)

    def test_legacy_bank_is_explicit_and_banks_do_not_mix(self):
        legacy = mia.load_runtime_bank(runtime.V1_ID)
        original = mhc_items.load_item_bank()
        self.assertEqual(legacy["bank_id"], runtime.V1_ID)
        self.assertEqual(legacy["items"], original["items"])
        self.assertEqual(legacy["item_count"], 8)
        old_only = next(i for i in self.ids(legacy) if i not in self.ids(self.bank))
        new_only = next(i for i in self.ids(self.bank) if i not in self.ids(legacy))
        judge = sorted({j for j, _l in self.data.seats})[0]
        seats = all_seats(self.data, 10)
        with self.assertRaises(ValueError):
            mia.prepare_reads(self.bank, 10, [{"item_id": old_only, "judge": judge, "category": 4}], seats)
        anchor = "MHC-L10-D2"
        tagged = [{"item_id": anchor, "judge": judge, "category": 4, "bank_id": runtime.V3_ID}]
        with self.assertRaises(ValueError):
            mia.prepare_reads(legacy, 10, tagged, seats)
        with self.assertRaises(ValueError):
            portfolio.prepare_reads(legacy, 10, tagged, seats)
        old = [{"item_id": anchor, "judge": judge, "category": 4, "bank_id": runtime.V1_ID}]
        with self.assertRaises(ValueError):
            mia.prepare_reads(self.bank, 10, old, seats)
        self.assertIn(new_only, self.ids(self.bank))
        with self.assertRaises(runtime.BankSelectionError):
            runtime.select_runtime_bank("unknown_bank")
        older = runtime.select_runtime_bank(pack_id="cal_2027_01_b9offset_only_r4")
        self.assertEqual(older["bank_id"], runtime.V1_ID)
        with self.assertRaises(runtime.BankSelectionError):
            runtime.select_runtime_bank(runtime.V3_ID, pack_id="cal_2027_01_b9offset_only_r4")

    def test_r5_judge_calibration(self):
        steps = json.loads((ROOT / "data" / "step_values_cal_2027_01_r5_posterior_fill.json").read_text())
        self.assertEqual(len(steps["identities"]), 22)
        self.assertEqual({j for j, _l in self.data.seats}, set(steps["identities"]))
        self.assertEqual(self.bank["judge_pack_id"], v3.CALIBRATION_PACK_ID)
        self.assertEqual(dict(self.data.rho_cal_by_level), {8: 0.211, 9: 0.495, 10: 0.501, 11: 0.707, 12: 0.406})
        for (judge, _level), seat in self.data.seats.items():
            self.assertEqual(tuple(seat.steps), tuple(steps["identities"][judge]["steps"]))

    def test_pair_aware_correlations(self):
        items = {i["item_id"]: i for i in self.bank["items"]}
        anchors = [i for i in items if items[i]["item_role"] == runtime.ANCHOR_ROLE]
        narrow = [i for i in items if items[i]["item_role"] != runtime.ANCHOR_ROLE]

        def corr(a, ja, b, jb):
            return mia.pair_correlation(
                self.bank, 10,
                {"item_id": a, "judge": ja, "family": "same"},
                {"item_id": b, "judge": jb, "family": "same"},
            )

        self.assertAlmostEqual(corr(narrow[0], "a", narrow[1], "b"), 0.0888)
        self.assertAlmostEqual(corr(narrow[0], "a", narrow[0], "b"), 0.0888)
        self.assertAlmostEqual(corr(anchors[0], "a", narrow[0], "b"), 0.0417)
        self.assertAlmostEqual(corr(narrow[0], "a", anchors[0], "b"), 0.0417)
        self.assertAlmostEqual(corr(anchors[0], "a", anchors[1], "b"), 0.0417)
        recorded = {}
        for item in self.pack["items"]:
            for neighbor in item["q3_neighbors"]:
                recorded[(item["item_id"], neighbor["item_id"])] = neighbor["q3_within"]
        seen = set()
        for a in items:
            for b in items:
                if a == b:
                    continue
                if (a, b) in recorded:
                    expected = recorded[(a, b)]
                    seen.add("recorded")
                elif a in narrow and b in narrow:
                    expected = 0.2377
                    seen.add("narrow")
                else:
                    expected = 0.1779
                    seen.add("overall")
                self.assertAlmostEqual(corr(a, "same", b, "same"), expected)
        self.assertEqual(seen, {"recorded", "narrow", "overall"})

    def test_disjoint_judge_routing(self):
        bank = self.bank
        first = next(i for i in self.ids(bank) if bank["dependent_items"][i])
        second = bank["dependent_items"][first][0]
        self.assertGreater(bank["pair_correlations_v3"]["within"][first + "|" + second], 0.25)
        seats = all_seats(self.data, 10)
        judges = sorted(seats)
        a, b = judges[:2]
        reads = [{"item_id": first, "judge": a, "category": 4, "text_idx": 0}]
        self.assertTrue(mia.dependent_pair_conflict(bank, second, a, reads))
        self.assertFalse(mia.dependent_pair_conflict(bank, second, b, reads))
        self.assertFalse(mia.dependent_pair_conflict(bank, second, a, reads, text_idx=1))

        small = dict(bank)
        small["items"] = [i for i in bank["items"] if i["item_id"] in (first, second)]
        small["item_count"] = 2
        used = {(first, a), (first, b)}
        pair = mia.select_next_pair(small, 10, [a, b], seats, used, reads,
                                    rho_cal_by_level=self.data.rho_cal_by_level)
        self.assertEqual(pair, (second, b))
        fallback = mia.select_next_pair(small, 10, [a], seats, {(first, a)}, reads,
                                        rho_cal_by_level=self.data.rho_cal_by_level)
        self.assertEqual(fallback, (second, a))

        triples = portfolio.candidate_triples(small, [a, b], {(0, first, a), (0, first, b)}, 2)
        clean = mia.prefer_disjoint_pairs(small, triples, reads, triples=True)
        self.assertNotIn((0, second, a), clean)
        self.assertIn((0, second, b), clean)
        self.assertIn((1, second, a), clean)

    def simulate(self, level, bank=None):
        bank = self.bank if bank is None else bank
        cuts = [row["logit"] for row in self.stage_cuts()]
        theta = (cuts[level - 8] + cuts[level - 7]) / 2.0
        seats = all_seats(self.data, level)
        judges = sorted(seats)
        items = {i["item_id"]: i for i in bank["items"]}
        reads, used, trace = [], set(), []
        for k in range(1, 41):
            pair, details, _ = mia._rank_candidates(
                bank, level, judges, seats, used, reads,
                target_level=level, rho_cal_by_level=self.data.rho_cal_by_level,
            )
            if pair is None or mia.floor_reached(details):
                break
            item_id, judge = pair
            self.assertFalse(mia.dependent_pair_conflict(bank, item_id, judge, reads))
            seat = seats[judge]
            probs = mia.pcm_category_probs(
                theta, mia.item_judge_thresholds(seat.steps, seat.severity, items[item_id]["delta_i"])
            )
            u = (k * 0.61803398875) % 1.0
            acc, category = 0.0, len(probs) - 1
            for c, p in enumerate(probs):
                acc += p
                if u <= acc:
                    category = c
                    break
            reads.append({"item_id": item_id, "judge": judge, "category": category})
            used.add(pair)
            score = mia.score_reads(bank, level, reads, seats, self.data.rho_cal_by_level)
            if score["location"] is not None:
                loc, se = score["location"], score["se"]
                resolved = cuts[level - 8] <= loc - 1.96 * se and loc + 1.96 * se < cuts[level - 7]
                trace.append((loc, se, resolved))
                if resolved:
                    break
        return trace

    def stage_cuts(self):
        import sys
        ui = str(ROOT / "ui")
        if ui not in sys.path:
            sys.path.insert(0, ui)
        from aimui import stages
        return stages.stage_scale("mhc")["cuts"]

    def test_monotonicity_and_reduced_standard_error(self):
        results = {level: self.simulate(level) for level in (10, 11, 12)}
        legacy = mhc_items.load_item_bank()
        for level, trace in results.items():
            with self.subTest(level=level):
                self.assertGreaterEqual(len(trace), 3)
                ses = [row[1] for row in trace]
                for before, after in zip(ses, ses[1:]):
                    self.assertLessEqual(after, before + 0.02)
                self.assertLess(ses[-1], ses[0])
        l10 = results[10][-1][1]
        l11 = results[11][-1][1]
        # Early in the run L10 is near 0.31; the final floor is lower.
        self.assertTrue(any(abs(row[1] - 0.31) <= 0.02 for row in results[10]))
        self.assertLess(l10, 0.33)
        self.assertGreater(l10, 0.22)
        self.assertAlmostEqual(l11, 0.26, delta=0.02)
        self.assertTrue(results[12][-1][2])
        self.assertFalse(any(row[2] for row in results[12][:-1]))
        locations = [results[level][-1][0] for level in (10, 11, 12)]
        self.assertEqual(locations, sorted(locations))
        for level in (10, 11):
            old = self.simulate(level, legacy)
            self.assertLess(results[level][-1][1], old[-1][1])


if __name__ == "__main__":
    unittest.main()
