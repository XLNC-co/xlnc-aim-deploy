"""Offline tests of the sealed Active MHC pack, independent-task pooling, and Taguchi Cpk."""
import ast
import hashlib
import math
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import mhc_active_tasks as mat  # noqa: E402
from aim.deploy import multi_item_adaptive as mia  # noqa: E402
from aim.deploy import portfolio_pooling as pp  # noqa: E402
from aim.deploy import seat_data as sd  # noqa: E402

SHIPPED = TREE / "data" / "mhc_active_tasks_v1.json"
SHIPPED_SHA256 = "028187ee2ac702f78beb5187c23cdfeca774350c53de406da3177c0c60fbe3d8"
Z_95 = 1.96


def _judges(data, level, n=3):
    seats = [
        s for (_i, lv), s in data.seats.items()
        if lv == level and s.seat_scoring == "SCORED" and s.severity_se is not None
    ]
    seats.sort(key=lambda s: (s.rank_within_order, s.identity))
    return seats[:n]


def _ratings_for_tasks(pack, judges, n_tasks, category_cycle=(3, 4, 5, 4, 6)):
    ratings = []
    k = 0
    for task in pack["tasks"][:n_tasks]:
        for judge in judges:
            ratings.append({
                "task_id": task["task_id"],
                "judge": judge,
                "category": category_cycle[k % len(category_cycle)],
            })
            k += 1
    return ratings


class ActivePackLoaderTests(unittest.TestCase):
    def tearDown(self):
        mat.set_active_tasks_path_override(None)

    def test_shipped_file_sha256_is_byte_exact(self):
        raw = SHIPPED.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), SHIPPED_SHA256)
        self.assertEqual(mat.SHIPPED_SHA256, SHIPPED_SHA256)
        pack = mat.load_active_task_pack()
        self.assertEqual(pack["sha256"], SHIPPED_SHA256)
        self.assertEqual(pack["schema"], "aim.deploy.mhc_active_tasks.v1")
        self.assertEqual(pack["scale_id"], "mhc-l8l12-active-canonical")
        self.assertEqual(pack["license"], "Apache-2.0")
        self.assertEqual(pack["task_count"], 20)
        self.assertEqual(pack["k_eff"], 19.482)
        self.assertEqual(pack["rho_item_within_judge"], 0.0014)
        self.assertEqual(pack["rho_item_cross_judge"], -0.0266)
        self.assertEqual(pack["level_counts"], {8: 2, 9: 2, 10: 3, 11: 1, 12: 12})
        self.assertTrue(pack["rho_item_matrix"])
        for task in pack["tasks"]:
            for field in mat.TASK_FIELDS:
                self.assertIn(field, task)
            self.assertTrue(task["prompt_text"])

    def test_rejects_wrong_schema_and_wrong_counts(self):
        pack = mat.load_active_task_pack()
        bad = {
            "schema": "nope",
            "scale_id": pack["scale_id"],
            "license": "Apache-2.0",
            "categories": list(mat.CATEGORIES),
            "k_eff": 19.482,
            "rho_item_within_judge": 0.0014,
            "rho_item_cross_judge": -0.0266,
            "rho_item_matrix": pack["rho_item_matrix"],
            "rho_item_matrix_sha256": pack["rho_item_matrix_sha256"],
            "tasks": pack["tasks"],
        }
        with self.assertRaises(mat.ActiveTaskPackError):
            mat.validate_active_task_pack(bad)

    def test_prompt_export_formats(self):
        pack = mat.load_active_task_pack()
        js = mat.export_prompts(pack, "json")
        md = mat.export_prompts(pack, "markdown")
        text = mat.export_prompts(pack, "text")
        self.assertIn("MHC-ACT-L08-01", js)
        self.assertIn(pack["tasks"][0]["prompt_text"][:40], md)
        self.assertIn(pack["tasks"][0]["title"], text)
        self.assertEqual(js, mat.export_prompts(pack, "json"))


class ActivePoolingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.pack = mat.load_active_task_pack()
        cls.level = 10
        cls.seats_list = _judges(cls.data, cls.level, 3)
        cls.judges = [s.identity for s in cls.seats_list]
        cls.cuts = mia.load_cut_table()

    def test_negative_cross_task_rho_clamps_to_zero_and_tasks_are_independent(self):
        self.assertEqual(pp.clamp_active_rho(-0.0266), 0.0)
        self.assertEqual(pp.clamp_active_rho(-0.3069), 0.0)
        self.assertEqual(pp.clamp_active_rho(0.0014), 0.0014)
        task_a = self.pack["tasks"][0]["task_id"]
        task_b = self.pack["tasks"][1]["task_id"]
        judge = self.judges[0]
        across = pp.active_pair_correlation(
            self.pack,
            {"task_id": task_a, "judge": judge, "family": self.seats_list[0].family_group, "target_level": 8},
            {"task_id": task_b, "judge": judge, "family": self.seats_list[0].family_group, "target_level": 8},
        )
        self.assertEqual(across, 0.0)
        bank = pp.active_pack_as_bank(self.pack)
        self.assertEqual(bank["rho_item_within_text"], 0.0014)
        self.assertEqual(bank["rho_item_cross_judge"], 0.0)
        self.assertTrue(all(value >= 0.0 for value in bank["rho_item_matrix"].values()))

    def test_partial_and_full_sets_score_and_se_engine_shrinks(self):
        one = pp.score_active_portfolio(
            self.pack, _ratings_for_tasks(self.pack, self.judges, 1),
            data=self.data, judges=self.judges, rho_cal_by_level=self.data.rho_cal_by_level,
            cuts=self.cuts, lsl=self.cuts["10"]["cut"],
        )
        two = pp.score_active_portfolio(
            self.pack, _ratings_for_tasks(self.pack, self.judges, 2),
            data=self.data, judges=self.judges, rho_cal_by_level=self.data.rho_cal_by_level,
            cuts=self.cuts, lsl=self.cuts["10"]["cut"],
        )
        full = pp.score_active_portfolio(
            self.pack, _ratings_for_tasks(self.pack, self.judges, 20),
            data=self.data, judges=self.judges, rho_cal_by_level=self.data.rho_cal_by_level,
            cuts=self.cuts, lsl=self.cuts["10"]["cut"],
        )
        self.assertTrue(one["scored"] and two["scored"] and full["scored"])
        self.assertEqual(one["n_scored_tasks"], 1)
        self.assertEqual(two["n_scored_tasks"], 2)
        self.assertEqual(full["n_scored_tasks"], 20)
        self.assertIsInstance(one["theta_hat"], float)
        self.assertIsInstance(full["se"], float)
        self.assertLess(full["se_engine"], one["se_engine"])
        self.assertLess(full["se_target"], one["se_target"])
        self.assertGreater(full["var_engine"], 0.0)
        self.assertGreaterEqual(full["var_judge_cal"], 0.0)
        self.assertGreaterEqual(full["var_item_cal"], 0.0)
        # Shared calibration variance stays an honest floor and is not divided by task count.
        self.assertGreater(full["var_judge_cal"], one["var_judge_cal"] * 0.4)
        self.assertGreater(full["var_item_cal"], 0.0)
        self.assertGreater(full["se_target"], math.sqrt(full["var_judge_cal"] + full["var_item_cal"]) * 0.99)
        self.assertIsNotNone(one["ci_80"] and one["ci_95"] and one["ci_99"])
        self.assertFalse(one["capability"]["available"])
        self.assertTrue(two["capability"]["available"])
        self.assertTrue(full["capability"]["available"])

    def test_each_task_uses_its_own_delta_and_se_delta(self):
        ratings = _ratings_for_tasks(self.pack, self.judges, 3)
        scored = pp.score_active_portfolio(
            self.pack, ratings, data=self.data, judges=self.judges,
            rho_cal_by_level=self.data.rho_cal_by_level, cuts=self.cuts,
        )
        by_id = {task["task_id"]: task for task in self.pack["tasks"]}
        seats_by_level = pp._seats_by_level(self.data, self.judges, [8, 9, 10, 11, 12])
        prepared = pp.prepare_active_reads(self.pack, ratings, seats_by_level)
        self.assertTrue(prepared)
        for read in prepared:
            task = by_id[read["task_id"]]
            self.assertEqual(read["delta_i"], task["delta_i"])
            self.assertEqual(read["se_delta_i"], task["se_delta_i"])
            self.assertEqual(read["target_level"], task["target_level"])
        self.assertGreater(scored["var_item_cal"], 0.0)

    def test_taguchi_capability_on_active_task_responses(self):
        lsl = self.cuts["10"]["cut"]
        scored = pp.score_active_portfolio(
            self.pack, _ratings_for_tasks(self.pack, self.judges[:3], 6, category_cycle=(2, 4, 5, 3, 6, 4)),
            data=self.data, judges=self.judges, rho_cal_by_level=self.data.rho_cal_by_level,
            cuts=self.cuts, lsl=lsl,
        )
        cap = scored["capability"]
        rows = [row for row in scored["per_task"] if row.get("n_reads") and row.get("theta_t") is not None]
        self.assertGreaterEqual(len(rows), 2)
        expected = pp.compute_capability(
            [{"theta_t": row["theta_t"], "se_engine_t": row["se_engine_t"]} for row in rows],
            lsl=lsl,
        )
        self.assertEqual(cap["available"], expected["available"])
        if cap["available"]:
            self.assertAlmostEqual(cap["lsl"], lsl, places=12)
            self.assertAlmostEqual(cap["cpl"], expected["cpl"], places=12)
            self.assertAlmostEqual(cap["cpm"], expected["cpm"], places=12)
            self.assertAlmostEqual(cap["cpl_measurement_adjusted"], expected["cpl_measurement_adjusted"], places=12)
            self.assertAlmostEqual(cap["taguchi_shortfall_loss"], expected["taguchi_shortfall_loss"], places=12)
            self.assertAlmostEqual(cap["cpl_ci_95"][0], expected["cpl"] - Z_95 * expected["se_cpl"], places=12)
            self.assertIsInstance(cap["cpl"], float)
            self.assertNotIn("pass", cap)
            self.assertNotIn("fail", cap)
            self.assertNotIn("certified", cap)
        bare = pp.score_active_portfolio(
            self.pack, _ratings_for_tasks(self.pack, self.judges, 3),
            data=self.data, judges=self.judges, cuts=self.cuts,
        )
        self.assertFalse(bare["capability"]["available"])

    def test_import_json_keyed_by_task_id(self):
        payload = {
            "responses": {
                "MHC-ACT-L08-01": "Step chain answer.",
                "MHC-ACT-L09-02": "Concrete coordination answer.",
            },
            "ratings": [
                {"task_id": "MHC-ACT-L08-01", "judge": self.judges[0], "category": 4},
            ],
        }
        parsed = pp.parse_active_import(payload, self.pack)
        self.assertEqual(parsed["responses"]["MHC-ACT-L08-01"], "Step chain answer.")
        self.assertEqual(parsed["ratings"][0]["category"], 4)

    def test_deterministic_offline_and_no_network_imports(self):
        ratings = _ratings_for_tasks(self.pack, self.judges, 4)
        first = pp.score_active_portfolio(
            self.pack, ratings, data=self.data, judges=self.judges, cuts=self.cuts, lsl=-1.3,
        )
        second = pp.score_active_portfolio(
            self.pack, ratings, data=self.data, judges=self.judges, cuts=self.cuts, lsl=-1.3,
        )
        self.assertEqual(first["theta_hat"], second["theta_hat"])
        self.assertEqual(first["se_target"], second["se_target"])
        for rel in ("aim/deploy/mhc_active_tasks.py", "aim/deploy/portfolio_pooling.py"):
            source = (TREE / rel).read_text(encoding="utf-8")
            tree = ast.parse(source)
            banned = {"urllib", "http", "socket", "requests", "http.client"}
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], banned)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertNotIn(node.module.split(".")[0], banned)
            self.assertNotIn("urlopen", source)


if __name__ == "__main__":
    unittest.main()
