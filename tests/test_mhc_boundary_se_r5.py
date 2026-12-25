"""Offline tests of the sealed Cal-2027.01 r5 boundary SE artifact and matched-panel reporting."""
import ast
import hashlib
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import cut_se as CSE  # noqa: E402
from aim.deploy import mhc_active_tasks as mat  # noqa: E402
from aim.deploy import mhc_boundary_se_r5 as r5  # noqa: E402
from aim.deploy import mhc_items  # noqa: E402
from aim.deploy import multi_item_adaptive as mia  # noqa: E402
from aim.deploy import portfolio_pooling as pp  # noqa: E402
from aim.deploy import seat_data as sd  # noqa: E402

SHIPPED = TREE / "data" / "mhc_boundary_se_r5_v1.json"
SHIPPED_SHA256 = "20c7317f8de7ab1343f275f60ce2447a1b9b1d7b846cd07f0f3c734a1b07cd9e"
FROZEN_CUT_SE = TREE / "data" / "cut_se_cert_r2.json"
Z_99 = 2.5758293035489004


def _judges(data, level, n=3):
    seats = [
        s for (_i, lv), s in data.seats.items()
        if lv == level and s.seat_scoring == "SCORED" and s.severity_se is not None
    ]
    seats.sort(key=lambda s: (s.rank_within_order, s.identity))
    return seats[:n]


