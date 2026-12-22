"""Tests of same-panel A/B comparison: propagate_difference default, corrected engine SE default, measured rho_e
disclosure, and typed refusals. Standard library unittest only."""
import json
import math
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import rho_cal_se as rc           # noqa: E402
from aim.deploy import same_panel_compare as spc  # noqa: E402

RHO3 = {8: 0.204, 9: 0.458, 10: 0.538, 11: 0.685, 12: 0.385}
RHO_TAB = {"by_level": RHO3, "source": "pack_manifest"}


def judges(weights=(1 / 3, 1 / 3, 1 / 3), info=(3.0, 3.0, 3.0), n=4, roles=("NEW_IDENTITY",) * 3, fams=("f1", "f2", "f3")):
    return [{"identity": i, "weight": w, "seat_se": 0.382, "role": r, "family_group": f, "information": inf, "n_ratings": n}
            for i, w, inf, r, f in zip("abc", weights, info, roles, fams)]


def result(loc=0.0, se_engine=0.42, js=None, level=10, version="v2", **kw):
    doc = {"schema": "aim.deploy.seat_result.v1", "scored": True, "refusal": None, "location": loc,
           "se_engine": se_engine, "level_named_by_caller": level, "calibration_version": version,
           "table_sha256": "1976", "units": "logit", "judges": js or judges()}
    doc.update(kw)
    return doc


def order(a, b, **kw):
    o = {"schema": spc.ORDER_SCHEMA, "a": a, "b": b, "rho_cal": RHO_TAB}
    o.update(kw)
    return o


def corrected_engine_var(level, js, rho_w=0.974):
    info = {j["identity"]: j["information"] for j in js}
    counts = {j["identity"]: j["n_ratings"] for j in js}
    fam = {j["identity"]: j["family_group"] for j in js}
    ids = list(info)
    total = sum(info.values())
    var = sum(info[i] * (1 + (counts[i] - 1) * rho_w) for i in ids)
    for x, i in enumerate(ids):
        for j in ids[x + 1:]:
            rho = spc.RHO_B_CROSS_FAMILY[level]
            if fam[i] == fam[j]:
                rho = max(spc.RHO_B_SAME_FAMILY, rho)
            var += 2 * rho * math.sqrt(counts[i] * info[i]) * math.sqrt(counts[j] * info[j])
    return var / total ** 2


