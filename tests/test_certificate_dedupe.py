# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
from __future__ import annotations

import copy
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aim.deploy import _cert_pdf as PDF
from aim.deploy import certificate as CERT
from aim.deploy import pack_signature as PS
from test_certificate import TERMS_DEMO, _make_real_record


class CertificateDedupeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        record = _make_real_record(Path(self.tmp.name))
        self.seed = bytes.fromhex("22" * 32)
        self.keys = {"test-cert-key-v1": PS.public_key_from_seed(self.seed).hex()}
        self.cert = CERT.issue_certificate(
            record, signing_seed=self.seed, key_id="test-cert-key-v1",
            measured_model="test-llm", measured_model_version="test-version",
            terms_acceptance=TERMS_DEMO,
        )

    def render(self, cert):
        pdf = PDF.render_certificate_pdf(cert)
        self.assertEqual(pdf.count(b"/Type /Page "), 1)
        self.assertEqual(PDF.extract_certificate_from_pdf(pdf), cert)
        self.assertEqual(PDF.check_pdf_page_binding(pdf, cert), [])
        positions = [float(m.group(1)) for m in re.finditer(rb"/F[0-9] [0-9.]+ Tf [0-9.]+ ([0-9.]+) Td", pdf)]
        self.assertGreaterEqual(min(positions), 18.0)
        return " ".join(PDF.extract_printed_page_text(pdf).split())

    def assert_printed(self, cert):
        before = copy.deepcopy(cert)
        text = self.render(cert)
        self.assertEqual(cert, before)
        self.assertEqual(text.count(CERT.NON_ACCREDITATION_NOTICE), 1)
        self.assertLess(text.index(CERT.NON_ACCREDITATION_NOTICE), text.index("MEASUREMENT & UNCERTAINTY"))
        self.assertEqual(text.count(CERT.APPROVED_SCOPE_STATEMENT), 1)
        self.assertEqual(text.count(CERT.EMPLOYMENT_USE_STATEMENT), 1)
        self.assertNotIn("XLNC issues this certificate itself.", text)
        self.assertIn("This certificate is not an independent evaluation of the model's fitness for any purpose.", text)
        self.assertNotIn("This certificate applies only to the LLM and version named on it.", text)
        scope = "This certificate applies only to this LLM and version, on the scale and at the time stated here."
        self.assertIn("Measured LLM: test-llm", text)
        self.assertIn("Model version: test-version", text)
        self.assertIn(scope, text)
        self.assertIn("VALIDITY Validity is evidence-based with no calendar expiry.", text)
        self.assertNotIn("EVIDENCE_BASED_NO_CALENDAR_EXPIRY", text)
        self.assertIn("A new named LLM or model version does not by itself withdraw this certificate.", text)
        self.assertIn("Level requested: L10", text)
        self.assertNotIn("Level (named by caller)", text)
        for kept in (
            "NOT ACCREDITED | Self-declared XLNC measurement certificate | No calendar expiry",
            CERT.MEASURAND_STATEMENT,
            CERT.ATTESTATION_STATEMENT,
            CERT.CONFORMITY_ASSESSMENT_STATEMENT,
            CERT.SIGNATURE_MEANING_NOTICE,
            cert["uncertainty"]["recorded_range_label"],
            cert["surveillance"]["statement"],
            cert["pack"]["signature_status"],
            "level named by caller; this result makes no level claim",
            CERT.REPRODUCTION_NOTICE,
            "not yet measured",
        ):
            self.assertIn(" ".join(str(kept).split()), text)
        self.assertLess(text.index("Partial range:"), text.index(cert["uncertainty"]["recorded_range_label"]))

    def test_new_certificate_and_pdf(self):
        c = self.cert
        self.assertEqual(c["scope"]["subject_scope"], CERT.APPROVED_SCOPE_STATEMENT)
        self.assertEqual(c["attestation"], CERT.ATTESTATION_STATEMENT)
        self.assertEqual(len(c["non_claims"]), 9)
        for claim in (CERT.NON_ACCREDITATION_NOTICE, CERT.ATTESTATION_STATEMENT, CERT.EMPLOYMENT_USE_STATEMENT,
                      CERT.INDEPENDENT_EVALUATION_STATEMENT, CERT.CONFORMITY_ASSESSMENT_STATEMENT):
            self.assertIn(claim, c["non_claims"])
        self.assertTrue(CERT.verify_certificate(c, trusted_public_keys=self.keys)["ok"])
        self.assert_printed(c)

    def test_previously_issued_certificate_still_verifies(self):
        c = copy.deepcopy(self.cert)
        c["scope"]["subject_scope"] = CERT.LEGACY_APPROVED_SCOPE_STATEMENT
        c["scope"]["statements"] = [CERT.LEGACY_APPROVED_SCOPE_STATEMENT]
        replacements = {
            CERT.EMPLOYMENT_USE_STATEMENT: CERT.LEGACY_EMPLOYMENT_USE_STATEMENT,
            CERT.INDEPENDENT_EVALUATION_STATEMENT: CERT.LEGACY_INDEPENDENT_EVALUATION_STATEMENT,
        }
        c["non_claims"] = [replacements.get(x, x) for x in c["non_claims"]]
        c["validity"]["summary"] = c["validity"]["summary"].replace(
            "A new named LLM", "This certificate applies only to the LLM and version named on it. A new named LLM")
        c.pop("signature")
        pub, sig = CERT._sign_ed25519(self.seed, CERT.signing_payload(c))
        c["signature"] = {
            "algorithm": "Ed25519", "domain_prefix": CERT.DOMAIN_PREFIX_LABEL,
            "key_id": "test-cert-key-v1", "public_key_sha256": CERT.public_key_sha256(pub),
            "signature_hex": sig.hex(),
        }
        report = CERT.verify_certificate(c, trusted_public_keys=self.keys)
        self.assertTrue(report["ok"], report)
        self.assert_printed(c)

    def test_no_disclosure_removed_when_top_notice_differs(self):
        c = copy.deepcopy(self.cert)
        c["notices"]["non_accreditation"] = "Different notice."
        _, _, printed = PDF._printed_statements(c)
        self.assertIn(CERT.NON_ACCREDITATION_NOTICE, printed)

    def test_unapproved_scope_is_rejected(self):
        c = copy.deepcopy(self.cert)
        c["scope"]["subject_scope"] = "Unapproved scope."
        c["scope"]["statements"] = ["Unapproved scope."]
        report = CERT.verify_certificate(c, trusted_public_keys=self.keys)
        self.assertFalse(report["ok"])
        self.assertIn("Production certificate scope is missing the approved scope statement", report["errors"])


if __name__ == "__main__":
    unittest.main()
