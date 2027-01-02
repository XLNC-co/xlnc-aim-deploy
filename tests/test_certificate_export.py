# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Tests for XLNC AIM certificate exports (flat JSON, CSV, and draft evidence packs)."""
from __future__ import annotations

import csv
import io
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
from aim.deploy import certificate_export as EXP  # noqa: E402
from aim.deploy import certificate_multi as MULTI  # noqa: E402
from aim.deploy.tools import certificate_export as EXP_CLI  # noqa: E402
from aim.deploy.tools import score_order  # noqa: E402

ORDER_L10 = TREE / "data" / "seat_orders" / "order_l10.json"


def _signed_pack_fixture(rec: dict) -> dict:
    from aim.deploy import run_record as _RR
    rec["pack"]["signature_status"] = "SIGNED / CURRENT"
    rec.pop("record_sha256", None)
    rec["record_sha256"] = _RR.record_digest(rec)
    return rec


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
    return _signed_pack_fixture(json.loads(rec_path.read_text(encoding="utf-8")))


TERMS_DEMO = {
    "accepted_utc": "2027-01-02T01:00:00Z",
    "terms_sha256": "a" * 64,
    "acceptance_record_id": "acc-rec-0001",
}

class CertificateExportTests(unittest.TestCase):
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
        self.record = _make_record(self.tmp)
        self.single_cert = CERT.issue_certificate(self.record)
        self.multi_cert = MULTI.issue_multi_certificate([self.record, self.record], labels=["a", "b"])

    def test_flat_json_preserves_unmeasured_wording_and_limitations(self):
        flat = EXP.flatten_certificate(self.single_cert)
        self.assertEqual(flat["schema"], EXP.FLAT_EXPORT_SCHEMA)
        self.assertEqual(flat["u_c"], "not yet measured")
        self.assertEqual(flat["interval_95"], "not yet measured")
        self.assertEqual(flat["linking_error_logit"], "not yet measured")
        self.assertEqual(flat["linking_error_statement"], CERT.LINKING_ERROR_UNMEASURED_STATEMENT)
        self.assertEqual(flat["decision_rule"], "not yet measured")
        self.assertEqual(flat["decision_rule_statement"], CERT.DECISION_RULE_UNMEASURED_STATEMENT)
        self.assertIn("uncertainty.u_c", flat["missing_evidence_fields"])
        self.assertIn("decision_rule", flat["missing_evidence_fields"])

    def test_csv_export_single_and_multi_rows(self):
        csv_text = EXP.export_certificate_csv([self.single_cert, self.multi_cert])
        rows = list(csv.DictReader(io.StringIO(csv_text)))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["n_items"], "1")
        self.assertEqual(rows[1]["n_items"], "2")
        self.assertEqual(rows[0]["u_c"], "not yet measured")
        self.assertEqual(rows[1]["linking_error_logit"], "not yet measured")

    def test_evidence_pack_templates_draft_and_no_forbidden_claims(self):
        for tmpl in EXP.ALLOWED_TEMPLATES:
            pack = EXP.export_evidence_pack(self.single_cert, template=tmpl)
            self.assertEqual(pack["draft_template_status"], "DRAFT_AWAITING_LAW_REVIEW")
            self.assertEqual(pack["template"], tmpl)
            raw = json.dumps(pack).lower()
            for forbidden in ("compli" "ant", "certi" "fied", "vali" "dated", "bias" "-free", "traceability"):
                self.assertNotIn(forbidden, raw)

    def test_cli_exports_all_formats(self):
        cert_path = self.tmp / "cert.json"
        CERT.write_certificate(cert_path, self.single_cert)
        out_json = self.tmp / "flat.json"
        out_csv = self.tmp / "flat.csv"
        out_pack = self.tmp / "pack.json"
        self.assertEqual(EXP_CLI.main(["--in", str(cert_path), "--format", "json", "--out", str(out_json)]), 0)
        self.assertEqual(EXP_CLI.main(["--in", str(cert_path), "--format", "csv", "--out", str(out_csv)]), 0)
        self.assertEqual(
            EXP_CLI.main([
                "--in", str(cert_path), "--format", "evidence-pack",
                "--template", "eu_ai_act_art15", "--out", str(out_pack),
            ]),
            0,
        )
        self.assertEqual(json.loads(out_json.read_text(encoding="utf-8"))["u_c"], "not yet measured")
        self.assertIn("not yet measured", out_csv.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(out_pack.read_text(encoding="utf-8"))["template"], "eu_ai_act_art15")


if __name__ == "__main__":
    unittest.main()
