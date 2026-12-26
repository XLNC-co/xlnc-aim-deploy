# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Offline unit tests for the additive Dual MCpk engine and .aimpack schema."""
from __future__ import annotations

import json
import math
import random
import tempfile
import unittest
from pathlib import Path

from aim.deploy.dual_mcpk import (
    DEFAULT_ACTIVE_TOP_K,
    FAIL_CIV,
    FAIL_DIF_P_NOT_STORED,
    FAIL_DIF_SIG,
    FAIL_HIGH_MNSQ,
    FAIL_PCA,
    FAIL_PTMEA,
    FAIL_Q3,
    FLAG_DIF_MAG_NOT_SIG,
    FLAG_DIF_P_NOT_STORED,
    FLAG_FIT_SD_FALLBACK,
    FLAG_LOW_PTMEA_DISCLOSED,
    FLAG_MCPK_NOT_ESTIMABLE,
    FLAG_MCPK_PARTIAL,
    FLAG_Q3_NA,
    LIMIT_DIF_LOGIT,
    LN_1_5,
    MODE_ESTIMATION,
    MODE_HYPOTHESIS_TESTING,
    MODE_MAXIMUM_INFORMATION,
    SCHEMA_ID,
    SHIPPED_SCHEMA_SHA256,
    STATUS_ADMISSIBLE,
    STATUS_HELD,
    STATUS_NOT_ADMISSIBLE,
    STOP_STATUS_CONTINUE,
    STOP_STATUS_DECIDED,
    STOP_STATUS_HELD,
    STOP_STATUS_UNDETERMINED,
    Z_95,
    Z_99,
    DualMcpkError,
    DualMcpkSchemaError,
    IsomorphicTwin,
    ItemMetrics,
    JudgeCandidate,
    RoutingItem,
    SessionState,
    compute_c_civ,
    compute_c_dif,
    compute_c_fit_one_sided,
    compute_c_loc,
    compute_c_q3,
    effective_fisher_information,
    evaluate_item_mcpk,
    evaluate_stopping_rule,
    extract_dual_mcpk_pack_items,
    item_fisher_information,
    load_aimpack_with_dual_mcpk,
    load_dual_mcpk_item_schema,
    select_disjoint_judge,
    select_next_item,
    sprt_bounds,
    sprt_expected_information,
    sprt_llr_increment,
    validate_dual_mcpk_item_metadata,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestMcpkItemCalculator(unittest.TestCase):
    def test_closed_form_components_and_composite(self) -> None:
        m = ItemMetrics(
            item_id="SYN-ITEM-01",
            se_delta_i=0.074,
            infit_mnsq=1.05,
            outfit_mnsq=1.10,
            sd_ln_infit=0.05,
            sd_ln_outfit=0.06,
            dif_worst_abs_delta=0.09,
            dif_worst_se=0.08,
            dif_worst_p=0.40,
            civ_worst_abs_delta=0.05,
            civ_worst_se=0.07,
            q3_ref=0.15,
            q3_n_units=180,
            r_ptmea=0.72,
        )
        res = evaluate_item_mcpk(m)
        self.assertEqual(res.admissibility_status, STATUS_ADMISSIBLE)
        self.assertEqual(res.missing_parts, ())
        self.assertNotIn(FLAG_MCPK_PARTIAL, res.admissibility_flags)

        self.assertAlmostEqual(res.components["c_loc"], 0.50 / (3.0 * 0.074), places=12)
        self.assertAlmostEqual(
            res.components["c_fit_infit"],
            (LN_1_5 - math.log(1.05)) / (3.0 * 0.05),
            places=12,
        )
        self.assertAlmostEqual(
            res.components["c_fit_outfit"],
            (LN_1_5 - math.log(1.10)) / (3.0 * 0.06),
            places=12,
        )
        self.assertAlmostEqual(res.components["c_dif"], (0.30 - 0.09) / (3.0 * 0.08), places=12)
        self.assertAlmostEqual(res.components["c_civ"], (0.25 - 0.05) / (3.0 * 0.07), places=12)
        se_q3 = (1.0 - 0.15 * 0.15) / math.sqrt(179.0)
        self.assertAlmostEqual(res.components["c_q3"], (0.25 - 0.15) / (3.0 * se_q3), places=12)
        self.assertEqual(res.binding_part, "c_q3")
        self.assertAlmostEqual(res.mcpk_item, res.components["c_q3"], places=12)

    def test_low_mnsq_below_0_50_is_acceptable_and_unpenalized(self) -> None:
        c_low, fb_low = compute_c_fit_one_sided(0.35, 0.05)
        c_one, fb_one = compute_c_fit_one_sided(1.00, 0.05)
        self.assertFalse(fb_low)
        self.assertFalse(fb_one)
        self.assertAlmostEqual(c_low, c_one, places=12)
        self.assertAlmostEqual(c_low, LN_1_5 / (3.0 * 0.05), places=12)

        res = evaluate_item_mcpk(
            ItemMetrics(
                item_id="SYN-LOW-MNSQ",
                se_delta_i=0.08,
                infit_mnsq=0.41,
                outfit_mnsq=0.39,
                sd_ln_infit=0.05,
                sd_ln_outfit=0.05,
                q3_ref=-0.05,
                q3_n_units=120,
                r_ptmea=0.80,
            )
        )
        self.assertEqual(res.admissibility_status, STATUS_ADMISSIBLE)
        self.assertTrue(res.low_mnsq_below_0_50)
        self.assertEqual(res.hard_gate_fails, ())
        self.assertIn(FLAG_MCPK_PARTIAL, res.admissibility_flags)

    def test_fit_sd_fallback_and_partial_and_not_estimable(self) -> None:
        res_fb = evaluate_item_mcpk(
            ItemMetrics(
                item_id="SYN-FB",
                se_delta_i=0.08,
                infit_mnsq=1.10,
                n_obs_fit=200,
                r_ptmea=0.60,
            )
        )
        self.assertIn(FLAG_FIT_SD_FALLBACK, res_fb.admissibility_flags)
        self.assertIn(FLAG_Q3_NA, res_fb.admissibility_flags)
        self.assertIn(FLAG_MCPK_PARTIAL, res_fb.admissibility_flags)
        expected_sd = math.sqrt(2.0 / 200.0)
        self.assertAlmostEqual(
            res_fb.components["c_fit_infit"],
            (LN_1_5 - math.log(1.10)) / (3.0 * expected_sd),
            places=12,
        )

        res_empty = evaluate_item_mcpk(ItemMetrics(item_id="SYN-EMPTY"))
        self.assertIsNone(res_empty.mcpk_item)
        self.assertIsNone(res_empty.binding_part)
        self.assertIn(FLAG_MCPK_NOT_ESTIMABLE, res_empty.admissibility_flags)
        self.assertEqual(res_empty.admissibility_status, STATUS_HELD)

    def test_negative_q3_clamped_to_zero_in_c_q3(self) -> None:
        c_neg = compute_c_q3(-0.12, 180)
        c_zero = compute_c_q3(0.0, 180)
        self.assertAlmostEqual(c_neg, c_zero, places=12)
        self.assertAlmostEqual(c_zero, 0.25 / (3.0 / math.sqrt(179.0)), places=12)

    def test_to_metadata_components_rounding(self) -> None:
        res = evaluate_item_mcpk(
            ItemMetrics(item_id="SYN-META", se_delta_i=0.075, infit_mnsq=1.0, sd_ln_infit=0.05)
        )
        meta = res.to_metadata_components(decimals=4)
        self.assertEqual(meta["binding_part"], "c_loc")
        self.assertEqual(meta["c_loc"], round(0.50 / (3.0 * 0.075), 4))
        self.assertIn("c_civ", meta["missing_parts"])


class TestHardAdmissibilityGate(unittest.TestCase):
    def _base(self, **overrides) -> ItemMetrics:
        base = dict(
            item_id="SYN-GATE",
            se_delta_i=0.08,
            infit_mnsq=1.00,
            outfit_mnsq=1.00,
            sd_ln_infit=0.05,
            sd_ln_outfit=0.05,
            dif_worst_abs_delta=0.05,
            dif_worst_se=0.08,
            dif_worst_p=0.50,
            civ_worst_abs_delta=0.05,
            civ_worst_se=0.08,
            q3_ref=0.10,
            q3_n_units=180,
            r_ptmea=0.65,
        )
        base.update(overrides)
        return ItemMetrics(**base)

    def test_high_mnsq_reject(self) -> None:
        res = evaluate_item_mcpk(self._base(outfit_mnsq=1.55))
        self.assertEqual(res.admissibility_status, STATUS_NOT_ADMISSIBLE)
        self.assertIn(FAIL_HIGH_MNSQ, res.hard_gate_fails)
        self.assertLess(res.mcpk_item, 0.0)

    def test_q3_gt_0_25_reject(self) -> None:
        res = evaluate_item_mcpk(self._base(q3_ref=0.26))
        self.assertEqual(res.admissibility_status, STATUS_NOT_ADMISSIBLE)
        self.assertIn(FAIL_Q3, res.hard_gate_fails)
        self.assertLess(res.mcpk_item, 0.0)

    def test_pca_flag_reject(self) -> None:
        res = evaluate_item_mcpk(self._base(pca_multidimensional_flag=True))
        self.assertEqual(res.admissibility_status, STATUS_NOT_ADMISSIBLE)
        self.assertIn(FAIL_PCA, res.hard_gate_fails)

    def test_dif_significant_reject(self) -> None:
        res = evaluate_item_mcpk(self._base(dif_worst_abs_delta=0.35, dif_worst_p=0.002))
        self.assertEqual(res.admissibility_status, STATUS_NOT_ADMISSIBLE)
        self.assertIn(FAIL_DIF_SIG, res.hard_gate_fails)

    def test_dif_magnitude_not_sig_disclosed_and_negative_mcpk_rejects(self) -> None:
        res = evaluate_item_mcpk(self._base(dif_worst_abs_delta=0.35, dif_worst_p=0.04))
        self.assertEqual(res.dif_flag, FLAG_DIF_MAG_NOT_SIG)
        self.assertNotIn(FAIL_DIF_SIG, res.hard_gate_fails)
        self.assertEqual(res.admissibility_status, STATUS_NOT_ADMISSIBLE)
        self.assertLess(res.mcpk_item, 0.0)

    def test_dif_p_not_stored_holds_without_se_or_rejects_with_negative_c_dif(self) -> None:
        res_with_se = evaluate_item_mcpk(
            self._base(dif_worst_abs_delta=0.34, dif_worst_se=0.10, dif_worst_p=None)
        )
        self.assertEqual(res_with_se.admissibility_status, STATUS_NOT_ADMISSIBLE)
        self.assertIn(FAIL_DIF_P_NOT_STORED, res_with_se.hard_gate_fails)
        self.assertIn(FLAG_DIF_P_NOT_STORED, res_with_se.admissibility_flags)

        res_no_se = evaluate_item_mcpk(
            self._base(dif_worst_abs_delta=0.34, dif_worst_se=None, dif_worst_p=None)
        )
        self.assertEqual(res_no_se.admissibility_status, STATUS_HELD)
        self.assertIn(FLAG_DIF_P_NOT_STORED, res_no_se.admissibility_flags)

    def test_civ_reject(self) -> None:
        res = evaluate_item_mcpk(self._base(civ_worst_abs_delta=0.28))
        self.assertEqual(res.admissibility_status, STATUS_NOT_ADMISSIBLE)
        self.assertIn(FAIL_CIV, res.hard_gate_fails)

    def test_ptmea_reject_and_operational_floor_disclosure(self) -> None:
        res_zero = evaluate_item_mcpk(self._base(r_ptmea=0.0))
        self.assertEqual(res_zero.admissibility_status, STATUS_NOT_ADMISSIBLE)
        self.assertIn(FAIL_PTMEA, res_zero.hard_gate_fails)

        res_neg = evaluate_item_mcpk(self._base(r_ptmea=-0.12))
        self.assertEqual(res_neg.admissibility_status, STATUS_NOT_ADMISSIBLE)
        self.assertIn(FAIL_PTMEA, res_neg.hard_gate_fails)

        res_low = evaluate_item_mcpk(self._base(r_ptmea=0.22))
        self.assertEqual(res_low.admissibility_status, STATUS_ADMISSIBLE)
        self.assertIn(FLAG_LOW_PTMEA_DISCLOSED, res_low.admissibility_flags)


class TestAimpackSchemaAndCompatibility(unittest.TestCase):
    def test_shipped_schema_sha256_and_id(self) -> None:
        schema = load_dual_mcpk_item_schema(verify_sha256=True)
        self.assertEqual(schema["$id"], SCHEMA_ID)
        self.assertEqual(len(SHIPPED_SCHEMA_SHA256), 64)

        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad_schema.json"
            bad.write_text("{}", encoding="utf-8")
            with self.assertRaises(DualMcpkSchemaError):
                load_dual_mcpk_item_schema(bad, verify_sha256=True)

    def test_validate_valid_passive_and_active_records(self) -> None:
        passive = {
            "item_id": "SYN-PASSIVE-01",
            "facet": {
                "facet_id": "F3",
                "facet_name": "Feedback and Re-Planning Loops",
                "facet_basis": "authored",
                "taxonomy_tags": ["Monitoring"],
            },
            "mcpk_item": 0.0723,
            "mcpk_item_components": {
                "c_loc": 2.2584,
                "c_fit_infit": 2.6515,
                "c_fit_outfit": 2.492,
                "c_dif": 0.7638,
                "c_civ": None,
                "c_q3": 0.0723,
                "binding_part": "c_q3",
                "missing_parts": ["c_civ"],
            },
            "q3_neighbors": [
                {"item_id": "SYN-PASSIVE-02", "q3_within": 0.12, "same_boundary": True}
            ],
            "admissibility_status": "ADMISSIBLE",
            "admissibility_flags": ["MCPK_PARTIAL"],
        }
        active = {
            "item_id": "SYN-ACTIVE-01",
            "facet": {"facet_id": "F2", "facet_basis": "inferred"},
            "mcpk_item": 0.0191,
            "q3_neighbors": [{"item_id": "SYN-ACTIVE-02", "q3_within": 0.18}],
            "admissibility_status": "ADMISSIBLE",
            "isomorphic_group_id": "SYN-ACTIVE-01",
        }
        self.assertEqual(validate_dual_mcpk_item_metadata(passive)["item_id"], "SYN-PASSIVE-01")
        self.assertEqual(validate_dual_mcpk_item_metadata(active)["isomorphic_group_id"], "SYN-ACTIVE-01")

    def test_validate_rejects_malformed_records(self) -> None:
        base = {
            "item_id": "SYN-1",
            "facet": {"facet_id": "F1"},
            "mcpk_item": 0.25,
            "q3_neighbors": [],
            "admissibility_status": "ADMISSIBLE",
        }
        for bad in (
            {k: v for k, v in base.items() if k != "q3_neighbors"},
            {**base, "facet": {"facet_id": "F99"}},
            {**base, "mcpk_item": float("nan")},
            {**base, "admissibility_status": "UNKNOWN"},
            {**base, "q3_neighbors": [{"item_id": "X", "q3_within": "bad"}]},
        ):
            with self.assertRaises(DualMcpkSchemaError):
                validate_dual_mcpk_item_metadata(bad)

    def test_backward_compatibility_with_shipped_mhc_packs(self) -> None:
        for rel in (
            "data/mhc_passive_narrowband_v1.1.json",
            "data/mhc_active_cat_v1.json",
            "data/mhc_canonical_items_v1.json",
            "data/mhc_active_tasks_v1.json",
        ):
            path = REPO_ROOT / rel
            items = load_aimpack_with_dual_mcpk(path, strict=False)
            self.assertGreater(len(items), 0, f"Expected items from {rel}")
            self.assertTrue(all(not it.has_dual_mcpk_metadata for it in items))

        with self.assertRaises(DualMcpkSchemaError):
            load_aimpack_with_dual_mcpk(
                REPO_ROOT / "data/mhc_passive_narrowband_v1.1.json", strict=True
            )

    def test_additive_pack_loads_dual_mcpk_fields(self) -> None:
        doc = {
            "schema": "aim.deploy.example_pack.v1",
            "items": [
                {
                    "item_id": "SYN-A",
                    "delta_i": 0.5,
                    "se_delta_i": 0.08,
                    "target_boundary": "9|10",
                    "facet": {"facet_id": "F3", "facet_basis": "authored"},
                    "mcpk_item": 0.42,
                    "q3_neighbors": [{"item_id": "SYN-B", "q3_within": 0.14}],
                    "admissibility_status": "ADMISSIBLE",
                    "isomorphic_group_id": "GRP-1",
                }
            ],
        }
        items = extract_dual_mcpk_pack_items(doc, strict=True)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0].has_dual_mcpk_metadata)
        self.assertEqual(items[0].facet_id, "F3")
        self.assertAlmostEqual(items[0].q3_with("SYN-B"), 0.14)