class SamePanelCompareTests(unittest.TestCase):
    def test_default_engine_is_corrected(self):
        d = spc.compare_document(order(result(loc=0.5), result(loc=0.1)))
        self.assertTrue(d["compared"], d)
        self.assertEqual(d["engine_se_mode"], "pr2_corrected")
        ev = corrected_engine_var(10, judges())
        self.assertAlmostEqual(d["se_engine_mean_a"], math.sqrt(ev), places=12)
        self.assertAlmostEqual(d["se_delta"], math.sqrt(2 * ev), places=12)
        self.assertGreater(d["se_delta"], 0.42 * math.sqrt(2))
        i = spc.compare_document(order(result(loc=0.5), result(loc=0.1), engine_se="independence"))
        self.assertAlmostEqual(i["se_delta"], 0.42 * math.sqrt(2), places=12)

    def test_engine_input_missing_refused(self):
        js = judges()
        del js[0]["information"]
        d = spc.compare_document(order(result(js=js), result()))
        self.assertEqual(d["refusal"]["code"], "ENGINE_INPUT_MISSING")

    def test_default_propagate_exact_cancellation_when_weights_match(self):
        d = spc.compare_document(order(result(loc=0.5), result(loc=0.1)))
        self.assertEqual(d["weights_policy"], "propagate_difference")
        self.assertTrue(d["seat_term_cancelled"])
        self.assertEqual(d["seat_residual_variance"], 0.0)
        self.assertAlmostEqual(d["delta"], 0.4, places=12)

    def test_default_propagate_residual_when_weights_differ(self):
        wb = (0.5, 0.25, 0.25)
        d = spc.compare_document(order(result(loc=0.5), result(loc=0.1, js=judges(weights=wb))))
        self.assertTrue(d["compared"], d)
        self.assertEqual(d["weights_policy"], "propagate_difference")
        self.assertFalse(d["seat_term_cancelled"])
        dw = [1 / 3 - 0.5, 1 / 3 - 0.25, 1 / 3 - 0.25]
        s, rho = 0.382, RHO3[10]
        res = sum((x * s) ** 2 for x in dw) + 2 * rho * s * s * (dw[0] * dw[1] + dw[0] * dw[2] + dw[1] * dw[2])
        self.assertAlmostEqual(d["seat_residual_variance"], res, places=12)
        self.assertAlmostEqual(d["se_delta"], math.sqrt(2 * corrected_engine_var(10, judges()) + res), places=12)
        self.assertEqual(d["rho_cal_used"], RHO3[10])

    def test_strict_weights_opt_in_refuses(self):
        d = spc.compare_document(order(result(), result(js=judges(weights=(0.5, 0.25, 0.25))),
                                       weights_policy="strict_weights"))
        self.assertFalse(d["compared"])
        self.assertEqual(d["refusal"]["code"], "WEIGHTS_MISMATCH")
        ok = spc.compare_document(order(result(), result(), weights_policy="strict_weights"))
        self.assertTrue(ok["compared"])

    def test_residual_missing_rho_cal_typed(self):
        o = order(result(), result(js=judges(weights=(0.5, 0.25, 0.25))))
        del o["rho_cal"]
        self.assertEqual(spc.compare_document(o)["refusal"]["code"], "RHO_CAL_MISSING")
        o["rho_cal"] = {"by_level": {"9": 0.4}}
        self.assertEqual(spc.compare_document(o)["refusal"]["code"], "RHO_CAL_MISSING")

    def test_rho_e_disclosure_in_json_and_text(self):
        d = spc.compare_document(order(result(loc=0.5), result(loc=0.1)))
        blob = json.dumps(d)
        for needle in ("rho_e = 0.643", "[0.502, 0.752]", "Mode 1 stop rule stays uncertified", "-0.116",
                       "[-0.294, 0.072]"):
            self.assertIn(needle, blob)
        self.assertEqual(d["rho_e_measured"]["pooled"], 0.643)
        self.assertEqual(d["rho_e_measured"]["ci95"], [0.502, 0.752])
        self.assertEqual(d["rho_e_measured"]["mode1_stop_rule"], "UNCERTIFIED")
        self.assertEqual(d["rho_e_measured"]["cross_family_pair_mean"], -0.116)
        self.assertEqual(d["rho_e_measured"]["cross_family_pair_ci95"], [-0.294, 0.072])
        text = "\n".join(spc.text_lines(d))
        for needle in ("rho_e = 0.643", "[0.502, 0.752]", "-0.116", "[-0.294, 0.072]", "same family group"):
            self.assertIn(needle, text)
        docs = (TREE / "docs" / "SAME_PANEL_COMPARISON.md").read_text()
        for needle in ("rho_e = 0.643, 95% CI [0.502, 0.752]", "mean -0.116, 95% CI [-0.294, 0.072]",
                       "propagate_difference"):
            self.assertIn(needle, docs)
        self.assertIn(rc.SAME_FAMILY_DISCLOSURE, spc.DISCLOSURES)

    def test_refusals(self):
        cases = {
            "LEVEL_MISMATCH": order(result(level=10), result(level=11)),
            "RELEASE_MISMATCH": order(result(), result(version="other")),
            "PANEL_SEATS_MISMATCH": order(result(), result(js=[dict(j, identity="z" + j["identity"]) for j in judges()])),
            "SEAT_VALUES_MISMATCH": order(result(), result(js=[dict(j, seat_se=0.4) for j in judges()])),
            "RESULT_NOT_SCORED": order(result(), {"scored": False, "refusal": {"code": "OUT_OF_GRID"}}),
            "ORDER_MALFORMED": {"schema": "x", "a": result(), "b": result()},
        }
        for code, o in cases.items():
            d = spc.compare_document(o)
            self.assertFalse(d["compared"], code)
            self.assertEqual(d["refusal"]["code"], code)


class RhoCalManifestTests(unittest.TestCase):
    def test_absent_field_gives_none_then_typed_missing(self):
        self.assertIsNone(rc.rho_cal_table_from_manifest({"levels": [8, 9]}))
        js = [{"identity": "j%d" % i, "weight": 1.0 / 3, "seat_se": 0.382, "role": "NEW_IDENTITY",
               "family_group": "f%d" % i} for i in range(3)]
        with self.assertRaises(rc.RhoCalMissing) as cm:
            rc.seat_variance(js, 10, rc.rho_cal_table_from_manifest({}))
        self.assertEqual(cm.exception.code, "RHO_CAL_MISSING")

    def test_manifest_validation_rejects_malformed(self):
        bad = [{"rho_cal_by_level": []}, {"rho_cal_by_level": {}}, {"rho_cal_by_level": {"13": 0.3}},
               {"rho_cal_by_level": {"08": 0.3}}, {"rho_cal_by_level": {"8": -0.1}},
               {"rho_cal_by_level": {"8": 1.2}}, {"rho_cal_by_level": {"8": 0.2}, "levels": [8, 9]}]
        for m in bad:
            with self.assertRaises(rc.RhoCalManifestInvalid, msg=repr(m)):
                rc.validate_manifest_rho_cal(m)


if __name__ == "__main__":
    unittest.main()
