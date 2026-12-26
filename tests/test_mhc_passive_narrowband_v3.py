# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Offline tests of the sealed Passive Narrow-Band MHC pack v3.0 and its
additive Dual MCpk wiring."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import dual_mcpk as dm  # noqa: E402
from aim.deploy import mhc_passive_narrowband_v3 as v3  # noqa: E402

SHIPPED = TREE / "data" / "mhc_passive_narrowband_v3.json"
SHIPPED_SHA256 = "8d4bfdfd74e3bd9b4a8ed016f7ebba50d71d5554d8174cef80b6d3c94e546aab"
ACTIVE_V1 = TREE / "data" / "mhc_active_cat_v1.json"
ACTIVE_V1_SHA256 = "d0fd1d96ca71e4cd413410d882f627c9ecc3107c9ff98949ff7d0214c70f1f87"
PASSIVE_V1_1 = TREE / "data" / "mhc_passive_narrowband_v1.1.json"
PASSIVE_V1_1_SHA256 = "1d4afbdf9ab90b16a3934f73df73f46b457a437162b8e7cb1ab268068bc2b675"
SCHEMA = TREE / "data" / "schemas" / "aimpack_dual_mcpk_item_schema.json"
SCHEMA_SHA256 = "3080479824ad97e73e0f310eebc589ec1d247b922d84628ef610184a6fb5c858"

DISCLOSED_IDS = (
    "MHC-V3B-0708-F4C",
    "MHC-P1B-0809-F2",
    "MHC-V3B-0910-F2A",
    "MHC-V3B-1112-F4B",
    "MHC-V3B-1213-F4C",
)
DOMAINS = ("banking_model_risk", "clinical_protocols", "multi_agent_rfcs", "robotics_control")


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class PassiveNarrowbandV3LoaderTests(unittest.TestCase):
    def tearDown(self):
        v3.set_passive_narrowband_v3_path_override(None)

    def test_shipped_sha256_exact(self):
        self.assertEqual(_sha(SHIPPED), SHIPPED_SHA256)
        pack = v3.load_passive_narrowband_v3()
        self.assertEqual(pack["sha256"], SHIPPED_SHA256)
        self.assertEqual(pack["schema"], "xlnc.mhc.passive_narrowband_bank.v3")
        self.assertEqual(pack["version"], "3.0")
        self.assertEqual(pack["license"], "Apache-2.0")
        self.assertEqual(pack["patent_notice"], "Patent pending")
        self.assertEqual(pack["item_count"], 24)
        self.assertEqual(pack["narrow_band_items"], 21)
        self.assertEqual(pack["universal_equating_anchors"], 3)

    def test_tamper_rejected(self):
        raw = bytearray(SHIPPED.read_bytes())
        raw[-2] = raw[-2] ^ 0x01 if raw[-2] != 0x20 else 0x21
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "mhc_passive_narrowband_v3.json"
            bad.write_bytes(bytes(raw))
            with self.assertRaises(v3.PassiveNarrowbandV3Error):
                v3.load_passive_narrowband_v3(bad)
            # Even a semantically identical re-serialization changes bytes and is rejected.
            doc = json.loads(SHIPPED.read_text(encoding="utf-8"))
            reserialized = Path(tmp) / "reserialized.json"
            reserialized.write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaises(v3.PassiveNarrowbandV3Error):
                v3.load_passive_narrowband_v3(reserialized)
            ok = v3.load_passive_narrowband_v3(reserialized, check_sha256=False)
            self.assertEqual(ok["item_count"], 24)

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.json"
            with self.assertRaises(v3.PassiveNarrowbandV3Error):
                v3.load_passive_narrowband_v3(missing)
            self.assertIsNone(v3.load_passive_narrowband_v3(missing, required=False))

    def test_qa_disclosures_preserved(self):
        pack = v3.load_passive_narrowband_v3()
        doc = json.loads(SHIPPED.read_text(encoding="utf-8"))
        for field in (
            "dual_mcpk_summary",
            "domain_dif_summary",
            "format_dif_summary",
            "civ_audit_summary",
        ):
            self.assertEqual(pack[field], doc[field])
        self.assertEqual(pack["dual_mcpk_summary"]["n_admissible_mcpk_ge_0"], 19)
        self.assertEqual(pack["dual_mcpk_summary"]["n_disclosed_margin_lt_0"], 5)
        by_id = {row["item_id"]: row for row in doc["items"]}
        for item in pack["items"]:
            src = by_id[item["item_id"]]
            for field in (
                "dif_route_around_facets",
                "dif_disclose_facets",
                "fit_disclosure",
                "admissibility_status",
                "admissibility_flags",
            ):
                if field in src:
                    self.assertEqual(item[field], src[field], (item["item_id"], field))
        self.assertEqual(tuple(v3.disclosed_margin_item_ids(pack)), DISCLOSED_IDS)
        self.assertEqual(pack["n_admissible"], 19)
        self.assertEqual(pack["n_disclosed_non_zero_margin"], 5)

    def test_public_config_view(self):
        view = v3.public_config_view()
        self.assertTrue(view["present"])
        self.assertEqual(view["sha256"], SHIPPED_SHA256)
        self.assertEqual(view["item_count"], 24)
        self.assertEqual(view["n_admissible"], 19)
        self.assertEqual(view["n_disclosed_non_zero_margin"], 5)
        self.assertIn("not a credential", view["qa_disclosure"])
        self.assertIn("COMMUNITY / UNSIGNED", view["unsigned_note"])
        self.assertIn("not a credential", view["unsigned_note"])
        text = json.dumps(view)
        self.assertNotIn("public_rubric_prompt", text)

    def test_active_v1_and_passive_v1_1_untouched(self):
        self.assertEqual(_sha(ACTIVE_V1), ACTIVE_V1_SHA256)
        self.assertEqual(_sha(PASSIVE_V1_1), PASSIVE_V1_1_SHA256)
        self.assertEqual(_sha(SCHEMA), SCHEMA_SHA256)
        self.assertFalse((TREE / "data" / "mhc_active_cat_v2.json").exists())


