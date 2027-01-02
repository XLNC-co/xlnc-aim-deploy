# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aim.deploy import _cert_pdf as PDF
from aim.deploy import certificate as C
from aim.deploy import certificate_multi as M
from aim.deploy import pack_signature as PS
from aim.deploy import run_record as RR
from test_certificate import TERMS_DEMO, _make_real_record
from test_certificate_multi import _make_record

EXPECTED = "Decision rule: none. This certificate reports a location and uncertainty only and makes no pass or fail decision."


class IssuanceGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.rec = _make_real_record(root)
        self.rec2 = _make_record(root, "second", 0.25)
        self.seed = bytes.fromhex("66" * 32)
        self.key = "xlnc-cert-SAMPLE-TEST-KEY"
        self.keys = {self.key: PS.public_key_from_seed(self.seed).hex()}
        self.log = root / "issuer.jsonl"

    def issue(self, kind, records=None, **kwargs):
        records = [self.rec, self.rec2] if records is None else records
        common = dict(signing_seed=self.seed, key_id=self.key, terms_acceptance=TERMS_DEMO,
                      issuer_log_path=self.log, **kwargs)
        if kind == "single":
            return C.issue_certificate(records[0], measured_model="test-llm",
                                       measured_model_version="test-version", **common)
        return M.issue_multi_certificate(records, **common)

    def changed(self, rec, status, missing=False):
        rec = copy.deepcopy(rec)
        if missing:
            rec["pack"].pop("signature_status", None)
        else:
            rec["pack"]["signature_status"] = status
        rec.pop("record_sha256", None)
        rec["record_sha256"] = RR.record_digest(rec)
        return rec

    def test_refuse_real_certificate_when_pack_is_not_signed(self):
        for kind in ("single", "multi"):
            for status in (None, "", "unsigned", "UNSIGNED", "COMMUNITY / UNSIGNED",
                           "UNKNOWN", "INVALID", "SIGNED BY A NON-XLNC KEY"):
                with self.subTest(kind=kind, status=status):
                    bad = self.changed(self.rec, status)
                    with mock.patch.object(C, "_sign_ed25519", wraps=C._sign_ed25519) as sign:
                        with self.assertRaises((C.CertificateError, ValueError, KeyError)):
                            self.issue(kind, [bad, self.rec2])
                        sign.assert_not_called()
                    self.assertFalse(self.log.exists())
            with self.subTest(kind=kind, missing=True):
                with self.assertRaises((C.CertificateError, ValueError, KeyError)):
                    self.issue(kind, [self.changed(self.rec, None, missing=True), self.rec2])
        bad2 = self.changed(self.rec2, "COMMUNITY / UNSIGNED")
        with self.assertRaises(C.CertificateError):
            self.issue("multi", [self.rec, bad2])
        real = self.issue("multi")
        self.log.unlink()
        with self.assertRaisesRegex(C.CertificateError, "calibration pack is not signed"):
            C.require_real_certificate_issuance(real, [self.rec, bad2])
        with self.assertRaisesRegex(C.CertificateError, "calibration pack is not signed"):
            self.issue("multi", [bad2, bad2])
        unsigned = self.changed(self.rec, "COMMUNITY / UNSIGNED")
        with self.assertRaisesRegex(C.CertificateError, "calibration pack is not signed"):
            self.issue("single", [unsigned, self.rec2])
        with self.assertRaisesRegex(C.CertificateError, "calibration pack is not signed"):
            C.issue_certificate(unsigned, measured_model="test-llm",
                                measured_model_version="test-version",
                                terms_acceptance=TERMS_DEMO)

    def test_refuse_real_certificate_when_sample_is_true(self):
        for kind in ("single", "multi"):
            with self.subTest(kind=kind):
                sample = self.issue(kind, sample=True)
                self.log.unlink()
                with self.assertRaisesRegex(C.CertificateError, "real certificate when sample is true"):
                    C.require_real_certificate_issuance(sample, [self.rec])

                # A caller requesting a real certificate cannot sign a document marked as a sample.
                original = C._check_issuance_mode

                def marked(cert, records, requested):
                    cert["sample"] = True
                    return original(cert, records, requested)

                with mock.patch.object(C, "_check_issuance_mode", side_effect=marked):
                    with mock.patch.object(C, "_sign_ed25519", wraps=C._sign_ed25519) as sign:
                        with self.assertRaisesRegex(C.CertificateError, "real certificate when sample is true"):
                            self.issue(kind, sample=False)
                        sign.assert_not_called()
                self.assertFalse(self.log.exists())

                rec = copy.deepcopy(self.rec)
                rec["sample"] = True
                rec.pop("record_sha256", None)
                rec["record_sha256"] = RR.record_digest(rec)
                with self.assertRaises((C.CertificateError, ValueError)):
                    self.issue(kind, [rec, self.rec2], sample=False)

    def test_sample_path_still_works(self):
        for kind in ("single", "multi"):
            for signed in (False, True):
                with self.subTest(kind=kind, signed=signed):
                    records = [self.rec, self.rec2]
                    if not signed:
                        records = [self.changed(r, "COMMUNITY / UNSIGNED") for r in records]
                    cert = self.issue(kind, records, sample=True)
                    self.assertIs(cert["sample"], True)
                    self.assertEqual(cert["status_label"], C.STATUS_SAMPLE)
                    self.assertEqual(cert["sample_notice"], C.SAMPLE_NOTICE)
                    if kind == "single":
                        report = C.verify_certificate(cert, trusted_public_keys=self.keys)
                    else:
                        report = M.verify_multi_certificate(cert, trusted_public_keys=self.keys)
                    self.assertTrue(report["ok"], report)
                    self.assertIn("SAMPLE", PDF.extract_printed_page_text(PDF.render_certificate_pdf(cert)))

    def test_real_certificate_with_signed_pack(self):
        for kind in ("single", "multi"):
            for status in ("SIGNED / CURRENT", "SIGNED / UPDATE AVAILABLE"):
                with self.subTest(kind=kind, status=status):
                    records = [self.changed(r, status) for r in (self.rec, self.rec2)]
                    cert = self.issue(kind, records)
                    self.assertIs(cert["sample"], False)
                    self.assertIsNotNone(cert["signature"])

    def test_decision_rule_statement_generated_and_printed(self):
        for kind in ("single", "multi"):
            for sample in (False, True):
                with self.subTest(kind=kind, sample=sample):
                    cert = self.issue(kind, sample=sample)
                    self.assertEqual(cert["decision_rule_statement"], EXPECTED)
                    self.assertIsNone(cert["decision_rule"])
                    text = " ".join(PDF.extract_printed_page_text(PDF.render_certificate_pdf(cert)).split())
                    self.assertEqual(text.count(EXPECTED), 1)
                    self.assertNotIn(C.LEGACY_DECISION_RULE_STATEMENT, text)
        self.assertEqual(C.displayed_decision_rule({}), EXPECTED)

    def test_previous_decision_rule_wording_still_verifies(self):
        cert = self.issue("single")
        cert["decision_rule_statement"] = C.LEGACY_DECISION_RULE_STATEMENT
        pub, sig = C._sign_ed25519(self.seed, C.signing_payload(cert))
        cert["signature"] = {"algorithm": "Ed25519", "key_id": self.key,
                             "public_key_sha256": C.public_key_sha256(pub),
                             "signature_hex": sig.hex()}
        report = C.verify_certificate(cert, trusted_public_keys=self.keys)
        self.assertTrue(report["ok"], report)
        with self.assertRaisesRegex(C.CertificateError, "current decision rule statement"):
            C._check_new_certificate_publication(cert, [self.rec], {}, False, sample=False)
