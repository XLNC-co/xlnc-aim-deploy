"""CLI tests of aim.deploy.tools.compare_same_panel. Standard library unittest only; local files, no network."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

from aim.deploy import local_packs as LP  # noqa: E402
from aim.deploy import run_record as RR  # noqa: E402
from aim.deploy import seat_scoring as ss  # noqa: E402
from aim.deploy.calibration_age import utc_now  # noqa: E402
from aim.deploy.pack_select import load_seat_data  # noqa: E402
from pack_fixtures import build_tree  # noqa: E402

DEFAULT_PACK = "cal_2027_01_b9offset_only_r5"
RHO = {"by_level": {"10": 0.538}, "source": "pack_manifest"}


def res(loc, weights=(1 / 3, 1 / 3, 1 / 3)):
    return {"schema": "aim.deploy.seat_result.v1", "scored": True, "refusal": None, "location": loc, "se_engine": 0.42,
            "level_named_by_caller": 10, "calibration_version": "v2", "table_sha256": "1976", "units": "logit",
            "judges": [{"identity": i, "weight": w, "seat_se": 0.382, "role": "NEW_IDENTITY", "family_group": i,
                        "information": 3.0, "n_ratings": 4} for i, w in zip("abc", weights)]}


class SamePanelCliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = self.tmp / "store"
        self.env = dict(os.environ, AIM_PACKS_DIR=str(self.store))

    def run_cli(self, doc, fmt="json"):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(doc, fh)
            path = fh.name
        cp = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.compare_same_panel", "--comparison", path,
                             "--format", fmt], cwd=str(TREE), capture_output=True, text=True, env=self.env)
        Path(path).unlink()
        return cp.returncode, cp.stdout

    def base(self, **kw):
        o = {"schema": "aim.deploy.same_panel_comparison_order.v1", "a": res(0.5), "b": res(0.2), "rho_cal": RHO}
        o.update(kw)
        return o

    def test_cli_default_json_disclosure(self):
        rc, out = self.run_cli(self.base())
        self.assertEqual(rc, 0, out)
        d = json.loads(out)
        self.assertEqual(d["weights_policy"], "propagate_difference")
        self.assertEqual(d["engine_se_mode"], "pr2_corrected")
        self.assertIn("rho_e = 0.643, 95% CI [0.502, 0.752]", out)
        self.assertIn("mean -0.116, 95% CI [-0.294, 0.072]", out)

    def test_cli_default_text_disclosure(self):
        rc, out = self.run_cli(self.base(), fmt="text")
        self.assertEqual(rc, 0, out)
        self.assertIn("rho_e = 0.643", out)
        self.assertIn("-0.116", out)
        self.assertIn("Weights policy: propagate_difference", out)

    def test_cli_weights_differ_default_propagates(self):
        rc, out = self.run_cli(self.base(b=res(0.2, (0.5, 0.25, 0.25))))
        self.assertEqual(rc, 0, out)
        d = json.loads(out)
        self.assertFalse(d["seat_term_cancelled"])
        self.assertGreater(d["seat_residual_variance"], 0.0)

    def test_cli_strict_weights_refuses(self):
        rc, out = self.run_cli(self.base(b=res(0.2, (0.5, 0.25, 0.25)), weights_policy="strict_weights"))
        self.assertEqual(rc, 3, out)
        self.assertEqual(json.loads(out)["refusal"]["code"], "WEIGHTS_MISMATCH")

    def scored(self, pack_id=DEFAULT_PACK, store=None):
        """Two results of one four-judge panel at L10, scored as distinct items: the red-team example."""
        data = load_seat_data(pack_id=pack_id, store_dir=store)
        seats = sorted((s for (_i, level), s in data.seats.items() if level == 10 and s.severity_se is not None),
                       key=lambda s: s.rank_within_order)[:4]
        docs = []
        for categories in ((5, 6, 4), (3, 5, 4)):
            seat_order = {"schema": ss.ORDER_SCHEMA, "level": 10, "ratings_are": "distinct_items",
                          "ratings": [{"identity": s.identity, "category": c} for s in seats for c in categories]}
            docs.append((seat_order, json.loads(ss.dumps_document(ss.score_order_document(seat_order, data=data)))))
        return data, docs

    def pair(self, docs, **kw):
        return dict({"schema": "aim.deploy.same_panel_comparison_order.v1", "a": docs[0], "b": docs[1]}, **kw)

    def test_default_pack_supplies_rho_cal(self):
        _data, ((_oa, a), (_ob, b)) = self.scored()
        rc, out = self.run_cli(self.pair((a, b)))
        d = json.loads(out)
        self.assertEqual(rc, 0, out)
        self.assertFalse(d["seat_term_cancelled"])
        self.assertEqual((d["rho_cal_source"], d["rho_cal_used"]), ("pack", 0.501))
        self.assertEqual((d["pack_id"], d["calibration_age"]["pack_id"]), (DEFAULT_PACK, DEFAULT_PACK))
        self.assertAlmostEqual(d["se_delta"], 0.7328432336879572, places=9)
        self.assertIn("assumed repeat calls", out)

    def test_distinct_items_are_honored_from_the_order_and_from_run_records(self):
        data, ((order_a, a), (order_b, b)) = self.scored()
        self.assertNotIn("ratings_are", a)
        typed = {"by_level": {"10": 0.501}}
        rc, out = self.run_cli(self.pair((a, b), rho_cal=typed,
                                         ratings_are={"a": "distinct_items", "b": "distinct_items"}))
        self.assertEqual(rc, 0, out)
        self.assertAlmostEqual(json.loads(out)["se_delta"], 0.5512078715211672, places=9)
        self.assertNotIn("assumed", out)
        records = [RR.build_record(order=o, result=r, data=data, pack_id=None, ratings_source="supplied",
                                   inputs=[RR.input_entry(json.dumps(o), RR.KIND_ORDER)], started=utc_now())
                   for o, r in ((order_a, a), (order_b, b))]
        rc, out = self.run_cli(self.pair(records))
        self.assertEqual(rc, 0, out)
        self.assertAlmostEqual(json.loads(out)["se_delta"], 0.5512078715211672, places=9)
        self.assertEqual(json.loads(out)["ratings_are"]["b"], [{"value": "distinct_items", "source": "record"}])

    def test_typed_table_reports_caller_and_fills_pack_id(self):
        _data, ((_oa, a), (_ob, b)) = self.scored()
        rc, out = self.run_cli(self.pair((a, b), rho_cal={"by_level": {"10": 0.3}}))
        d = json.loads(out)
        self.assertEqual((rc, d.get("rho_cal_source"), d["rho_cal_used"], d["pack_id"]),
                         (0, "caller", 0.3, DEFAULT_PACK))
        rc, out = self.run_cli(self.pair((a, b), rho_cal={"by_level": {"10": 0.3}}), fmt="text")
        self.assertIn("rho_cal_source: caller", out)

    def test_pack_that_is_not_installed_refuses_and_an_installed_local_pack_is_used(self):
        root = self.tmp / "fx"
        build_tree(root, "test_recal_r1", "recal", signed=False)
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        _data, ((_oa, a), (_ob, b)) = self.scored("test_recal_r1", self.store)
        rc, out = self.run_cli(self.pair((a, b)))
        d = json.loads(out)
        self.assertEqual((rc, d.get("pack_id"), d.get("rho_cal_source")), (0, "test_recal_r1", "pack"), out)
        self.assertEqual(d["calibration_age"]["pack_id"], "test_recal_r1")
        self.env["AIM_PACKS_DIR"] = str(self.tmp / "empty")
        rc, out = self.run_cli(self.pair((a, b)))
        self.assertEqual((rc, json.loads(out)["refusal"]["code"]), (3, "PACK_NOT_AVAILABLE"))

    def test_other_shipped_packs_resolve_by_their_own_version_string(self):
        _data, ((_oa, a), (_ob, b)) = self.scored("cal_2027_01_b9offset_only_r4")
        rc, out = self.run_cli(self.pair((a, b)))
        d = json.loads(out)
        self.assertEqual((rc, d.get("pack_id"), d.get("rho_cal_used")),
                         (0, "cal_2027_01_b9offset_only_r4", 0.538), out)
        version = load_seat_data(pack_id="cal_2027_01_l8l12").calibration_version
        a, b = dict(a, calibration_version=version), dict(b, calibration_version=version, judges=a["judges"])
        rc, out = self.run_cli(self.pair((a, b)))
        d = json.loads(out)
        self.assertEqual((rc, d["pack_id"], d["rho_cal_source"]), (0, "cal_2027_01_l8l12", None), out)

    def test_cli_bad_args_exit_64(self):
        cp = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.compare_same_panel"],
                            cwd=str(TREE), capture_output=True, text=True)
        self.assertEqual(cp.returncode, 64)


if __name__ == "__main__":
    unittest.main()
