"""CLI tests of aim.deploy.tools.compare_same_panel. Standard library unittest only; local files, no network."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
RHO = {"by_level": {"10": 0.538}, "source": "pack_manifest"}


def res(loc, weights=(1 / 3, 1 / 3, 1 / 3)):
    return {"schema": "aim.deploy.seat_result.v1", "scored": True, "refusal": None, "location": loc, "se_engine": 0.42,
            "level_named_by_caller": 10, "calibration_version": "v2", "table_sha256": "1976", "units": "logit",
            "judges": [{"identity": i, "weight": w, "seat_se": 0.382, "role": "NEW_IDENTITY", "family_group": i,
                        "information": 3.0, "n_ratings": 4} for i, w in zip("abc", weights)]}


class SamePanelCliTests(unittest.TestCase):
    def run_cli(self, doc, fmt="json"):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(doc, fh)
            path = fh.name
        cp = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.compare_same_panel", "--comparison", path,
                             "--format", fmt], cwd=str(TREE), capture_output=True, text=True)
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

    def test_cli_bad_args_exit_64(self):
        cp = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.compare_same_panel"],
                            cwd=str(TREE), capture_output=True, text=True)
        self.assertEqual(cp.returncode, 64)


if __name__ == "__main__":
    unittest.main()
