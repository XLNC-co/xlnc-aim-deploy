# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Tests for XLNC AIM certificate policy metadata fields (fields only)."""
from __future__ import annotations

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
from aim.deploy import certificate_policy as POL  # noqa: E402
from aim.deploy.tools import score_order  # noqa: E402

ORDER_L10 = TREE / "data" / "seat_orders" / "order_l10.json"


def _make_record(tmp: Path) -> dict:
    rec_path = tmp / "rec.json"
    env = {
        "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z",
        "AIM_PACKS_DIR": str(tmp / "empty_store"),
    }
    (tmp / "empty_store").mkdir(exist_ok=True)
    with mock.patch.dict(os.environ, env, clear=False):
        rc = score_order.main(["--order", str(ORDER_L10), "--record", str(rec_path)])
    assert rc == 0
    return json.loads(rec_path.read_text(encoding="utf-8"))


class CertificatePolicyTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)

    def test_default_policy_metadata_pending_and_null_fields(self):
        doc = POL.build_policy_metadata()
        self.assertEqual(doc["schema"], POL.SCHEMA)
        self.assertEqual(doc["status"], POL.STATUS_PENDING)
        self.assertIsNone(doc["impartiality_policy_ref"]["document_id"])
        self.assertIsNone(doc["conflict_declaration"]["declared"])
        self.assertIsNone(doc["complaints_appeals_ref"]["url"])
        self.assertIsNone(doc["named_signatory"]["name"])
        self.assertIsNone(doc["records_retention_ref"]["document_id"])
        POL.validate_policy_metadata(doc)

    def test_populated_policy_metadata_and_attachment(self):
        doc = POL.build_policy_metadata(
            status=POL.STATUS_PENDING,
            impartiality_policy_ref={
                "document_id": "XLNC-POL-IMP-001",
                "version": "draft-1",
                "url": "https://xlnc.co/policies/impartiality",
                "sha256": "b" * 64,
            },
            conflict_declaration={"declared": False, "statement_ref": "XLNC-CD-001"},
            complaints_appeals_ref={
                "document_id": "XLNC-POL-CA-001",
                "version": "draft-1",
                "url": "https://xlnc.co/policies/complaints",
                "contact_channel": "support@xlnc.co",
            },
            named_signatory={"name": "Authorized Signatory", "role": "Signatory", "organization": "XLNC LLC"},
            records_retention_ref={
                "document_id": "XLNC-POL-RET-001",
                "version": "draft-1",
                "url": "https://xlnc.co/policies/retention",
            },
        )
        rec = _make_record(self.tmp)
        cert = CERT.issue_certificate(rec)
        att = POL.build_policy_attachment(cert, doc)
        self.assertEqual(att["certificate_id"], cert["certificate_id"])
        self.assertEqual(att["certificate_sha256"], CERT.certificate_sha256(cert))
        self.assertEqual(att["policy_metadata"]["conflict_declaration"]["declared"], False)

    def test_rejects_bad_sha256_or_extra_fields(self):
        with self.assertRaises(CERT.CertificateError):
            POL.build_policy_metadata(impartiality_policy_ref={"sha256": "not-a-sha"})
        doc = POL.build_policy_metadata()
        doc["extra_field"] = "bad"
        with self.assertRaises(CERT.CertificateError):
            POL.validate_policy_metadata(doc)


if __name__ == "__main__":
    unittest.main()
