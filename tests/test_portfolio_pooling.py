"""Offline tests of passive multi-text / portfolio pooling on the shipped MHC bank."""
import ast
import math
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import mhc_items  # noqa: E402
from aim.deploy import multi_item_adaptive as mia  # noqa: E402
from aim.deploy import portfolio_pooling as pp  # noqa: E402
from aim.deploy import seat_data as sd  # noqa: E402

SHIPPED = TREE / "data" / "mhc_canonical_items_v1.json"
Z_80 = 1.2815515655446004
Z_95 = 1.96
Z_99 = 2.5758293035489004


def _judges(data, level, n=3):
    seats = [
        s for (_i, lv), s in data.seats.items()
        if lv == level and s.seat_scoring == "SCORED" and s.severity_se is not None
    ]
    seats.sort(key=lambda s: (s.rank_within_order, s.identity))
    return seats[:n]


def _full_reads(bank, judges, n_texts, category_cycle=(3, 4, 5, 4)):
    reads = []
    k = 0
    for text_idx in range(n_texts):
        for item in bank["items"]:
            for judge in judges:
                reads.append({
                    "text_idx": text_idx,
                    "item_id": item["item_id"],
                    "judge": judge,
                    "category": category_cycle[k % len(category_cycle)],
                })
                k += 1
    return reads


def _ci(theta, se, z):
    return (theta - z * se, theta + z * se)


class PortfolioPoolingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.bank = mhc_items.load_item_bank(SHIPPED)
        cls.level = 10
        cls.seats_list = _judges(cls.data, cls.level, 3)
        cls.seats = {s.identity: s for s in cls.seats_list}
        cls.judges = [s.identity for s in cls.seats_list]
        cls.cuts = mia.load_cut_table()

    def test_shipped_bank_is_the_eight_item_canonical_set(self):
        self.assertIsNotNone(self.bank)
        self.assertEqual(self.bank["item_count"], 8)
        self.assertEqual(len(self.bank["items"]), 8)
        self.assertTrue(SHIPPED.is_file())

    def test_t_equals_one_matches_multi_item_adaptive_exactly(self):
        reads = _full_reads(self.bank, self.judges, 1)
        plain = [{"item_id": r["item_id"], "judge": r["judge"], "category": r["category"]} for r in reads]
        single = mia.score_reads(self.bank, self.level, plain, self.seats, self.data.rho_cal_by_level, self.cuts)
        pooled = pp.score_portfolio(
            self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level, self.cuts, n_texts=1,
        )
        self.assertTrue(single["scored"])
        self.assertTrue(pooled["scored"])
        self.assertEqual(pooled["theta_hat"], single["location"])
        self.assertEqual(pooled["location"], single["location"])
        self.assertEqual(pooled["se_target"], single["se_target"])
        self.assertEqual(pooled["se"], single["se"])
        self.assertEqual(pooled["var_engine"], single["var_engine"])
        self.assertEqual(pooled["var_judge_cal"], single["var_judge_cal"])
        self.assertEqual(pooled["var_item_cal"], single["var_item_cal"])
        self.assertEqual(pooled["se_engine"], math.sqrt(single["var_engine"]))
        self.assertEqual(pooled["se_judge_cal"], math.sqrt(single["var_judge_cal"]))
        self.assertEqual(pooled["se_item_cal"], math.sqrt(single["var_item_cal"]))
        self.assertEqual(pooled["se_combined"], single["se_combined"])
        self.assertEqual(pooled["p_theta_gt_cut"], single["p_theta_gt_cut"])
        self.assertEqual(pooled["k_eff"], single["k_eff"])
        theta = single["location"]
        se = single["se"]
        self.assertEqual(tuple(pooled["ci_80"]), _ci(theta, se, Z_80))
        self.assertEqual(tuple(pooled["ci_95"]), _ci(theta, se, Z_95))
        self.assertEqual(tuple(pooled["ci_99"]), _ci(theta, se, Z_99))
        self.assertEqual(len(pooled["per_text"]), 1)
        self.assertEqual(pooled["per_text"][0]["text_idx"], 0)
        self.assertEqual(pooled["per_text"][0]["n_reads"], len(reads))
        self.assertIsNone(pooled["between_text_sd"])

    def test_t_ten_and_twenty_shrink_engine_and_target_se_with_honest_cal_floors(self):
        one = pp.score_portfolio(
            self.bank, self.level, _full_reads(self.bank, self.judges, 1),
            self.seats, self.data.rho_cal_by_level, self.cuts, n_texts=1,
        )
        ten = pp.score_portfolio(
            self.bank, self.level, _full_reads(self.bank, self.judges, 10),
            self.seats, self.data.rho_cal_by_level, self.cuts, n_texts=10,
        )
        twenty = pp.score_portfolio(
            self.bank, self.level, _full_reads(self.bank, self.judges, 20),
            self.seats, self.data.rho_cal_by_level, self.cuts, n_texts=20,
        )
        self.assertTrue(one["scored"] and ten["scored"] and twenty["scored"])
        self.assertLess(ten["se_engine"], one["se_engine"] * 0.65)
        self.assertLess(twenty["se_engine"], ten["se_engine"])
        self.assertLess(twenty["se_engine"], one["se_engine"] * 0.60)
        self.assertLess(ten["se_target"], one["se_target"])
        self.assertLess(twenty["se_target"], ten["se_target"])
        self.assertLess(ten["se_target"], one["se_target"] * 0.70)
        # Shared calibration variance is a floor: it must not shrink by 1/T.
        self.assertGreater(ten["var_judge_cal"], one["var_judge_cal"] * 0.5)
        self.assertGreater(twenty["var_judge_cal"], one["var_judge_cal"] * 0.5)
        self.assertGreater(ten["var_item_cal"], one["var_item_cal"] * 0.5)
        self.assertGreater(twenty["var_item_cal"], one["var_item_cal"] * 0.5)
        self.assertGreater(ten["se_target"], math.sqrt(ten["var_judge_cal"] + ten["var_item_cal"]) * 0.99)
        self.assertGreater(twenty["se_target"], math.sqrt(twenty["var_judge_cal"] + twenty["var_item_cal"]) * 0.99)
        self.assertEqual(len(ten["per_text"]), 10)
        self.assertEqual(len(twenty["per_text"]), 20)
        self.assertIsNotNone(ten["between_text_sd"])
        self.assertGreaterEqual(ten["between_text_sd"], 0.0)
        self.assertIsNotNone(twenty["between_text_sd"])
        for row in ten["per_text"]:
            self.assertIn("text_idx", row)
            self.assertIn("theta_t", row)
            self.assertIn("se_engine_t", row)
            self.assertIn("n_reads", row)
            self.assertEqual(row["n_reads"], self.bank["item_count"] * len(self.judges))

    def test_adaptive_triples_never_repeat_and_max_reads_is_texts_times_items_times_judges(self):
        n_texts = 3
        used = set()
        reads = []
        cap = pp.max_reads_for(self.bank, self.judges, n_texts)
        self.assertEqual(cap, n_texts * self.bank["item_count"] * len(self.judges))
        meta = {j: {"mcpk": self.seats[j].mcpk, "seat_se": self.seats[j].severity_se} for j in self.judges}
        for _ in range(cap):
            triple = pp.select_next_triple(
                self.bank, self.level, self.judges, self.seats, used, reads,
                n_texts=n_texts, target_level=10, judge_meta=meta,
            )
            self.assertIsNotNone(triple)
            self.assertEqual(len(triple), 3)
            self.assertNotIn(triple, used)
            text_idx, item_id, judge = triple
            self.assertGreaterEqual(text_idx, 0)
            self.assertLess(text_idx, n_texts)
            used.add(triple)
            reads.append({
                "text_idx": text_idx,
                "item_id": item_id,
                "judge": judge,
                "category": 3 + (len(reads) % 3),
            })
        self.assertEqual(len(used), cap)
        self.assertIsNone(pp.select_next_triple(
            self.bank, self.level, self.judges, self.seats, used, reads, n_texts=n_texts,
        ))
        texts_seen = {t for t, _i, _j in used}
        self.assertEqual(texts_seen, set(range(n_texts)))

    def test_across_text_item_correlation_is_zero_within_text_keeps_matrix(self):
        item_a = self.bank["items"][0]["item_id"]
        item_b = self.bank["items"][1]["item_id"]
        judge = self.judges[0]
        within = pp.pair_correlation(
            self.bank, self.level,
            {"text_idx": 0, "item_id": item_a, "judge": judge, "family": self.seats[judge].family_group},
            {"text_idx": 0, "item_id": item_b, "judge": judge, "family": self.seats[judge].family_group},
        )
        across = pp.pair_correlation(
            self.bank, self.level,
            {"text_idx": 0, "item_id": item_a, "judge": judge, "family": self.seats[judge].family_group},
            {"text_idx": 1, "item_id": item_b, "judge": judge, "family": self.seats[judge].family_group},
        )
        expected = mia.rho_item_for(self.bank, item_a, item_b)
        self.assertAlmostEqual(within, expected, places=12)
        self.assertEqual(across, 0.0)

    def test_deterministic_offline_and_no_network_imports(self):
        reads = _full_reads(self.bank, self.judges, 2)
        first = pp.score_portfolio(
            self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level, self.cuts, n_texts=2,
        )
        second = pp.score_portfolio(
            self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level, self.cuts, n_texts=2,
        )
        self.assertEqual(first["theta_hat"], second["theta_hat"])
        self.assertEqual(first["se_target"], second["se_target"])
        self.assertEqual(first["per_text"], second["per_text"])
        source = (TREE / "aim" / "deploy" / "portfolio_pooling.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        banned = {"urllib", "http", "socket", "requests", "http.client"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    self.assertNotIn(root, banned)
                    self.assertNotIn(alias.name, banned)
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                self.assertNotIn(root, banned)
                self.assertNotIn(node.module, banned)
        self.assertNotIn("urlopen", source)
        self.assertNotIn("http.client", source)


class PortfolioCapabilityTests(unittest.TestCase):
    def _rows(self, thetas, ses=None):
        ses = ses or [0.20] * len(thetas)
        return [
            {"text_idx": i, "theta_t": theta, "se_engine_t": ses[i], "n_reads": 4}
            for i, theta in enumerate(thetas)
        ]

    def test_exact_cpl_tau_cpm_loss_and_se(self):
        thetas = [1.0, 1.4, 0.8]
        ses = [0.20, 0.30, 0.10]
        lsl = 0.5
        cap = pp.compute_capability(self._rows(thetas, ses), lsl=lsl)
        n = 3
        theta_bar = sum(thetas) / n
        s_between = math.sqrt(sum((t - theta_bar) ** 2 for t in thetas) / (n - 1))
        mean_se2 = sum(s * s for s in ses) / n
        s_total = math.sqrt(s_between ** 2 + mean_se2)
        tau = math.sqrt(s_between ** 2 + (theta_bar - lsl) ** 2)
        cpl = (theta_bar - lsl) / (3.0 * s_between)
        cpl_adj = (theta_bar - lsl) / (3.0 * s_total)
        cpm = (theta_bar - lsl) / (3.0 * tau)
        loss = sum(max(0.0, lsl - t) ** 2 for t in thetas) / n
        se_cpl = math.sqrt(1.0 / (9.0 * n) + (cpl ** 2) / (2.0 * (n - 1)))
        self.assertTrue(cap["available"])
        self.assertEqual(cap["n_scored_texts"], 3)
        self.assertAlmostEqual(cap["lsl"], lsl, places=12)
        self.assertAlmostEqual(cap["theta_bar"], theta_bar, places=12)
        self.assertAlmostEqual(cap["s_between"], s_between, places=12)
        self.assertAlmostEqual(cap["s_total"], s_total, places=12)
        self.assertAlmostEqual(cap["tau"], tau, places=12)
        self.assertAlmostEqual(cap["cpl"], cpl, places=12)
        self.assertAlmostEqual(cap["cpl_measurement_adjusted"], cpl_adj, places=12)
        self.assertAlmostEqual(cap["cpm"], cpm, places=12)
        self.assertAlmostEqual(cap["cpm_lower"], cpm, places=12)
        self.assertAlmostEqual(cap["taguchi_shortfall_loss"], loss, places=12)
        self.assertAlmostEqual(cap["se_cpl"], se_cpl, places=12)
        self.assertAlmostEqual(cap["cpl_ci_95"][0], cpl - 1.96 * se_cpl, places=12)
        self.assertAlmostEqual(cap["cpl_ci_95"][1], cpl + 1.96 * se_cpl, places=12)
        self.assertNotIn("pass", cap)
        self.assertNotIn("fail", cap)
        self.assertNotIn("certified", cap)
        self.assertIsInstance(cap["cpl"], float)

    def test_explicit_target_changes_tau_not_cpl(self):
        rows = self._rows([1.0, 1.2, 1.4])
        lsl = 0.4
        target = 1.1
        cap = pp.compute_capability(rows, lsl=lsl, target=target)
        theta_bar = 1.2
        s_between = math.sqrt(((1.0 - 1.2) ** 2 + 0.0 + (1.4 - 1.2) ** 2) / 2.0)
        tau = math.sqrt(s_between ** 2 + (theta_bar - target) ** 2)
        self.assertAlmostEqual(cap["target"], target, places=12)
        self.assertAlmostEqual(cap["tau"], tau, places=12)
        self.assertAlmostEqual(cap["cpl"], (theta_bar - lsl) / (3.0 * s_between), places=12)

    def test_capability_unavailable_without_lsl_or_enough_texts(self):
        none = pp.compute_capability(self._rows([1.0, 1.2]), lsl=None)
        self.assertFalse(none["available"])
        self.assertIn("lower limit", none["reason"].lower())
        one = pp.compute_capability(self._rows([1.0]), lsl=0.2)
        self.assertFalse(one["available"])
        self.assertIn("2 scored", one["reason"].lower())
        zero = pp.compute_capability(self._rows([1.1, 1.1, 1.1]), lsl=0.2)
        self.assertFalse(zero["available"])
        self.assertEqual(zero["s_between"], 0.0)
        self.assertIsNone(zero.get("cpl"))

    def test_score_portfolio_attaches_capability_when_lsl_given(self):
        data = sd.load_seat_data()
        bank = mhc_items.load_item_bank(SHIPPED)
        seats_list = _judges(data, 10, 3)
        seats = {s.identity: s for s in seats_list}
        judges = [s.identity for s in seats_list]
        reads = []
        k = 0
        cycles = [(3, 4, 5), (5, 6, 4), (2, 3, 4)]
        for text_idx, cycle in enumerate(cycles):
            for item in bank["items"]:
                for judge in judges:
                    reads.append({
                        "text_idx": text_idx,
                        "item_id": item["item_id"],
                        "judge": judge,
                        "category": cycle[k % 3],
                    })
                    k += 1
        cuts = mia.load_cut_table()
        lsl = cuts["10"]["cut"]
        scored = pp.score_portfolio(
            bank, 10, reads, seats, data.rho_cal_by_level, cuts, n_texts=3, lsl=lsl,
        )
        self.assertTrue(scored["scored"])
        cap = scored["capability"]
        self.assertTrue(cap["available"])
        self.assertAlmostEqual(cap["lsl"], lsl, places=12)
        self.assertGreater(cap["s_between"], 0.0)
        self.assertIsInstance(cap["cpl"], float)
        self.assertIsInstance(cap["cpm"], float)
        bare = pp.score_portfolio(
            bank, 10, reads, seats, data.rho_cal_by_level, cuts, n_texts=3,
        )
        self.assertFalse(bare["capability"]["available"])


if __name__ == "__main__":
    unittest.main()
