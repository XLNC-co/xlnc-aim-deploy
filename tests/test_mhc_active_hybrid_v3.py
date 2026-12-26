# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Offline tests for the sealed Active MHC v3.0 Hybrid pack, v2 schema, and
additive Two-Tier / Family-Scaled Hybrid Dual MCpk support."""
from __future__ import annotations

import hashlib
import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import dual_mcpk as dm  # noqa: E402
from aim.deploy import mhc_active_hybrid_v3 as hv3  # noqa: E402

SHIPPED_PACK = TREE / "data" / "mhc_active_hybrid_v3.json"
SHIPPED_PACK_SHA256 = "cf843e776686c89482925b39d06ea6b8962b6715b3192c87b015a5920ff83300"
SHIPPED_SCHEMA = TREE / "data" / "schemas" / "aimpack_active_v3_hybrid_v2_schema.json"
SHIPPED_SCHEMA_SHA256 = "125d853aea36ef4da35fca5bf72cbf8b615893b15a0ba7fc5785f60909f83545"

ACTIVE_V1 = TREE / "data" / "mhc_active_cat_v1.json"
ACTIVE_V1_SHA256 = "d0fd1d96ca71e4cd413410d882f627c9ecc3107c9ff98949ff7d0214c70f1f87"
PASSIVE_V3 = TREE / "data" / "mhc_passive_narrowband_v3.json"
PASSIVE_V3_SHA256 = "8d4bfdfd74e3bd9b4a8ed016f7ebba50d71d5554d8174cef80b6d3c94e546aab"
DUAL_V1_SCHEMA = TREE / "data" / "schemas" / "aimpack_dual_mcpk_item_schema.json"
DUAL_V1_SCHEMA_SHA256 = "3080479824ad97e73e0f310eebc589ec1d247b922d84628ef610184a6fb5c858"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestActiveHybridV3LoaderAndSchema(unittest.TestCase):
    def tearDown(self) -> None:
        hv3.set_active_hybrid_v3_path_override(None)

    def test_exact_sha256_pack_and_schema(self) -> None:
        self.assertEqual(_sha(SHIPPED_PACK), SHIPPED_PACK_SHA256)
        self.assertEqual(_sha(SHIPPED_SCHEMA), SHIPPED_SCHEMA_SHA256)

        pack = hv3.load_active_hybrid_v3()
        self.assertEqual(pack["sha256"], SHIPPED_PACK_SHA256)
        self.assertEqual(pack["schema"], "xlnc.aimpack.active_v3_hybrid_bank.v2")
        self.assertEqual(pack["item_schema"], "xlnc.aimpack.active_v3_hybrid.v2")
        self.assertEqual(pack["artifact_id"], "mhc-active-hybrid-v3")
        self.assertEqual(pack["license"], "Apache-2.0")
        self.assertEqual(pack["patent_notice"], "Patent pending")
        self.assertEqual(pack["tier1_count"], 5)
        self.assertEqual(pack["tier2_count"], 60)
        self.assertEqual(pack["certified_strict_count"], 15)

        schema = hv3.load_active_hybrid_v2_schema(check_sha256=True)
        self.assertEqual(schema["$id"], hv3.SCHEMA_ID)

    def test_tamper_rejected_for_pack_and_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_pack = Path(tmp) / "mhc_active_hybrid_v3.json"
            raw = bytearray(SHIPPED_PACK.read_bytes())
            raw[-2] = raw[-2] ^ 0x01 if raw[-2] != 0x20 else 0x21
            bad_pack.write_bytes(bytes(raw))
            with self.assertRaises(hv3.ActiveHybridV3Error):
                hv3.load_active_hybrid_v3(bad_pack)

            bad_schema = Path(tmp) / "aimpack_active_v3_hybrid_v2_schema.json"
            bad_schema.write_text("{}", encoding="utf-8")
            with self.assertRaises(hv3.ActiveHybridV3Error):
                hv3.load_active_hybrid_v2_schema(bad_schema, check_sha256=True)

    def test_typed_accessors_and_v2_schema_validation_all_65_items(self) -> None:
        pack = hv3.load_active_hybrid_v3()
        ruler = hv3.canonical_ruler(pack)
        self.assertEqual(len(ruler["boundaries"]), 6)
        self.assertIn("12|13", ruler["boundaries"])

        link = hv3.family_scale_linking(pack)
        self.assertAlmostEqual(link["a_B"], 2.9937, places=6)
        self.assertAlmostEqual(link["se_a_B"], 0.4715, places=6)
        self.assertAlmostEqual(link["c_B"], 0.1061, places=6)
        self.assertAlmostEqual(link["se_c_B"], 0.1211, places=6)
        self.assertAlmostEqual(link["cov_a_c"], -0.027453, places=8)

        unidim = hv3.unidimensionality(pack)
        self.assertIn("pc1_eigenvalue", unidim)
        gates = hv3.gates_summary(pack)
        self.assertEqual(len(gates), 5)
        replay = hv3.cat_efficiency_replay(pack)
        self.assertIn("Hybrid_TwoTier_Route1BARS_StrictAudited", replay)

        cert_ids = hv3.certified_strict_hybrid_item_ids(pack)
        t1 = hv3.tier1_bars_anchors(pack)
        t2 = hv3.tier2_pathA_probes(pack)
        self.assertEqual(len(cert_ids), 15)
        self.assertEqual(len(t1), 5)
        self.assertEqual(len(t2), 60)

        all_ids = set()
        for item in (*t1, *t2):
            validated = hv3.validate_active_hybrid_v2_item(item)
            all_ids.add(validated["item_id"])
        self.assertEqual(len(all_ids), 65)
        self.assertTrue(set(cert_ids).issubset(all_ids))

        strict_t2 = [x for x in t2 if x["admissibility_status"] == "ADMITTED_STRICT_AUDITED"]
        self.assertEqual(len(strict_t2), 10)
        self.assertEqual(set(cert_ids), {x["item_id"] for x in t1} | {x["item_id"] for x in strict_t2})

    def test_public_config_view_and_untouched_frozen_files(self) -> None:
        view = hv3.public_config_view()
        self.assertTrue(view["present"])
        self.assertEqual(view["sha256"], SHIPPED_PACK_SHA256)
        self.assertEqual(view["schema_sha256"], SHIPPED_SCHEMA_SHA256)
        self.assertEqual(view["tier1_count"], 5)
        self.assertEqual(view["tier2_count"], 60)
        self.assertEqual(view["certified_strict_count"], 15)
        self.assertIn("not a credential", view["qa_disclosure"])
        self.assertIn("COMMUNITY / UNSIGNED", view["unsigned_note"])
        self.assertIn("probing people is out of scope", view["scope_boundary"])

        # Backward compatibility: existing shipped files are untouched
        self.assertEqual(_sha(ACTIVE_V1), ACTIVE_V1_SHA256)
        self.assertEqual(_sha(PASSIVE_V3), PASSIVE_V3_SHA256)
        self.assertEqual(_sha(DUAL_V1_SCHEMA), DUAL_V1_SCHEMA_SHA256)


class TestTwoTierHybridLinkingAndRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pack = hv3.load_active_hybrid_v3()
        cls.linking, cls.t1, cls.t2_strict = dm.load_active_hybrid_v3_items(
            cls.pack, strict_only=True
        )
        _, _, cls.t2_all_admitted = dm.load_active_hybrid_v3_items(
            cls.pack, strict_only=False, include_unaudited=True
        )

    def test_family_scale_transform_roundtrip(self) -> None:
        for canon in (-1.5, -0.25, 0.1061, 0.75, 1.80):
            native = dm.canonical_to_native(canon, self.linking)
            back = dm.link_native_to_canonical(native, self.linking)
            self.assertAlmostEqual(back, canon, places=12)

    def test_gum_item_linking_se_matches_all_60_tier2_probes(self) -> None:
        max_diff = 0.0
        for row in self.pack["tier2_pathA_probes"]:
            got = dm.link_item_se_total(
                row["se_delta_stat_logit"],
                row["delta_canon_logit"],
                self.linking,
            )
            diff = abs(got - row["se_delta_total_logit"])
            if diff > max_diff:
                max_diff = diff
        # Stored values are rounded to 4 decimals in the sealed pack
        self.assertLess(max_diff, 0.00025)

    def test_gum_person_uncertainty_propagation_and_tier1_damping(self) -> None:
        # Pure Tier 2 (I_A = 0) -> w_B = 1.0 -> full linking variance
        gum_t2_only = dm.compute_hybrid_gum_uncertainty(
            theta_hat=0.50,
            info_tier1=0.0,
            info_tier2=16.0,
            linking=self.linking,
            prior_sd=2.0,
            boundary_cut=0.3596,
            se_cut=0.1129,
            confidence=0.95,
        )
        self.assertAlmostEqual(gum_t2_only.w_tier2, 1.0, places=12)
        expected_var_link = dm.family_linking_variance(0.50, self.linking)
        self.assertAlmostEqual(gum_t2_only.u_link_b, math.sqrt(expected_var_link), places=12)
        self.assertAlmostEqual(gum_t2_only.u_type_a, 1.0 / math.sqrt(16.0 + 0.25), places=12)
        self.assertAlmostEqual(
            gum_t2_only.se_total,
            math.hypot(gum_t2_only.u_type_a, gum_t2_only.u_link_b),
            places=12,
        )
        self.assertAlmostEqual(
            gum_t2_only.se_diff,
            math.hypot(gum_t2_only.se_total, 0.1129),
            places=12,
        )
        self.assertFalse(gum_t2_only.ci_clears_cut)

        # Adding Tier 1 BARS information (I_A = 4.0) damps linking uncertainty by w_B^2
        gum_hybrid = dm.compute_hybrid_gum_uncertainty(
            theta_hat=0.50,
            info_tier1=4.0,
            info_tier2=16.0,
            linking=self.linking,
            prior_sd=2.0,
            item_judge_var_terms=[(4.0, 0.08, 0.03), (16.0, 0.06, 0.02)],
            boundary_cut=-0.6421,
            se_cut=0.0781,
            confidence=0.99,
        )
        self.assertAlmostEqual(gum_hybrid.w_tier2, 0.8, places=12)
        self.assertAlmostEqual(gum_hybrid.u_link_b, 0.8 * math.sqrt(expected_var_link), places=12)
        self.assertGreater(gum_hybrid.u_item_judge, 0.0)
        self.assertTrue(gum_hybrid.ci_clears_cut)

    def test_path_a_pcm_and_01_collapse_probabilities_and_information(self) -> None:
        probs_pcm = dm.path_a_category_probs(
            0.0, 0.0, a_b=self.linking.a_B, tau_canon_logits=(-0.369, 0.369)
        )
        self.assertEqual(len(probs_pcm), 3)
        self.assertAlmostEqual(sum(probs_pcm), 1.0, places=12)
        self.assertAlmostEqual(probs_pcm[0], probs_pcm[2], places=12)

        info_pcm = dm.path_a_fisher_information(
            0.0, 0.0, a_b=self.linking.a_B, tau_canon_logits=(-0.369, 0.369)
        )
        self.assertGreater(info_pcm, 0.0)

        probs_01 = dm.path_a_category_probs(
            0.0, 0.0, a_b=self.linking.a_B, tau_canon_logits=None, collapse_01=True
        )
        self.assertEqual(len(probs_01), 2)
        self.assertAlmostEqual(probs_01[0], 0.5, places=12)
        info_01 = dm.path_a_fisher_information(
            0.0, 0.0, a_b=self.linking.a_B, tau_canon_logits=None, collapse_01=True
        )
        self.assertAlmostEqual(info_01, 0.25 * (self.linking.a_B ** 2), places=12)

    def test_two_tier_bars_to_path_a_routing_end_to_end(self) -> None:
        self.assertEqual(len(self.t1), 5)
        self.assertEqual(len(self.t2_strict), 10)
        self.assertEqual(len(self.t2_all_admitted), 13)

        judges = [
            dm.JudgeCandidate("J1", mcpk_judge=0.90, available=True),
            dm.JudgeCandidate("J2", mcpk_judge=0.75, available=True),
            dm.JudgeCandidate("J3", mcpk_judge=0.60, available=True),
        ]
        sess = dm.SessionState()

        # Step 1: Tier 1 BARS routing (tier1_route_count=1)
        step1 = dm.select_next_hybrid_item(
            self.t1,
            self.t2_strict,
            sess,
            mode=dm.MODE_MAXIMUM_INFORMATION,
            theta_hat=0.0,
            tier1_route_count=1,
            strict_only=True,
            judges=judges,
        )
        self.assertIsNotNone(step1)
        self.assertEqual(step1.tier, 1)
        self.assertEqual(step1.item.item_family, dm.HYBRID_FAMILY_BARS)
        self.assertIsNotNone(step1.judge)
        sess.record_administration(
            dm.RoutingItem(
                item_id=step1.item.item_id,
                delta_i=step1.item.delta_canon_logit,
                se_delta_i=step1.item.se_delta_total_logit,
                mcpk_item=step1.item.mcpk_item,
                admissibility_status=step1.item.admissibility_status,
                facet_id=step1.item.facet_id,
                boundary=f"L{step1.item.target_level}",
            ),
            judge_id=step1.judge.judge_id,
        )

        # Steps 2..5: Tier 2 Path A 0/1/2 narrow-band selection with facet balance
        seen_t2_ids = set()
        seen_t2_facets = set()
        for _ in range(4):
            sel = dm.select_next_hybrid_item(
                self.t1,
                self.t2_strict,
                sess,
                mode=dm.MODE_HYPOTHESIS_TESTING,
                theta_cut=-0.6421,
                tier1_route_count=1,
                strict_only=True,
                judges=judges,
                rng=random.Random(7),
            )
            self.assertIsNotNone(sel)
            self.assertEqual(sel.tier, 2)
            self.assertEqual(sel.item.item_family, dm.HYBRID_FAMILY_PATH_A)
            self.assertEqual(sel.item.admissibility_status, dm.HYBRID_STATUS_STRICT)
            self.assertNotIn(sel.item.item_id, seen_t2_ids)
            seen_t2_ids.add(sel.item.item_id)
            seen_t2_facets.add(sel.item.facet_id)
            sess.record_administration(
                dm.RoutingItem(
                    item_id=sel.item.item_id,
                    delta_i=sel.item.delta_canon_logit,
                    se_delta_i=sel.item.se_delta_total_logit,
                    mcpk_item=sel.item.mcpk_item,
                    admissibility_status=sel.item.admissibility_status,
                    facet_id=sel.item.facet_id,
                    boundary=f"L{sel.item.target_level}",
                ),
                judge_id=sel.judge.judge_id if sel.judge else None,
            )
        # Strict Tier 2 bank covers 5 distinct facets (F1, F2, F3, F4, F6), so 4 steps hit 4 distinct facets
        self.assertEqual(len(seen_t2_facets), 4)


if __name__ == "__main__":
    unittest.main()