class BoundarySeR5LoaderTests(unittest.TestCase):
    def tearDown(self):
        r5.set_boundary_se_r5_path_override(None)

    def test_shipped_file_sha256_is_byte_exact(self):
        raw = SHIPPED.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), SHIPPED_SHA256)
        self.assertEqual(r5.SHIPPED_SHA256, SHIPPED_SHA256)
        pack = r5.load_boundary_se_r5()
        self.assertEqual(pack["sha256"], SHIPPED_SHA256)
        self.assertEqual(pack["schema"], "aim.deploy.mhc_boundary_se.v1")
        self.assertEqual(pack["artifact_id"], "mhc-boundary-se-r5-v1")
        self.assertEqual(pack["license"], "Apache-2.0")
        self.assertEqual(pack["calibration_pack_id"], "cal_2027_01_b9offset_only_r5")

    def test_tampered_file_is_rejected(self):
        raw = bytearray(SHIPPED.read_bytes())
        raw[-2] = (raw[-2] + 1) % 256
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mhc_boundary_se_r5_v1.json"
            path.write_bytes(bytes(raw))
            r5.set_boundary_se_r5_path_override(path)
            with self.assertRaises(r5.BoundarySeR5Error) as ctx:
                r5.load_boundary_se_r5()
            self.assertIn("sha256", str(ctx.exception).lower())

    def test_all_six_boundaries_and_five_covariance_entries(self):
        pack = r5.load_boundary_se_r5()
        bounds = r5.boundaries(pack)
        self.assertEqual(tuple(bounds), r5.BOUNDARY_KEYS)
        expected = {
            "7|8": ( -2.3316, 0.4822, 0.1192, 0.1072, 0.052),
            "8|9": ( -1.6537, 0.6288, 0.0894, 0.0803, 0.0392),
            "9|10": ( -1.3389, 0.5879, 0.075, 0.0509, 0.0551),
            "10|11": ( -0.6421, 0.4595, 0.0781, 0.0529, 0.0575),
            "11|12": ( 0.3596, 0.3087, 0.1129, 0.0686, 0.0897),
            "12|13": ( 1.809, 0.2831, 0.2147, 0.1893, 0.1013),
        }
        for key, (cut, se_oct, se_r5, boot, jack) in expected.items():
            row = bounds[key]
            self.assertEqual(row["oct25_canonical_bayesian_boundary_logit"], cut)
            self.assertEqual(row["se_cut_oct25_logit"], se_oct)
            self.assertEqual(row["se_cut_r5_logit"], se_r5)
            self.assertEqual(row["boot_se_logit"], boot)
            self.assertEqual(row["panel_jackknife_se_logit"], jack)
        cov = r5.matched_panel_covariance(pack)
        self.assertEqual(tuple(cov), r5.COVARIANCE_LEVELS)
        self.assertEqual(cov["L8"]["primary_boundary"], "8|9")
        self.assertEqual(cov["L12"]["primary_boundary"], "12|13")
        self.assertEqual(cov["L12"]["se_cut_r5_optA"], 0.2147)
        self.assertEqual(cov["L12"]["cov_theta_cut"], 0.021489)
        widths = r5.ci99_half_widths_z2576(pack)
        self.assertEqual(len(widths["active_20task_pack"]), 5)
        self.assertEqual(len(widths["passive_20text_portfolio"]), 5)
        self.assertIn("Exploratory Cal-2027.01 r5", r5.disclosure(pack))

    def test_upper_tail_disclosure_on_12_13(self):
        row = r5.upper_tail_disclosure_12_13()
        self.assertEqual(row["boundary"], "12|13")
        self.assertEqual(row["se_cut"], 0.2147)
        self.assertEqual(row["boot_se"], 0.1893)
        self.assertEqual(row["panel_jackknife_se"], 0.1013)
        self.assertIn("0.2147", row["note"])
        self.assertIn("upper tail", row["note"])
        self.assertIn("not a credential", row["note"])
        self.assertIn("COMMUNITY / UNSIGNED", row["unsigned_note"])

    def test_matched_panel_combined_se_and_ci99(self):
        pack = r5.load_boundary_se_r5()
        cov = pack["matched_panel_covariance"]["L10"]
        report = r5.combined_boundary_report(
            cov["se_theta_frame"], level=10, theta=-0.4, artifact=pack,
        )
        self.assertEqual(report["boundary"], "10|11")
        want_oct = math.sqrt(cov["se_theta_frame"] ** 2 + 0.4595 ** 2)
        self.assertAlmostEqual(report["se_combined_oct25"], want_oct, places=12)
        self.assertAlmostEqual(report["se_combined_r5"], math.sqrt(cov["var_theta_minus_cut"]), places=12)
        self.assertAlmostEqual(report["se_combined_r5"], cov["se_theta_minus_cut"], places=4)
        self.assertAlmostEqual(report["ci99_half_width_r5"], Z_99 * report["se_combined_r5"], places=12)
        self.assertEqual(report["label_r5"], "Cal-2027.01 r5")
        self.assertEqual(report["label_oct25"], "Oct 25 frozen ruler")
        live = r5.combined_boundary_report(0.20, boundary="12|13", theta=1.7, artifact=pack)
        cov12 = pack["matched_panel_covariance"]["L12"]
        want_var = max(0.0, 0.20 ** 2 + 0.2147 ** 2 - 2.0 * cov12["cov_theta_cut"])
        self.assertAlmostEqual(live["se_combined_r5"], math.sqrt(want_var), places=12)
        self.assertEqual(live["upper_tail_disclosure"]["se_cut"], 0.2147)
        floored = r5.r5_matched_panel_combined_se(0.01, 0.01, cov_theta_cut=1.0)
        self.assertEqual(floored, 0.0)

    def test_frozen_oct25_cut_se_and_ladder_are_unchanged(self):
        cuts = CSE.load_cut_se()
        self.assertEqual(cuts.se(10), 0.5879)
        self.assertEqual(cuts.se(11), 0.4595)
        self.assertEqual(cuts.se(12), 0.3087)
        self.assertIsNone(cuts.se(8))
        self.assertEqual(CSE.LADDER_ROWS[10][2], 0.5879)
        self.assertEqual(CSE.DISPLAY_ROWS[13][2], 0.2831)
        digest = hashlib.sha256(FROZEN_CUT_SE.read_bytes()).hexdigest()
        self.assertEqual(
            digest,
            hashlib.sha256((TREE / "data" / "cut_se_cert_r2.json").read_bytes()).hexdigest(),
        )
        table = mia.load_cut_table()
        self.assertEqual(table["10"]["cut_se"], 0.5879)
        self.assertEqual(table["11"]["cut_se"], 0.4595)
        self.assertEqual(table["12"]["cut_se"], 0.3087)

    def test_loader_makes_no_network_imports(self):
        source = (TREE / "aim" / "deploy" / "mhc_boundary_se_r5.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        banned = {"urllib", "http", "socket", "requests", "http.client"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn(alias.name.split(".")[0], banned)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertNotIn(node.module.split(".")[0], banned)
        self.assertNotIn("urlopen", source)
        lowered = source.lower()
        for word in ("pilot", "reasoning complexity", "claude", "anthropic", "certified", "uncertified"):
            self.assertNotIn(word, lowered)


class BoundarySeR5PoolingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.bank = mhc_items.load_item_bank()
        cls.pack = mat.load_active_task_pack()
        cls.level = 10
        cls.seats_list = _judges(cls.data, cls.level, 3)
        cls.seats = {s.identity: s for s in cls.seats_list}
        cls.judges = [s.identity for s in cls.seats_list]
        cls.cuts = mia.load_cut_table()

    def test_portfolio_keeps_oct25_fields_and_adds_r5(self):
        reads = []
        k = 0
        cycle = (3, 4, 5, 4)
        for text_idx in range(2):
            for item in self.bank["items"]:
                for judge in self.judges:
                    reads.append({
                        "text_idx": text_idx,
                        "item_id": item["item_id"],
                        "judge": judge,
                        "category": cycle[k % len(cycle)],
                    })
                    k += 1
        scored = pp.score_portfolio(
            self.bank, self.level, reads, self.seats, self.data.rho_cal_by_level, self.cuts,
            n_texts=2, lsl=self.cuts["10"]["cut"],
        )
        self.assertTrue(scored["scored"])
        self.assertIsNotNone(scored["ci_99"])
        self.assertIsNotNone(scored["se_combined"])
        r5_row = scored["boundary_se_r5"]
        self.assertEqual(r5_row["boundary"], "10|11")
        self.assertEqual(r5_row["sha256"], SHIPPED_SHA256)
        want_oct = math.sqrt(scored["se_target"] ** 2 + r5_row["se_cut_oct25"] ** 2)
        self.assertAlmostEqual(r5_row["se_combined_oct25"], want_oct, places=12)
        self.assertIsInstance(r5_row["se_combined_r5"], float)
        self.assertLessEqual(r5_row["se_combined_r5"], r5_row["se_combined_oct25"] + 1e-12)
        self.assertAlmostEqual(
            r5_row["ci99_half_width_r5"], Z_99 * r5_row["se_combined_r5"], places=12,
        )
        self.assertEqual(scored["upper_tail_disclosure_12_13"]["se_cut"], 0.2147)
        cap = scored["capability"]
        self.assertIn("boundary_se_r5", cap)
        self.assertNotIn("certified", cap)
        self.assertIn("not a credential", cap.get("note") or "")

    def test_active_scales_add_r5_without_changing_taguchi(self):
        ratings = []
        k = 0
        cycle = (2, 4, 5, 3, 6, 4)
        for task in self.pack["tasks"][:6]:
            for judge in self.judges:
                ratings.append({
                    "task_id": task["task_id"],
                    "judge": judge,
                    "category": cycle[k % len(cycle)],
                })
                k += 1
        lsl = self.cuts["10"]["cut"]
        scored = pp.score_active_portfolio(
            self.pack, ratings, data=self.data, judges=self.judges,
            rho_cal_by_level=self.data.rho_cal_by_level, cuts=self.cuts,
            lsl=lsl, fallback_level=10,
        )
        self.assertTrue(scored["scored"])
        self.assertIsNotNone(scored["ci_99"])
        self.assertEqual(scored["boundary_se_r5"]["boundary"], "10|11")
        self.assertEqual(scored["boundary_se_r5"]["label_r5"], "Cal-2027.01 r5")
        cap = scored["capability"]
        rows = [row for row in scored["per_task"] if row.get("n_reads") and row.get("theta_t") is not None]
        expected = pp.compute_capability(
            [{"theta_t": row["theta_t"], "se_engine_t": row["se_engine_t"]} for row in rows],
            lsl=lsl,
        )
        if cap["available"] and expected["available"]:
            self.assertAlmostEqual(cap["cpl"], expected["cpl"], places=12)
            self.assertAlmostEqual(cap["cpm"], expected["cpm"], places=12)
        self.assertEqual(cap["boundary_se_r5"]["se_combined_r5"], scored["se_combined_r5"])
        self.assertIn("not a credential", scored.get("note") or "")

    def test_public_config_view_has_sha_and_disclosure(self):
        view = r5.public_config_view()
        self.assertTrue(view["present"])
        self.assertEqual(view["sha256"], SHIPPED_SHA256)
        self.assertEqual(view["artifact_id"], "mhc-boundary-se-r5-v1")
        self.assertEqual(view["se_cut"]["12|13"]["se_cut_r5"], 0.2147)
        self.assertEqual(view["upper_tail_disclosure_12_13"]["se_cut"], 0.2147)
        self.assertIn("COMMUNITY / UNSIGNED", view["unsigned_note"])
        self.assertIn("not a credential", view["unsigned_note"])


if __name__ == "__main__":
    unittest.main()
