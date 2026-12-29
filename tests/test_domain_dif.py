# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Offline tests for domain detection and Domain DIF audit records."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import copy
import unittest
from unittest import mock

from aim.deploy import mhc_passive_narrowband_v3 as v3
from aim.deploy import passive_runtime_bank as runtime

SAMPLES = {
    "banking_model_risk": "The bank reviews credit risk and capital adequacy during its annual stress test.",
    "clinical_protocols": "The physician checks the patient's symptoms and adjusts the medication dosage.",
    "multi_agent_rfcs": "This RFC describes a multi-agent orchestrator that coordinates tool calling.",
    "robotics_control": "The robot uses lidar and inverse kinematics to move its gripper.",
}
COUNTS = {
    "general": (19, 5),
    "banking_model_risk": (21, 3),
    "clinical_protocols": (21, 3),
    "multi_agent_rfcs": (20, 4),
    "robotics_control": (21, 3),
}


class TestDomainDif(unittest.TestCase):
    def test_detects_each_calibrated_domain(self):
        for domain, text in SAMPLES.items():
            with self.subTest(domain=domain):
                self.assertEqual(runtime.detect_domain(text), domain)
                self.assertEqual(runtime.detect_domain(text.upper()), domain)
                self.assertEqual(runtime.detect_domain(text), runtime.detect_domain(text))

    def test_generic_weak_and_tied_text_stays_general(self):
        for text in (
            "", None, "Summarize the meeting and compare the two proposals.",
            "The patient arrived.", "patient patient patient patient",
            "A roboticist described embankments.",
        ):
            with self.subTest(text=text):
                self.assertEqual(runtime.detect_domain(text), "general")
        self.assertEqual(runtime.detect_domain("patient symptoms robot lidar"), "general")

    def test_resolution_manual_override_and_validation(self):
        text = SAMPLES["clinical_protocols"]
        self.assertEqual(runtime.resolve_domain("auto", "robotics_control", text), {
            "domain_mode": "auto",
            "domain_detected": "clinical_protocols",
            "domain_active": "clinical_protocols",
        })
        for selected in ("", None, "general"):
            got = runtime.resolve_domain("manual", selected, text)
            self.assertEqual(got["domain_active"], "general")
            self.assertEqual(got["domain_detected"], "clinical_protocols")
        got = runtime.resolve_domain("manual", "robotics_control", text)
        self.assertEqual(got["domain_active"], "robotics_control")
        for mode, domain in (("manual", "unknown"), ("manual", []), ("other", "general"), (None, "general")):
            with self.subTest(mode=mode, domain=domain):
                with self.assertRaises(runtime.BankSelectionError):
                    runtime.resolve_domain(mode, domain, text)

    def test_exact_counts_and_metadata_for_every_domain(self):
        pack = v3.load_passive_narrowband_v3()
        before = copy.deepcopy(pack)
        source = {item["item_id"]: item for item in pack["items"]}
        for domain, (active_count, routed_count) in COUNTS.items():
            with self.subTest(domain=domain):
                data = runtime.domain_breakdown(domain, pack)
                active = data["items_active"]
                routed = data["items_routed_around"]
                self.assertEqual((len(active), len(routed)), (active_count, routed_count))
                ids = [row["id"] for row in active + routed]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertEqual(set(ids), set(source))
                expected_active = []
                for item in pack["items"]:
                    conditional = item["admissibility_status"] == "DISCLOSED_NON_ZERO_MARGIN"
                    flag = ((item.get("domain_dif") or {}).get(domain) or {}).get("status")
                    excluded = conditional and (domain == "general" or flag == "route_around_domain")
                    if not excluded:
                        expected_active.append(item["item_id"])
                self.assertEqual([row["id"] for row in active], expected_active)
                for row in active:
                    self.assertEqual(set(row), {"id", "tier"})
                for row in routed:
                    self.assertEqual(set(row), {"id", "tier", "route_around_domain", "reason"})
                    self.assertEqual(row["tier"], "conditional")
                    if domain == "general":
                        self.assertIsNone(row["route_around_domain"])
                        self.assertEqual(row["reason"], "Conditional item held back (domain undetected)")
                    else:
                        self.assertEqual(row["route_around_domain"], domain)
                        self.assertEqual(row["reason"], "Domain DIF in " + runtime.DOMAIN_LABELS[domain])
                bank = runtime.select_runtime_bank(
                    pack_id=v3.CALIBRATION_PACK_ID,
                    domain=None if domain == "general" else domain,
                )
                audit = runtime.domain_audit("manual", "general", bank)
                self.assertEqual(tuple(audit), runtime.AUDIT_FIELDS)
                self.assertEqual(audit["domain_active"], domain)
                self.assertEqual(audit["items_active"], active)
                self.assertEqual(audit["items_routed_around"], routed)
        self.assertEqual(pack, before)

    def test_detection_does_not_use_network(self):
        with mock.patch("socket.socket", side_effect=AssertionError("network used")):
            self.assertEqual(runtime.detect_domain(SAMPLES["robotics_control"]), "robotics_control")
            self.assertEqual(runtime.domain_filter_config()["total_items"], 24)


if __name__ == "__main__":
    unittest.main()