class PassiveV3DualMcpkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(SHIPPED.read_text(encoding="utf-8"))
        cls.items = dm.load_aimpack_with_dual_mcpk(
            SHIPPED, strict=True, allow_pack_disclosed_status=True
        )
        cls.by_id = {it.item_id: it for it in cls.items}

    def test_schema_validation_19_strict_24_with_disclosed_status(self):
        schema = dm.load_dual_mcpk_item_schema(verify_sha256=True)
        self.assertEqual(
            schema["properties"]["admissibility_status"]["enum"],
            ["ADMISSIBLE", "NOT_ADMISSIBLE", "HELD"],
        )
        strict_ok = []
        strict_fail = []
        for row in self.doc["items"]:
            try:
                dm.validate_dual_mcpk_item_metadata(row)
                strict_ok.append(row["item_id"])
            except dm.DualMcpkSchemaError:
                strict_fail.append(row["item_id"])
            dm.validate_dual_mcpk_item_metadata(row, allow_pack_disclosed_status=True)
        self.assertEqual(len(strict_ok), 19)
        self.assertEqual(tuple(strict_fail), DISCLOSED_IDS)
        for row in self.doc["items"]:
            if row["admissibility_status"] == "DISCLOSED_NON_ZERO_MARGIN":
                self.assertLess(row["mcpk_item"], 0.0)
                self.assertIn("DIF_ROUTE_AROUND_DISCLOSED", row["admissibility_flags"])

    def test_loader_default_still_rejects_disclosed_status(self):
        with self.assertRaises(dm.DualMcpkSchemaError):
            dm.load_aimpack_with_dual_mcpk(SHIPPED, strict=True)

    def test_all_24_items_load_through_dual_mcpk(self):
        self.assertEqual(len(self.items), 24)
        statuses = [it.admissibility_status for it in self.items]
        self.assertEqual(statuses.count("ADMISSIBLE"), 19)
        self.assertEqual(statuses.count("DISCLOSED_NON_ZERO_MARGIN"), 5)
        self.assertTrue(all(it.has_dual_mcpk_metadata for it in self.items))
        for it in self.items:
            if it.admissibility_status == "DISCLOSED_NON_ZERO_MARGIN":
                self.assertLess(it.mcpk_item, 0.0)

    def test_route_around_domains_recorded(self):
        expected = {
            "MHC-V3B-0708-F4C": set(DOMAINS),
            "MHC-P1B-0809-F2": set(DOMAINS),
            "MHC-V3B-0910-F2A": {"clinical_protocols"},
            "MHC-V3B-1112-F4B": {"multi_agent_rfcs"},
            "MHC-V3B-1213-F4C": {"banking_model_risk", "multi_agent_rfcs", "robotics_control"},
        }
        for item_id, domains in expected.items():
            self.assertEqual(set(self.by_id[item_id].route_around_domains), domains, item_id)
        nb = self.by_id["MHC-NB-0708-04"]
        self.assertEqual(
            nb.dif_route_around_facets,
            ("format:prose_vs_structured", "taxonomy:ai_agent_trace_onet_dwa"),
        )

    def test_no_domain_uses_only_19_admissible(self):
        eligible = [it for it in self.items if dm.is_eligible_for_domain(it, None)]
        self.assertEqual(len(eligible), 19)
        for _ in range(5):
            sel = dm.select_next_item(
                self.items, dm.SessionState(), mode=dm.MODE_MAXIMUM_INFORMATION,
                theta_hat=0.0, enforce_facet_balance=False,
            )
            self.assertIsNotNone(sel)
            self.assertEqual(sel.item.admissibility_status, "ADMISSIBLE")

    def test_domain_route_around_on_five_disclosed_items(self):
        expected_disclosed = {
            "banking_model_risk": {"MHC-V3B-0910-F2A", "MHC-V3B-1112-F4B"},
            "clinical_protocols": {"MHC-V3B-1112-F4B", "MHC-V3B-1213-F4C"},
            "multi_agent_rfcs": {"MHC-V3B-0910-F2A"},
            "robotics_control": {"MHC-V3B-0910-F2A", "MHC-V3B-1112-F4B"},
        }
        for domain, want in expected_disclosed.items():
            got = {
                it.item_id
                for it in self.items
                if it.admissibility_status == "DISCLOSED_NON_ZERO_MARGIN"
                and dm.is_eligible_for_domain(it, domain)
            }
            self.assertEqual(got, want, domain)
            for item_id in DISCLOSED_IDS:
                if item_id not in want:
                    self.assertTrue(dm.routes_around_domain(self.by_id[item_id], domain))
        # Items routed around in every domain are never eligible.
        for item_id in ("MHC-V3B-0708-F4C", "MHC-P1B-0809-F2"):
            for domain in DOMAINS:
                self.assertFalse(dm.is_eligible_for_domain(self.by_id[item_id], domain))

    def test_dif_route_around_facets_route_around_named_facet(self):
        nb = self.by_id["MHC-NB-0708-04"]
        self.assertTrue(dm.is_eligible_for_domain(nb, None))
        for token in (
            "format:prose_vs_structured",
            "prose_vs_structured",
            "taxonomy:ai_agent_trace_onet_dwa",
            "ai_agent_trace_onet_dwa",
        ):
            self.assertFalse(dm.is_eligible_for_domain(nb, token), token)
        for domain in DOMAINS:
            self.assertTrue(dm.is_eligible_for_domain(nb, domain), domain)

    def test_selector_with_domain_can_pick_disclosed_item_only_when_unflagged(self):
        disclosed = self.by_id["MHC-V3B-1112-F4B"]
        pool = [disclosed]
        sel_none = dm.select_next_item(
            pool, dm.SessionState(), mode=dm.MODE_MAXIMUM_INFORMATION, theta_hat=disclosed.delta_i
        )
        self.assertIsNone(sel_none)
        sel_flagged = dm.select_next_item(
            pool, dm.SessionState(), mode=dm.MODE_MAXIMUM_INFORMATION,
            theta_hat=disclosed.delta_i, domain="multi_agent_rfcs",
        )
        self.assertIsNone(sel_flagged)
        sel_ok = dm.select_next_item(
            pool, dm.SessionState(), mode=dm.MODE_HYPOTHESIS_TESTING,
            theta_cut=disclosed.delta_i, domain="clinical_protocols",
        )
        self.assertIsNotNone(sel_ok)
        self.assertEqual(sel_ok.item.item_id, "MHC-V3B-1112-F4B")

    def test_existing_packs_still_load_backward_compatibly(self):
        for rel in (
            "data/mhc_passive_narrowband_v1.1.json",
            "data/mhc_active_cat_v1.json",
            "data/mhc_canonical_items_v1.json",
            "data/mhc_active_tasks_v1.json",
        ):
            items = dm.load_aimpack_with_dual_mcpk(TREE / rel)
            self.assertGreater(len(items), 0, rel)
            self.assertTrue(all(it.route_around_domains == () for it in items))


if __name__ == "__main__":
    unittest.main()
