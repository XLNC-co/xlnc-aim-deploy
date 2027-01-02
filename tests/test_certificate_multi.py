# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Tests for multi-item XLNC AIM certificates and SHA-256 record (xlnc.aim.certificate_multi.v1)."""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import certificate as CERT  # noqa: E402
from aim.deploy import certificate_multi as MULTI  # noqa: E402
from aim.deploy import pack_signature as PS  # noqa: E402
from aim.deploy import run_record as RR  # noqa: E402
from aim.deploy.tools import certificate_multi as MULTI_CLI  # noqa: E402
from aim.deploy.tools import score_order  # noqa: E402

ORDER_L10 = TREE / "data" / "seat_orders" / "order_l10.json"


def _signed_pack_fixture(rec: dict) -> dict:
    from aim.deploy import run_record as _RR
    rec["pack"]["signature_status"] = "SIGNED / CURRENT"
    rec.pop("record_sha256", None)
    rec["record_sha256"] = _RR.record_digest(rec)
    return rec


def _make_record(tmp: Path, name: str, location_shift: float = 0.0) -> dict:
    rec_path = tmp / f"{name}.json"
    env = {
        "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z",
        "AIM_PACKS_DIR": str(tmp / "empty_store"),
    }
    (tmp / "empty_store").mkdir(exist_ok=True)
    with mock.patch.dict(os.environ, env, clear=False):
        rc = score_order.main(["--order", str(ORDER_L10), "--record", str(rec_path)])
    assert rc == 0
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    if location_shift != 0.0:
        rec["run_id"] = f"{rec['run_id']}-{name}"
        rec["result"]["location"] = float(rec["result"]["location"]) + location_shift
        rec.pop("record_sha256", None)
        rec["record_sha256"] = RR.record_digest(rec)
    return _signed_pack_fixture(rec)


TERMS_DEMO = {
    "accepted_utc": "2027-01-02T01:00:00Z",
    "terms_sha256": "a" * 64,
    "acceptance_record_id": "acc-rec-0001",
}

class MultiItemCertificateTests(unittest.TestCase):
    def setUp(self):
        self._issue_certificate_orig = CERT.issue_certificate

        def _issue(record, **kwargs):
            if not kwargs.get("sample"):
                kwargs.setdefault("measured_model", "test-llm")
                kwargs.setdefault("measured_model_version", "test-version")
                kwargs.setdefault("terms_acceptance", TERMS_DEMO)
            return self._issue_certificate_orig(record, **kwargs)

        self._issue_patch = mock.patch.object(CERT, "issue_certificate", side_effect=_issue)
        self._issue_patch.start()
        self.addCleanup(self._issue_patch.stop)
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)
        self.rec1 = _make_record(self.tmp, "item1", 0.0)
        self.rec2 = _make_record(self.tmp, "item2", 0.25)
        self.seed = bytes.fromhex("33" * 32)
        self.pub_hex = PS.public_key_from_seed(self.seed).hex()
        self.key_id = "test-multi-key-v1"
        self.trusted = {self.key_id: self.pub_hex}

    def test_multi_item_signed_round_trip_and_sha256_record(self):
        cert = MULTI.issue_multi_certificate(
            [self.rec1, self.rec2],
            labels=["occasion-1", "occasion-2"],
            signing_seed=self.seed,
            key_id=self.key_id,
        )
        self.assertEqual(cert["schema"], "xlnc.aim.certificate_multi.v1")
        self.assertEqual(cert["status_label"], "SIGNED")
        sha_rec = cert["sha256_record"]
        self.assertEqual(sha_rec["item_count"], 2)
        self.assertEqual(len(sha_rec["item_set_sha256"]), 64)
        self.assertEqual(len(sha_rec["pack"]["pack_record_sha256"]), 64)
        self.assertEqual(len(sha_rec["engine"]["engine_record_sha256"]), 64)
        self.assertEqual([r["label"] for r in sha_rec["run_records"]], ["occasion-1", "occasion-2"])

        # Law redline 15: call it SHA-256 record, never "traceability"
        raw_json = json.dumps(cert).lower()
        self.assertNotIn("traceability", raw_json)

        # Unmeasured fields keep exact law wording; GUM u_c stays off
        self.assertIsNone(cert["uncertainty"]["u_c"])
        self.assertIsNone(cert["uncertainty"]["interval_95"])
        self.assertIsNone(cert["uncertainty"]["k"])
        self.assertIn("not yet measured", cert["uncertainty"]["status"])
        self.assertIsNone(cert["surveillance"]["linking_error_logit"])
        self.assertEqual(cert["surveillance"]["statement"], CERT.LINKING_ERROR_UNMEASURED_STATEMENT)
        self.assertIsNone(cert["decision_rule"])
        self.assertEqual(cert["decision_rule_statement"], CERT.DECISION_RULE_UNMEASURED_STATEMENT)

        rep = MULTI.verify_multi_certificate(
            cert, trusted_public_keys=self.trusted, run_records=[self.rec1, self.rec2]
        )
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["status"], "VERIFIED_TRUSTED")

    def test_tamper_item_set_or_record_fails_verification(self):
        cert = MULTI.issue_multi_certificate([self.rec1, self.rec2], signing_seed=self.seed, key_id=self.key_id)
        bad = copy.deepcopy(cert)
        bad["sha256_record"]["run_records"][1]["location"] += 0.01
        rep = MULTI.verify_multi_certificate(bad, trusted_public_keys=self.trusted)
        self.assertFalse(rep["ok"])

        rep_wrong_order = MULTI.verify_multi_certificate(
            cert, trusted_public_keys=self.trusted, run_records=[self.rec2, self.rec1]
        )
        self.assertFalse(rep_wrong_order["ok"])

    def test_rejects_mismatched_level_or_pack(self):
        bad_level = copy.deepcopy(self.rec2)
        bad_level["result"]["level_named_by_caller"] = 11
        bad_level.pop("record_sha256", None)
        bad_level["record_sha256"] = RR.record_digest(bad_level)
        with self.assertRaises(CERT.CertificateError):
            MULTI.issue_multi_certificate([self.rec1, bad_level])

    def test_cli_issue_and_verify_unsigned(self):
        p1 = self.tmp / "r1.json"
        p2 = self.tmp / "r2.json"
        out = self.tmp / "multi_cert.json"
        p1.write_text(json.dumps(self.rec1), encoding="utf-8")
        p2.write_text(json.dumps(self.rec2), encoding="utf-8")
        rc1 = MULTI_CLI.main(["issue", "--records", str(p1), str(p2), "--labels", "t1", "t2", "--out", str(out)])
        self.assertEqual(rc1, 0)
        rc2 = MULTI_CLI.main(["verify", str(out), "--records", str(p1), str(p2)])
        self.assertEqual(rc2, 0)


if __name__ == "__main__":
    unittest.main()
