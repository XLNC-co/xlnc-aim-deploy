# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Tests for XLNC AIM certificate status.json entry management and validation CLI."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import certificate as CERT  # noqa: E402
from aim.deploy import certificate_status as STATUS  # noqa: E402
from aim.deploy.tools import certificate_status as STATUS_CLI  # noqa: E402


class CertificateStatusTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)

    def test_fixed_six_reasons_exact(self):
        self.assertEqual(
            STATUS.ALLOWED_STATUS_REASONS,
            (
                "Endpoint changed",
                "Anchor drift detected",
                "Fingerprint or signature check failed",
                "Issued in error",
                "Signing key compromised",
                "Misuse",
            ),
        )

    def test_cli_init_add_validate_round_trip(self):
        path = self.tmp / "status.json"
        self.assertEqual(STATUS_CLI.main(["init", "--out", str(path), "--updated-utc", "2027-01-02T00:00:00Z"]), 0)
        self.assertEqual(
            STATUS_CLI.main([
                "add", "--file", str(path),
                "--id", "XLNC-CERT-0123456789abcdef0123456789abcdef",
                "--status", "valid",
                "--date", "2027-01-02",
                "--updated-utc", "2027-01-02T01:00:00Z",
            ]),
            0,
        )
        for idx, reason in enumerate(STATUS.ALLOWED_STATUS_REASONS):
            cid = f"XLNC-CERT-{idx:032x}"
            self.assertEqual(
                STATUS_CLI.main([
                    "add", "--file", str(path),
                    "--id", cid,
                    "--status", "withdrawn",
                    "--date", "2027-01-02",
                    "--reason", reason,
                    "--updated-utc", "2027-01-02T02:00:00Z",
                ]),
                0,
            )
        self.assertEqual(STATUS_CLI.main(["validate", "--file", str(path)]), 0)
        doc = STATUS.load_status_list(path)
        self.assertEqual(len(doc["certificates"]), 7)
        for entry in doc["certificates"]:
            self.assertEqual(set(entry.keys()), {"id", "status", "date", "reason"})

    def test_rejects_free_text_reason_and_extra_fields_and_duplicates(self):
        doc = STATUS.init_status_list(updated_utc="2027-01-02T00:00:00Z")
        with self.assertRaises(CERT.CertificateError):
            STATUS.upsert_status_entry(
                doc,
                certificate_id="XLNC-CERT-aaaa",
                status="withdrawn",
                date="2027-01-02",
                reason="Custom free text reason",
                updated_utc="2027-01-02T01:00:00Z",
            )
        with self.assertRaises(CERT.CertificateError):
            STATUS.upsert_status_entry(
                doc,
                certificate_id="XLNC-CERT-aaaa",
                status="valid",
                date="2027-01-02",
                reason="Misuse",
                updated_utc="2027-01-02T01:00:00Z",
            )
        bad_extra = {
            "schema": STATUS.SCHEMA,
            "updated_utc": "2027-01-02T00:00:00Z",
            "certificates": [
                {
                    "id": "XLNC-CERT-aaaa",
                    "status": "valid",
                    "date": "2027-01-02",
                    "reason": None,
                    "customer_name": "Should Never Be Here",
                }
            ],
        }
        bad_path = self.tmp / "bad_status.json"
        bad_path.write_text(json.dumps(bad_extra), encoding="utf-8")
        self.assertEqual(STATUS_CLI.main(["validate", "--file", str(bad_path)]), 1)

        dup = {
            "schema": STATUS.SCHEMA,
            "updated_utc": "2027-01-02T00:00:00Z",
            "certificates": [
                {"id": "XLNC-CERT-aaaa", "status": "valid", "date": "2027-01-02", "reason": None},
                {"id": "XLNC-CERT-aaaa", "status": "withdrawn", "date": "2027-01-02", "reason": "Misuse"},
            ],
        }
        with self.assertRaises(CERT.CertificateError):
            STATUS.validate_status_list(dup)


if __name__ == "__main__":
    unittest.main()