class TestDualRoutingSelector(unittest.TestCase):
    def test_hypothesis_testing_vs_maximum_information_modes(self) -> None:
        pool = [
            RoutingItem("I-CUT", delta_i=1.0, se_delta_i=0.08, mcpk_item=0.50, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
            RoutingItem("I-HAT", delta_i=-1.5, se_delta_i=0.08, mcpk_item=0.50, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
            RoutingItem("I-BAD", delta_i=1.0, se_delta_i=0.05, mcpk_item=-0.20, admissibility_status=STATUS_NOT_ADMISSIBLE, facet_id="F1"),
        ]
        sess = SessionState()
        sel_cut = select_next_item(pool, sess, mode=MODE_HYPOTHESIS_TESTING, theta_cut=1.0)
        sel_hat = select_next_item(pool, sess, mode=MODE_MAXIMUM_INFORMATION, theta_hat=-1.5)
        self.assertEqual(sel_cut.item.item_id, "I-CUT")
        self.assertEqual(sel_hat.item.item_id, "I-HAT")

    def test_95_percent_tie_break_band_uses_mcpk_item_then_se_then_id(self) -> None:
        # At theta = 0.0, delta=0.0 gives I=0.25; delta=0.35 gives I=0.2425 >= 0.95*0.25=0.2375
        pool = [
            RoutingItem("I-PEAK-LOW-MCPK", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.10, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
            RoutingItem("I-NEAR-HIGH-MCPK", delta_i=0.35, se_delta_i=0.09, mcpk_item=0.80, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
            RoutingItem("I-FAR-VERY-HIGH-MCPK", delta_i=1.50, se_delta_i=0.05, mcpk_item=2.00, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
        ]
        sel = select_next_item(pool, SessionState(), mode=MODE_HYPOTHESIS_TESTING, theta_cut=0.0)
        self.assertEqual(sel.item.item_id, "I-NEAR-HIGH-MCPK")
        self.assertEqual(sel.tie_band_item_ids, ("I-NEAR-HIGH-MCPK", "I-PEAK-LOW-MCPK"))

        # Exact tie on MCpk_item -> smaller se_delta_i, then byte-order item_id
        tie_pool = [
            RoutingItem("ITEM-B", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.50, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
            RoutingItem("ITEM-A", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.50, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
            RoutingItem("ITEM-C", delta_i=0.0, se_delta_i=0.07, mcpk_item=0.50, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
        ]
        sel_tie = select_next_item(tie_pool, SessionState(), mode=MODE_HYPOTHESIS_TESTING, theta_cut=0.0)
        self.assertEqual(sel_tie.item.item_id, "ITEM-C")
        self.assertEqual(sel_tie.tie_band_item_ids, ("ITEM-C", "ITEM-A", "ITEM-B"))

    def test_stateful_q3_exclusion_and_continuous_discount(self) -> None:
        i1 = RoutingItem("I1", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.60, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1")
        i_excl = RoutingItem(
            "I-EXCL", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.99,
            admissibility_status=STATUS_ADMISSIBLE, facet_id="F1",
            q3_neighbors={"I1": 0.28},
        )
        i_disc = RoutingItem(
            "I-DISC", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.90,
            admissibility_status=STATUS_ADMISSIBLE, facet_id="F1",
            q3_neighbors={"I1": 0.24},
        )
        i_clean = RoutingItem(
            "I-CLEAN", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.50,
            admissibility_status=STATUS_ADMISSIBLE, facet_id="F1",
            q3_neighbors={"I1": -0.05},
        )
        sess = SessionState()
        sess.record_administration(i1)

        raw = item_fisher_information(i_disc, 0.0)
        eff = effective_fisher_information(raw, i_disc, sess.administered_items)
        self.assertAlmostEqual(eff, raw / 1.24, places=12)

        sel = select_next_item([i1, i_excl, i_disc, i_clean], sess, mode=MODE_HYPOTHESIS_TESTING, theta_cut=0.0)
        # I-EXCL is excluded (0.28 > 0.25); I-DISC is discounted to 1/1.24 = 0.806 < 0.95 of I-CLEAN
        self.assertEqual(sel.item.item_id, "I-CLEAN")

    def test_f1_f6_facet_balance(self) -> None:
        pool = [
            RoutingItem("F1-A", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.90, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
            RoutingItem("F1-B", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.85, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1"),
            RoutingItem("F4-A", delta_i=0.2, se_delta_i=0.08, mcpk_item=0.40, admissibility_status=STATUS_ADMISSIBLE, facet_id="F4"),
        ]
        sess = SessionState()
        first = select_next_item(pool, sess, mode=MODE_HYPOTHESIS_TESTING, theta_cut=0.0)
        self.assertEqual(first.item.item_id, "F1-A")
        sess.record_administration(first.item)

        second = select_next_item(pool, sess, mode=MODE_HYPOTHESIS_TESTING, theta_cut=0.0)
        self.assertTrue(second.facet_balance_applied)
        self.assertEqual(second.item.item_id, "F4-A")

    def test_disjoint_judge_pairing_and_unavailable_skip(self) -> None:
        judges = [
            JudgeCandidate("J-OFFLINE", mcpk_judge=0.99, available=False),
            JudgeCandidate("J-TOP", mcpk_judge=0.80, available=True),
            JudgeCandidate("J-SECOND", mcpk_judge=0.60, available=True),
        ]
        item1 = RoutingItem("I1", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.5, admissibility_status=STATUS_ADMISSIBLE, facet_id="F2", boundary="9|10")
        item2 = RoutingItem("I2", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.5, admissibility_status=STATUS_ADMISSIBLE, facet_id="F2", boundary="10|11")
        sess = SessionState()

        j1, disjoint1 = select_disjoint_judge(item1, judges, sess)
        self.assertEqual(j1.judge_id, "J-TOP")
        self.assertTrue(disjoint1)
        sess.record_administration(item1, judge_id=j1.judge_id)

        # J-TOP already scored facet F2 -> J-SECOND selected for disjointness
        j2, disjoint2 = select_disjoint_judge(item2, judges, sess)
        self.assertEqual(j2.judge_id, "J-SECOND")
        self.assertTrue(disjoint2)
        sess.record_administration(item2, judge_id=j2.judge_id)

        # Both available judges now scored F2 -> falls back to highest MCpk (J-TOP)
        item3 = RoutingItem("I3", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.5, admissibility_status=STATUS_ADMISSIBLE, facet_id="F2", boundary="11|12")
        j3, disjoint3 = select_disjoint_judge(item3, judges, sess)
        self.assertEqual(j3.judge_id, "J-TOP")
        self.assertFalse(disjoint3)

    def test_active_cat_top_k_and_isomorphic_twin_exposure_control(self) -> None:
        twins = (
            IsomorphicTwin("P1-TWIN-PASS", drift_abs_delta=0.18),
            IsomorphicTwin("P1-TWIN-FAIL", drift_abs_delta=0.45),
        )
        pool = [
            RoutingItem("P1", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.90, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1", isomorphic_group_id="G1", isomorphic_twins=twins),
            RoutingItem("P2", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.80, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1", isomorphic_group_id="G2"),
            RoutingItem("P3", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.70, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1", isomorphic_group_id="G3"),
            RoutingItem("P4", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.10, admissibility_status=STATUS_ADMISSIBLE, facet_id="F1", isomorphic_group_id="G4"),
        ]
        chosen_items = set()
        chosen_surfaces = set()
        rng = random.Random(42)
        for _ in range(80):
            sel = select_next_item(
                pool,
                SessionState(),
                mode=MODE_MAXIMUM_INFORMATION,
                theta_hat=0.0,
                active_cat=True,
                top_k=DEFAULT_ACTIVE_TOP_K,
                rng=rng,
            )
            chosen_items.add(sel.item.item_id)
            if sel.item.item_id == "P1":
                chosen_surfaces.add(sel.administered_surface_id)

        self.assertEqual(chosen_items, {"P1", "P2", "P3"})
        self.assertNotIn("P4", chosen_items)
        self.assertEqual(chosen_surfaces, {"P1", "P1-TWIN-PASS"})
        self.assertNotIn("P1-TWIN-FAIL", chosen_surfaces)

        # Administering G1 excludes another item sharing isomorphic_group_id="G1"
        sess = SessionState()
        sess.record_administration(pool[0])
        sibling = RoutingItem("P1-SIB", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.95, admissibility_status=STATUS_ADMISSIBLE, facet_id="F2", isomorphic_group_id="G1")
        sel_after = select_next_item([sibling], sess, mode=MODE_MAXIMUM_INFORMATION, theta_hat=0.0, active_cat=True)
        self.assertIsNone(sel_after)

    def test_sprt_helpers_and_pcm_information(self) -> None:
        thresholds = (-2.0, -1.0, 0.0, 1.0, 2.0)
        inc_hi = sprt_llr_increment(5, theta_cut=0.0, delta_indiff=0.25, thresholds=thresholds)
        inc_lo = sprt_llr_increment(0, theta_cut=0.0, delta_indiff=0.25, thresholds=thresholds)
        self.assertGreater(inc_hi, 0.0)
        self.assertLess(inc_lo, 0.0)

        exp_info = sprt_expected_information(0.0, 0.25, thresholds)
        self.assertGreater(exp_info, 0.0)

        lo, hi = sprt_bounds(0.01, 0.01)
        self.assertLess(lo, 0.0)
        self.assertGreater(hi, 0.0)
        self.assertAlmostEqual(hi, -lo, places=12)


class TestStoppingRules(unittest.TestCase):
    def test_classification_99_ci_clears_cut_with_combined_se(self) -> None:
        # combined_se = hypot(0.12, 0.09) = 0.15; 2.575829 * 0.15 = 0.3864
        dec_clear = evaluate_stopping_rule(
            mode=MODE_HYPOTHESIS_TESTING,
            theta_hat=1.50,
            se_theta=0.12,
            theta_cut=1.00,
            se_cut=0.09,
            confidence=0.99,
        )
        self.assertTrue(dec_clear.should_stop)
        self.assertEqual(dec_clear.status, STOP_STATUS_DECIDED)
        self.assertEqual(dec_clear.decision, "ABOVE_CUT")
        self.assertAlmostEqual(dec_clear.achieved_combined_se, 0.15, places=12)

        # Within 99% CI -> continue
        dec_cont = evaluate_stopping_rule(
            mode=MODE_HYPOTHESIS_TESTING,
            theta_hat=1.20,
            se_theta=0.12,
            theta_cut=1.00,
            se_cut=0.09,
            confidence=0.99,
        )
        self.assertFalse(dec_cont.should_stop)
        self.assertEqual(dec_cont.status, STOP_STATUS_CONTINUE)

    def test_estimation_se_target_stop(self) -> None:
        dec = evaluate_stopping_rule(
            mode=MODE_ESTIMATION,
            theta_hat=0.40,
            se_theta=0.18,
            se_target=0.20,
        )
        self.assertTrue(dec.should_stop)
        self.assertEqual(dec.status, STOP_STATUS_DECIDED)
        self.assertEqual(dec.stop_reason, "SE_TARGET_MET")

    def test_cost_and_latency_caps_return_undetermined_or_held(self) -> None:
        dec_usd = evaluate_stopping_rule(
            mode=MODE_HYPOTHESIS_TESTING,
            theta_hat=1.05,
            se_theta=0.20,
            theta_cut=1.00,
            se_cut=0.10,
            cumulative_cost_usd=0.50,
            max_usd=0.50,
        )
        self.assertTrue(dec_usd.should_stop)
        self.assertEqual(dec_usd.status, STOP_STATUS_UNDETERMINED)
        self.assertEqual(dec_usd.stop_reason, "MAX_USD_REACHED")
        self.assertIsNone(dec_usd.decision)
        self.assertAlmostEqual(dec_usd.achieved_combined_se, math.hypot(0.20, 0.10), places=12)

        dec_lat = evaluate_stopping_rule(
            mode=MODE_HYPOTHESIS_TESTING,
            theta_hat=1.05,
            se_theta=0.20,
            theta_cut=1.00,
            se_cut=0.10,
            elapsed_latency_ms=5000.0,
            max_latency_ms=4000.0,
            withhold_decision=True,
        )
        self.assertTrue(dec_lat.should_stop)
        self.assertEqual(dec_lat.status, STOP_STATUS_HELD)
        self.assertEqual(dec_lat.stop_reason, "MAX_LATENCY_MS_REACHED")
        self.assertIsNone(dec_lat.decision)

    def test_failed_reads_do_not_count_toward_max_calls(self) -> None:
        item = RoutingItem("I1", delta_i=0.0, se_delta_i=0.08, mcpk_item=0.5, admissibility_status=STATUS_ADMISSIBLE)
        sess = SessionState()
        sess.record_administration(item, judge_id="J1", succeeded=False)
        sess.record_administration(item, judge_id="J2", succeeded=False)
        self.assertEqual(sess.valid_calls, 0)
        self.assertEqual(sess.failed_calls, 2)

        dec = evaluate_stopping_rule(
            mode=MODE_ESTIMATION,
            theta_hat=0.0,
            se_theta=0.40,
            se_target=0.20,
            valid_calls=sess.valid_calls,
            max_calls=2,
        )
        self.assertFalse(dec.should_stop)
        self.assertEqual(dec.status, STOP_STATUS_CONTINUE)

    def test_sprt_stopping_rule(self) -> None:
        dec = evaluate_stopping_rule(
            mode=MODE_HYPOTHESIS_TESTING,
            theta_hat=1.05,
            se_theta=0.30,
            theta_cut=1.00,
            se_cut=0.10,
            cumulative_llr=5.0,
            sprt_alpha=0.01,
            sprt_beta=0.01,
        )
        self.assertTrue(dec.should_stop)
        self.assertEqual(dec.status, STOP_STATUS_DECIDED)
        self.assertEqual(dec.stop_reason, "SPRT_UPPER_BOUND")
        self.assertEqual(dec.decision, "ABOVE_CUT")


if __name__ == "__main__":
    unittest.main()
