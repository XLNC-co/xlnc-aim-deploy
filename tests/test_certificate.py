# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Tests for xlnc.aim.certificate.v1 issuance, signing, verification, PDF/QR determinism, and GUM u_c.

Offline only. Throwaway Ed25519 keys generated in tests; never touches production keys or network.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import _cert_pdf as CERT_PDF  # noqa: E402
from aim.deploy import certificate as CERT  # noqa: E402
from aim.deploy import pack_signature as PS  # noqa: E402
from aim.deploy import run_record as RR  # noqa: E402
from aim.deploy import uncertainty as UNC  # noqa: E402
from aim.deploy.tools import certificate as CERT_CLI  # noqa: E402
from aim.deploy.tools import score_order  # noqa: E402

ORDER_L10 = TREE / "data" / "seat_orders" / "order_l10.json"
TERMS_DEMO = {
    "account_id": "acct-demo-0001",
    "accepted_utc": "2027-01-02T01:00:00Z",
    "terms_sha256": "a" * 64,
    "acceptance_record_id": "acc-rec-0001",
}
SHAREABLE_TERMS = {
    "accepted_utc": "2027-01-02T01:00:00Z",
    "terms_sha256": "a" * 64,
    "acceptance_record_id": "acc-rec-0001",
}
ACCEPTANCE_RECORD_DEMO = {
    "schema": "xlnc.aim.terms_acceptance_record.v1",
    "account_id": "acct-demo-0001",
    "person": "PRIVATE PERSON NAME NEVER IN CERT",
    "accepted_utc": "2027-01-02T01:00:00Z",
    "terms_sha256": "a" * 64,
    "record_id": "acc-rec-0001",
}


def _signed_pack_fixture(rec: dict) -> dict:
    from aim.deploy import run_record as _RR
    rec["pack"]["signature_status"] = "SIGNED / CURRENT"
    rec.pop("record_sha256", None)
    rec["record_sha256"] = _RR.record_digest(rec)
    return rec


def _make_real_record(tmp: Path) -> dict:
    rec_path = tmp / "run_record.json"
    env = {
        "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z",
        "AIM_PACKS_DIR": str(tmp / "empty_store"),
    }
    (tmp / "empty_store").mkdir(exist_ok=True)
    with mock.patch.dict(os.environ, env, clear=False):
        rc = score_order.main(["--order", str(ORDER_L10), "--record", str(rec_path)])
    assert rc == 0, f"score_order failed with {rc}"
    return _signed_pack_fixture(json.loads(rec_path.read_text(encoding="utf-8")))


class CertificateTests(unittest.TestCase):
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
        self.record = _make_real_record(self.tmp)
        self.seed = bytes.fromhex("22" * 32)
        self.pub_hex = PS.public_key_from_seed(self.seed).hex()
        self.key_id = "test-cert-key-v1"
        self.trusted = {self.key_id: self.pub_hex}

    def test_pinned_production_key_matches_sha256(self):
        self.assertEqual(list(CERT.XLNC_TRUSTED_CERT_PUBLIC_KEYS.keys()), ["xlnc-cert-2027-01-v1"])
        raw = bytes.fromhex(CERT.XLNC_CERT_PUBLIC_KEY_HEX)
        self.assertEqual(len(raw), 32)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), CERT.XLNC_CERT_PUBLIC_KEY_SHA256)
        # Never reuse the pack signing key for certificates.
        self.assertNotIn(PS.XLNC_ED25519_KEY_ID, CERT.XLNC_TRUSTED_CERT_PUBLIC_KEYS)
        self.assertNotEqual(CERT.XLNC_CERT_PUBLIC_KEY_HEX, PS.XLNC_ED25519_PUBLIC_KEY_HEX)

    def test_signed_round_trip_and_pure_python_verify(self):
        cert = CERT.issue_certificate(
            self.record,
            signing_seed=self.seed,
            key_id=self.key_id,
            terms_acceptance=TERMS_DEMO,
        )
        self.assertEqual(cert["schema"], "xlnc.aim.certificate.v1")
        self.assertEqual(cert["title"], "AIM certificate")
        self.assertEqual(cert["status_label"], "SIGNED")
        self.assertNotIn("compression_spec", cert["run_record_ref"])
        self.assertNotIn("canonical-json-ascii-gzip-level9-mtime0-osff", json.dumps(cert))
        self.assertFalse(cert["sample"])
        self.assertEqual(cert["terms_acceptance"], SHAREABLE_TERMS)
        self.assertNotIn("account_id", cert["terms_acceptance"])

        rep = CERT.verify_certificate(cert, trusted_public_keys=self.trusted, run_record=self.record)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["status"], "VERIFIED_TRUSTED")

        # Pure-Python verifier must also accept the signature (numpy-only install path).
        pub = bytes.fromhex(self.pub_hex)
        sig = bytes.fromhex(cert["signature"]["signature_hex"])
        self.assertTrue(PS._verify_pure(pub, CERT.signing_payload(cert), sig))

    def test_tamper_detection_any_byte(self):
        cert = CERT.issue_certificate(self.record, signing_seed=self.seed, key_id=self.key_id)
        # Tamper measurement location
        bad = copy.deepcopy(cert)
        bad["measurement"]["location"] += 0.0001
        rep = CERT.verify_certificate(bad, trusted_public_keys=self.trusted)
        self.assertFalse(rep["ok"])
        self.assertIn("Ed25519 signature verification failed", rep["errors"])

        # Tamper a single hex nibble in signature
        bad_sig = copy.deepcopy(cert)
        h = bad_sig["signature"]["signature_hex"]
        flipped = ("0" if h[0] != "0" else "1") + h[1:]
        bad_sig["signature"]["signature_hex"] = flipped
        rep2 = CERT.verify_certificate(bad_sig, trusted_public_keys=self.trusted)
        self.assertFalse(rep2["ok"])

        # Tamper status_label
        bad_lbl = copy.deepcopy(cert)
        bad_lbl["status_label"] = "COMMUNITY / UNSIGNED"
        rep3 = CERT.verify_certificate(bad_lbl, trusted_public_keys=self.trusted)
        self.assertFalse(rep3["ok"])

    def test_wrong_key_and_unknown_key_id(self):
        cert = CERT.issue_certificate(self.record, signing_seed=self.seed, key_id=self.key_id)
        other_seed = bytes.fromhex("33" * 32)
        other_pub = PS.public_key_from_seed(other_seed).hex()

        # Wrong public key mapped to the same key_id
        rep_wrong = CERT.verify_certificate(cert, trusted_public_keys={self.key_id: other_pub})
        self.assertFalse(rep_wrong["ok"])

        # Unknown key_id (default production key set does not trust throwaway test key)
        rep_unknown = CERT.verify_certificate(cert)
        self.assertFalse(rep_unknown["ok"])
        self.assertTrue(any("Unknown or untrusted key_id" in e for e in rep_unknown["errors"]))

    def test_unsigned_labeling(self):
        cert = CERT.issue_certificate(self.record)
        self.assertEqual(cert["status_label"], "COMMUNITY / UNSIGNED")
        self.assertIsNone(cert["signature"])
        self.assertIn("COMMUNITY / UNSIGNED", cert["notices"]["unsigned_warning"])
        self.assertIn("Not a credential", cert["notices"]["unsigned_warning"])

        rep = CERT.verify_certificate(cert, run_record=self.record)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["status"], "UNSIGNED")

    def test_refusal_cases(self):
        # 1. Mock run
        mock_rec = copy.deepcopy(self.record)
        mock_rec["ratings_source"] = "mock"
        mock_rec["record_sha256"] = RR.record_digest(mock_rec)
        with self.assertRaises(CERT.CertificateError):
            CERT.issue_certificate(mock_rec)

        # 2. Incomplete run
        inc_rec = copy.deepcopy(self.record)
        inc_rec["status"] = "INCOMPLETE"
        inc_rec["record_sha256"] = RR.record_digest(inc_rec)
        with self.assertRaises(CERT.CertificateError):
            CERT.issue_certificate(inc_rec)

        # 3. Refused run
        ref_rec = copy.deepcopy(self.record)
        ref_rec["status"] = "REFUSED"
        ref_rec["record_sha256"] = RR.record_digest(ref_rec)
        with self.assertRaises(CERT.CertificateError):
            CERT.issue_certificate(ref_rec)

        # 4. Raw judge reply present
        raw_rec = copy.deepcopy(self.record)
        raw_rec["judges"] = [{"judge": "j1", "reply_text": "raw judge text"}]
        raw_rec["record_sha256"] = RR.record_digest(raw_rec)
        with self.assertRaises(CERT.CertificateError):
            CERT.issue_certificate(raw_rec)

        # 5. Tampered record_sha256
        bad_rec = copy.deepcopy(self.record)
        bad_rec["record_sha256"] = "0" * 64
        with self.assertRaises(CERT.CertificateError):
            CERT.issue_certificate(bad_rec)

        # 6. Empty scope or empty non_claims
        with self.assertRaises(CERT.CertificateError):
            CERT.issue_certificate(self.record, scope_statements=[])
        with self.assertRaises(CERT.CertificateError):
            CERT.issue_certificate(self.record, non_claims=[])

    def test_deterministic_compression(self):
        c1 = CERT.compress_record(self.record)
        c2 = CERT.compress_record(copy.deepcopy(self.record))
        self.assertEqual(c1, c2)
        # RFC 1952 gzip header: 1f 8b 08 00, mtime=00000000, xfl=02, os=ff
        self.assertEqual(c1[:10], bytes.fromhex("1f8b08000000000002ff"))
        self.assertEqual(CERT.compressed_record_sha256(self.record), hashlib.sha256(c1).hexdigest())

    def test_no_calendar_expiry_field(self):
        cert = CERT.issue_certificate(self.record, signing_seed=self.seed, key_id=self.key_id)
        self.assertEqual(cert["validity"]["model"], "EVIDENCE_BASED_NO_CALENDAR_EXPIRY")
        raw_json = CERT.canonical_json(cert).decode("ascii")
        for forbidden in CERT.FORBIDDEN_EXPIRY_KEYS:
            self.assertNotIn(f'"{forbidden}"', raw_json)

        # Injecting an expiry field fails verification
        bad = copy.deepcopy(cert)
        bad["validity"]["expires_at"] = "2028-01-01T00:00:00Z"
        rep = CERT.verify_certificate(bad, trusted_public_keys=self.trusted)
        self.assertFalse(rep["ok"])

    def test_redline6_and_partial_range_and_scope_nonclaims_in_json_and_all_pdfs(self):
        from pypdf import PdfReader

        cases = [
            ("signed", CERT.issue_certificate(self.record, signing_seed=self.seed, key_id=self.key_id, terms_acceptance=TERMS_DEMO)),
            ("unsigned", CERT.issue_certificate(self.record)),
            ("sample", CERT.issue_certificate(self.record, signing_seed=self.seed, key_id="xlnc-cert-SAMPLE-TEST-KEY", sample=True)),
        ]
        for label, cert in cases:
            with self.subTest(case=label):
                # JSON checks
                self.assertEqual(cert["surveillance"]["statement"], CERT.LINKING_ERROR_UNMEASURED_STATEMENT)
                self.assertIn(CERT.DECISION_RULE_REDLINE6_STATEMENT, cert["decision_rule_statement"])
                self.assertEqual(cert["decision_rule_statement"], CERT.DECISION_RULE_REDLINE6_STATEMENT)
                self.assertNotIn(CERT.DECISION_RULE_RESEARCH_STATEMENT, cert["decision_rule_statement"])
                self.assertEqual(cert["uncertainty"]["recorded_range_label"], CERT.RECORDED_RANGE_LABEL)
                self.assertIn("This partial range is not a 95% interval.", cert["uncertainty"]["recorded_range_label"])
                self.assertEqual(cert["uncertainty"]["recorded_range_label"], CERT.RECORDED_RANGE_LABEL)
                self.assertIsNone(cert["uncertainty"]["u_c"])
                self.assertIsNone(cert["uncertainty"]["k"])
                self.assertIsNone(cert["uncertainty"]["expanded_uncertainty_95_logit"])
                self.assertIsNone(cert["uncertainty"]["interval_95"])
                self.assertIsNone(cert["decision_rule"])

                # Deterministic PDF checks (two runs -> identical bytes)
                p1 = CERT_PDF.render_certificate_pdf(cert)
                p2 = CERT_PDF.render_certificate_pdf(cert)
                self.assertEqual(p1, p2)
                self.assertEqual(CERT_PDF.extract_certificate_from_pdf(p1), cert)

                pdf_file = self.tmp / f"{label}.pdf"
                pdf_file.write_bytes(p1)
                reader = PdfReader(str(pdf_file))
                self.assertEqual(len(reader.pages), 1)
                text = " ".join(reader.pages[0].extract_text().split())

                self.assertIn(CERT.LINKING_ERROR_UNMEASURED_STATEMENT, text)
                self.assertIn(CERT.DECISION_RULE_REDLINE6_STATEMENT, text)
                self.assertNotIn(CERT.DECISION_RULE_RESEARCH_STATEMENT, text)
                self.assertIn(CERT.RECORDED_RANGE_LABEL, text)
                self.assertIn("SCOPE", text)
                self.assertIn("WHAT THIS CERTIFICATE DOES NOT CLAIM", text)
                self.assertIn("u_c = not yet measured", text)
                self.assertIn("U95 = not yet measured", text)
                if label == "sample":
                    self.assertIn("SAMPLE", text)
                    self.assertIn("not a certificate", text)
                    self.assertEqual(cert["terms_acceptance"], {"accepted_utc": None, "terms_sha256": None, "acceptance_record_id": None})

    def test_qr_url_payload_and_matrix(self):
        cert = CERT.issue_certificate(self.record, signing_seed=self.seed, key_id=self.key_id)
        url = CERT.verify_url_for(cert)
        self.assertTrue(url.startswith("https://xlnc.co/verify?"))
        self.assertIn(f"id={cert['certificate_id']}", url)
        self.assertIn(f"sha256={CERT.certificate_sha256(cert)}", url)
        self.assertIn(f"key={self.key_id}", url)
        mat = CERT_PDF.encode_qr_matrix(url)
        self.assertGreaterEqual(len(mat), 21)
        self.assertEqual(len(mat), len(mat[0]))

    def test_random_128bit_certificate_ids(self):
        c1 = CERT.issue_certificate(self.record)
        c2 = CERT.issue_certificate(self.record)
        self.assertNotEqual(c1["certificate_id"], c2["certificate_id"])
        self.assertRegex(c1["certificate_id"], r"^XLNC-CERT-[0-9a-f]{32}$")
        self.assertNotIn(self.record["run_id"], c1["certificate_id"])
        self.assertNotIn(self.record["pack"]["pack_id"], c1["certificate_id"])

    def test_terms_checkbox_constant_and_acceptance_record_privacy(self):
        self.assertEqual(
            CERT.TERMS_ACCEPTANCE_CHECKBOX_LABEL,
            "I agree to the XLNC Terms of Service, including the AIM certificates section.",
        )
        self.assertEqual(CERT.TERMS_OF_SERVICE_URL, "https://xlnc.co/terms#aim-certificates")
        self.assertFalse(CERT.TERMS_ACCEPTANCE_CHECKBOX_DEFAULT_CHECKED)

        # Shareable subset strips 'person'
        shareable = CERT.validate_acceptance_record(ACCEPTANCE_RECORD_DEMO)
        self.assertNotIn("person", shareable)
        self.assertEqual(shareable, SHAREABLE_TERMS)
        self.assertNotIn("account_id", shareable)

        # Rejecting 'person' if passed directly into certificate terms_acceptance
        with self.assertRaises(CERT.CertificateError):
            CERT.issue_certificate(self.record, terms_acceptance={"person": "Should Fail"})

    def test_cli_acceptance_record_required_for_non_sample_and_strips_person(self):
        rec_file = self.tmp / "rec.json"
        rec_file.write_text(json.dumps(self.record), encoding="utf-8")
        acc_file = self.tmp / "acceptance.json"
        acc_file.write_text(json.dumps(ACCEPTANCE_RECORD_DEMO), encoding="utf-8")
        bad_acc = self.tmp / "bad_acc.json"
        bad_acc.write_text(json.dumps({"schema": "xlnc.aim.terms_acceptance_record.v1", "account_id": "a"}), encoding="utf-8")
        out_json = self.tmp / "out.json"
        out_pdf = self.tmp / "out.pdf"
        key_file = self.tmp / "seed.hex"
        key_file.write_text(self.seed.hex(), encoding="ascii")

        # Missing --acceptance-record -> CLI refuses non-SAMPLE
        self.assertNotEqual(CERT_CLI.main(["issue", "--record", str(rec_file), "--out", str(out_json)]), 0)
        self.assertFalse(out_json.exists())

        # Invalid --acceptance-record -> CLI refuses
        self.assertNotEqual(
            CERT_CLI.main(["issue", "--record", str(rec_file), "--out", str(out_json), "--acceptance-record", str(bad_acc)]),
            0,
        )

        # Valid --acceptance-record -> succeeds, and person's name is NEVER in JSON or PDF
        rc_ok = CERT_CLI.main([
            "issue", "--record", str(rec_file), "--out", str(out_json), "--pdf", str(out_pdf),
            "--key-file", str(key_file), "--key-id", self.key_id,
            "--acceptance-record", str(acc_file),
            "--measured-model", "test-llm",
            "--measured-model-version", "test-version",
        ])
        self.assertEqual(rc_ok, 0)
        self.assertNotIn("PRIVATE PERSON NAME", out_json.read_text(encoding="utf-8"))
        self.assertNotIn(b"PRIVATE PERSON NAME", out_pdf.read_bytes())

        rc_ver = CERT_CLI.main([
            "verify", str(out_pdf), "--record", str(rec_file),
            "--public-key", f"{self.key_id}={self.pub_hex}",
        ])
        self.assertEqual(rc_ver, 0)

        # --sample succeeds without --acceptance-record and sets all terms_acceptance fields to None
        sample_json = self.tmp / "sample.json"
        self.assertEqual(CERT_CLI.main(["issue", "--record", str(rec_file), "--out", str(sample_json), "--sample"]), 0)
        sdoc = json.loads(sample_json.read_text(encoding="utf-8"))
        self.assertTrue(sdoc["sample"])
        self.assertEqual(
            sdoc["terms_acceptance"],
            {"accepted_utc": None, "terms_sha256": None, "acceptance_record_id": None},
        )

    def test_status_list_fixed_reasons_and_no_extra_fields(self):
        good = {
            "schema": "xlnc.aim.certificate_status.v1",
            "updated_utc": "2027-01-02T00:00:00Z",
            "certificates": [
                {"id": "XLNC-CERT-1", "status": "valid", "date": "2027-01-02", "reason": None},
                {"id": "XLNC-CERT-2", "status": "withdrawn", "date": "2027-01-02", "reason": "Anchor drift detected"},
            ],
        }
        CERT.validate_status_list(good)
        # All 6 fixed reasons accepted
        for reason in CERT.ALLOWED_STATUS_REASONS:
            CERT.validate_status_list({
                "schema": "xlnc.aim.certificate_status.v1",
                "updated_utc": "2027-01-02T00:00:00Z",
                "certificates": [{"id": "X", "status": "withdrawn", "date": "2027-01-02", "reason": reason}],
            })
        # Free-text reason rejected
        with self.assertRaises(CERT.CertificateError):
            CERT.validate_status_list({
                "schema": "xlnc.aim.certificate_status.v1",
                "updated_utc": "2027-01-02T00:00:00Z",
                "certificates": [{"id": "X", "status": "withdrawn", "date": "2027-01-02", "reason": "Custom free text"}],
            })
        # Extra field (e.g. customer name or model) rejected
        with self.assertRaises(CERT.CertificateError):
            CERT.validate_status_list({
                "schema": "xlnc.aim.certificate_status.v1",
                "updated_utc": "2027-01-02T00:00:00Z",
                "certificates": [{"id": "X", "status": "valid", "date": "2027-01-02", "reason": None, "model": "foo"}],
            })

    def test_uncertainty_gum_u_c_and_non_double_counting(self):
        # 1. Incomplete budget -> u_c, k, U95 are None
        part = UNC.compute_u_c(se_reported=0.40, u_step_obs=None, u_link_net=0.05, u_drift=None, u_model=None)
        self.assertFalse(part.all_measured)
        self.assertIsNone(part.u_c)
        self.assertIsNone(part.k)
        self.assertIsNone(part.expanded_uncertainty_95_logit)

        # 2. All measured with nu_eff >= 30 -> k = 2.00
        full = UNC.compute_u_c(
            se_reported=0.30,
            u_step_obs=0.10,
            u_link_net=0.05,
            u_drift=0.04,
            u_model=0.02,
            location=1.0,
            df_reported=60,
            df_step_obs=60,
            df_link=60,
            df_drift=60,
            df_model=50,
        )
        expected_uc = math.sqrt(0.30**2 + 0.10**2 + 0.05**2 + 0.04**2 + 0.02**2)
        self.assertTrue(full.all_measured)
        self.assertAlmostEqual(full.u_c, expected_uc, places=9)
        self.assertGreaterEqual(full.nu_eff, 30)
        self.assertEqual(full.k, 2.00)
        self.assertAlmostEqual(full.expanded_uncertainty_95_logit, 2.00 * expected_uc, places=9)

        # 3. Welch-Satterthwaite low df -> exact Student-t (U_C_METHOD.md examples: df=16 -> 2.12, df=10 -> 2.23)
        self.assertEqual(UNC.student_t_975(16), 2.12)
        self.assertEqual(UNC.student_t_975(10), 2.23)
        low_df = UNC.compute_u_c(
            se_reported=0.50,
            u_step_obs=0.0,
            u_link_net=0.0,
            u_drift=0.0,
            u_model=0.0,
            df_reported=10,
        )
        self.assertEqual(low_df.nu_eff, 10)
        self.assertEqual(low_df.k, 2.23)

        # 4. Non-double-counting 0.19 logit on rc-frozen deepseek-v4-1-flash-1017
        nodup = UNC.compute_u_c(
            se_reported=0.45,
            u_step_obs=0.05,
            u_link_net=0.19,
            u_drift=0.02,
            u_model=0.03,
            df_reported=60,
            df_step_obs=60,
            df_link=60,
            df_drift=2,
            df_model=8,
            pack_id="rc-frozen-20261025-l8l12",
            judge_identities=["deepseek-v4-1-flash-1017"],
        )
        self.assertAlmostEqual(nodup.u_c, math.sqrt(0.45**2 + 0.05**2 + 0.02**2 + 0.03**2), places=9)

        # 5. Location-minus-cut covariance propagation reduces variance when cov > 0
        indep = UNC.compute_u_c(
            se_reported=0.30, u_step_obs=0.0, u_link_net=0.10, u_drift=0.0, u_model=0.0,
            df_reported=60, df_link=60, cut_se=0.10, cov_theta_cut=0.0,
        )
        corr = UNC.compute_u_c(
            se_reported=0.30, u_step_obs=0.0, u_link_net=0.10, u_drift=0.0, u_model=0.0,
            df_reported=60, df_link=60, cut_se=0.10, cov_theta_cut=0.005,
        )
        self.assertLess(corr.u_c, indep.u_c)
        self.assertAlmostEqual(corr.u_c, math.sqrt(0.30**2 + 0.10**2 + 0.10**2 - 2 * 0.005), places=9)

    def test_linking_error_table_rc_frozen_vs_r5(self):
        # Research #27: rc-frozen L10/L11 display_enabled is false (0.19 is a Deming allowance
        # already inside the deepseek seat SE; frame_link is NOT_MEASURED -> prints "not yet measured").
        linked_default = UNC.lookup_linking_error("rc-frozen-20261025-l8l12", 10, ["deepseek-v4-1-flash-1017"])
        self.assertFalse(linked_default["measured"])
        self.assertIsNone(linked_default["linking_error_logit"])

        native_default = UNC.lookup_linking_error("rc-frozen-20261025-l8l12", 11, ["mistral-small-3-2-24b-instruct"])
        self.assertFalse(native_default["measured"])
        self.assertIsNone(native_default["linking_error_logit"])

        # Stored rows remain readable with allow_unapproved=True
        linked = UNC.lookup_linking_error(
            "rc-frozen-20261025-l8l12", 10, ["deepseek-v4-1-flash-1017"], allow_unapproved=True
        )
        self.assertTrue(linked["measured"])
        self.assertEqual(linked["linking_error_logit"], 0.19)
        self.assertEqual(linked["u_link_net_logit"], 0.0)

        # r5 is data-driven and disabled until owner display approval
        r5 = UNC.lookup_linking_error("cal_2027_01_b9offset_only_r5", 10, ["mistral-small-3-2-24b-instruct"])
        self.assertFalse(r5["measured"])
        self.assertIsNone(r5["linking_error_logit"])

        # Enabling allow_unapproved reads r5's measured value from the same table
        r5_on = UNC.lookup_linking_error(
            "cal_2027_01_b9offset_only_r5", 10, ["mistral-small-3-2-24b-instruct"], allow_unapproved=True
        )
        self.assertTrue(r5_on["measured"])
        self.assertAlmostEqual(r5_on["linking_error_logit"], 0.0429, places=4)


    def test_measured_model_fields_and_pdf(self):
        from pypdf import PdfReader
        cert = CERT.issue_certificate(
            self.record,
            signing_seed=self.seed,
            key_id=self.key_id,
            terms_acceptance=TERMS_DEMO,
            measured_model="synthetic-model",
            measured_model_version="v-test",
        )
        self.assertEqual(cert["measured_model"], {"name": "synthetic-model", "version": "v-test"})
        pdf = CERT_PDF.render_certificate_pdf(cert)
        printed = CERT_PDF.extract_printed_page_text(pdf)
        self.assertIn("Measured LLM: synthetic-model", printed)
        self.assertIn("Model version: v-test", printed)
        self.assertIn(cert["certificate_id"], printed)
        self.assertIn(cert["run_record_ref"]["record_sha256"], printed)
        self.assertEqual(CERT_PDF.check_pdf_page_binding(pdf, cert), [])
        path = self.tmp / "model.pdf"
        path.write_bytes(pdf)
        self.assertEqual(len(PdfReader(str(path)).pages), 1)

        with self.assertRaises(CERT.CertificateError):
            self._issue_certificate_orig(self.record)
        with self.assertRaises(CERT.CertificateError):
            self._issue_certificate_orig(self.record, measured_model="test-llm")
        sample_blank = self._issue_certificate_orig(self.record, sample=True)
        self.assertEqual(sample_blank["measured_model"], {"name": None, "version": None})

    def test_pdf_page_binding_detects_printed_change(self):
        cert = CERT.issue_certificate(self.record, signing_seed=self.seed, key_id=self.key_id)
        pdf = CERT_PDF.render_certificate_pdf(cert)
        comp = cert["run_record_ref"]["record_sha256"].encode("ascii")
        self.assertIn(comp, pdf)
        altered = pdf.replace(comp, b"0" * 64, 1)
        errors = CERT_PDF.check_pdf_page_binding(altered, CERT_PDF.extract_certificate_from_pdf(altered))
        self.assertTrue(errors)
        self.assertTrue(any("record_sha256" in e for e in errors))

    def test_status_list_signature_domain_and_unknown_on_failure(self):
        status = {
            "schema": "xlnc.aim.certificate_status.v1",
            "updated_utc": "2027-01-02T00:00:00Z",
            "certificates": [
                {"id": "XLNC-CERT-1", "status": "valid", "date": "2027-01-02", "reason": None},
            ],
        }
        missing = CERT.verify_status_list(status, trusted_public_keys=self.trusted)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["status_trust"], "unknown")

        signed = CERT.sign_status_list(status, signing_seed=self.seed, key_id=self.key_id)
        ok = CERT.verify_status_list(signed, trusted_public_keys=self.trusted)
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(ok["status_trust"], "signed")
        self.assertEqual(signed["signature"]["domain_prefix"], "xlnc.aim.certificate.status.v1\\x00")

        bad = dict(signed)
        bad["certificates"] = [{"id": "XLNC-CERT-1", "status": "withdrawn", "date": "2027-01-02", "reason": "Misuse"}]
        failed = CERT.verify_status_list(bad, trusted_public_keys=self.trusted)
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["status_trust"], "unknown")

        # A certificate signature must not verify as a status-list signature.
        other = CERT.sign_status_list(status, signing_seed=self.seed, key_id=self.key_id)
        payload_cert_domain = CERT.DOMAIN_PREFIX + CERT.canonical_json({k: v for k, v in other.items() if k != "signature"})
        pub = bytes.fromhex(self.pub_hex)
        self.assertFalse(CERT.verify_ed25519(pub, payload_cert_domain, bytes.fromhex(other["signature"]["signature_hex"])))


    def test_production_requires_measured_model_and_approved_statements(self):
        with self.assertRaises(CERT.CertificateError):
            self._issue_certificate_orig(self.record, measured_model_version="v1")
        cert = self._issue_certificate_orig(
            self.record, measured_model="test-llm", measured_model_version="test-version", terms_acceptance=TERMS_DEMO
        )
        self.assertEqual(cert["measured_model"], {"name": "test-llm", "version": "test-version"})
        self.assertIn(CERT.APPROVED_SCOPE_STATEMENT, cert["scope"]["statements"])
        self.assertEqual(cert["scope"]["subject_scope"], CERT.APPROVED_SCOPE_STATEMENT)
        self.assertIn(CERT.EMPLOYMENT_USE_STATEMENT, cert["non_claims"])
        self.assertNotIn("method", cert["measurement"])
        with self.assertRaises(CERT.CertificateError):
            self._issue_certificate_orig(
                self.record,
                measured_model="test-llm",
                measured_model_version="test-version",
                scope_statements=["something else"],
            )


    def test_library_requires_terms_and_rejects_caller_id_and_account_id(self):
        with self.assertRaises(CERT.CertificateError):
            self._issue_certificate_orig(
                self.record, measured_model="test-llm", measured_model_version="test-version"
            )
        with self.assertRaises(CERT.CertificateError):
            CERT.issue_certificate(self.record, certificate_id="XLNC-CERT-" + "ab" * 16)
        cert = CERT.issue_certificate(self.record)
        self.assertNotIn("account_id", cert["terms_acceptance"])
        self.assertEqual(cert["measurement"]["method_name"], "AIM measurement method")
        self.assertNotIn("latent-trait", json.dumps(cert))
        self.assertNotIn("seat_thresholds_pinned_engine_widen_se", json.dumps(cert))
        self.assertIn(CERT.INDEPENDENT_EVALUATION_STATEMENT, cert["non_claims"])
        self.assertIn(CERT.SUPPLIER_QUALIFICATION_STATEMENT, cert["non_claims"])
        self.assertIn("does not by itself withdraw this certificate", cert["validity"]["summary"])

    def test_pdf_rerender_detects_edited_visible_values(self):
        cert = CERT.issue_certificate(self.record, signing_seed=self.seed, key_id=self.key_id)
        pdf = CERT_PDF.render_certificate_pdf(cert)
        self.assertEqual(CERT_PDF.check_pdf_matches_rerender(pdf, cert), [])
        for field, value in (("location", 1.234), ("se", 9.876)):
            edited = copy.deepcopy(cert)
            if field == "location":
                edited["measurement"]["location"] = value
            else:
                edited["uncertainty"]["se"] = value
            # The signed JSON is unchanged; the printed page is edited by changing a drawn value.
            # Simulate an edited page by rendering a certificate whose printed numbers differ,
            # then checking those bytes against the original embedded JSON.
            altered_pdf = CERT_PDF.render_certificate_pdf(edited)
            self.assertNotEqual(altered_pdf, pdf)
            self.assertTrue(CERT_PDF.check_pdf_matches_rerender(altered_pdf, cert))
        edited_scope = copy.deepcopy(cert)
        edited_scope["scope"]["statements"] = ["edited scope string"]
        altered_scope_pdf = CERT_PDF.render_certificate_pdf(edited_scope)
        self.assertTrue(CERT_PDF.check_pdf_matches_rerender(altered_scope_pdf, cert))

    def test_invalid_status_reasons_are_limited(self):
        ok = {
            "schema": "xlnc.aim.certificate_status.v1",
            "updated_utc": "2027-01-02T00:00:00Z",
            "certificates": [{
                "id": "XLNC-CERT-" + "cd" * 16,
                "status": "invalid",
                "date": "2027-01-02",
                "reason": "Endpoint changed",
            }],
        }
        CERT.validate_status_list(ok)
        bad = copy.deepcopy(ok)
        bad["certificates"][0]["reason"] = "Misuse"
        with self.assertRaises(CERT.CertificateError):
            CERT.validate_status_list(bad)


    def test_research_se_label_dof_and_linking_display(self):
        cert = CERT.issue_certificate(self.record)
        printed = CERT_PDF.extract_printed_page_text(CERT_PDF.render_certificate_pdf(cert))
        self.assertNotIn("SE (independence)", printed)
        self.assertIn("Standard error (SE), corrected for dependence between ratings and judges:", printed)
        self.assertNotIn("se_independence", cert["uncertainty"])
        self.assertIsNone(cert["uncertainty"]["u_c"])
        self.assertIsNone(cert["uncertainty"]["k"])
        self.assertIsNone(cert["uncertainty"]["expanded_uncertainty_95_logit"])
        for field in ("method_status", "nu_eff", "nu_meas", "nu_seat", "nu_drift", "nu_step_obs", "nu_model", "nu_link"):
            self.assertNotIn(field, cert["uncertainty"])
        self.assertEqual(cert["uncertainty"]["status"], "not yet measured")
        table = json.loads((TREE / "aim" / "deploy" / "schemas" / "linking_error_table_v1.json").read_text(encoding="utf-8"))
        rows = [row for row in table["rows"] if row["pack"] == "rc-frozen-20261025-l8l12" and row["level"] in (10, 11)]
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertFalse(row["display_enabled"])
        for level in (10, 11):
            info = UNC.lookup_linking_error("rc-frozen-20261025-l8l12", level, ["deepseek-v4-1-flash-1017"])
            self.assertFalse(info["measured"])
            self.assertIsNone(info["linking_error_logit"])
            self.assertEqual(info["statement"] if "statement" in info else CERT.LINKING_ERROR_UNMEASURED_STATEMENT, CERT.LINKING_ERROR_UNMEASURED_STATEMENT)

    def test_public_certificate_omits_compression_spec(self):
        schema = json.loads((TREE / "aim" / "deploy" / "schemas" / "xlnc_aim_certificate_v1.schema.json").read_text(encoding="utf-8"))
        ref_schema = schema["properties"]["run_record_ref"]
        self.assertNotIn("compression_spec", ref_schema["required"])
        self.assertNotIn("compression_spec", ref_schema["properties"])
        self.assertFalse(ref_schema["additionalProperties"])
        issued = [
            CERT.issue_certificate(self.record, signing_seed=self.seed, key_id=self.key_id),
            CERT.issue_certificate(self.record),
            CERT.issue_certificate(self.record, signing_seed=self.seed, key_id="xlnc-cert-SAMPLE-TEST-KEY", sample=True),
        ]
        for cert in issued:
            self.assertNotIn("compression_spec", cert["run_record_ref"])
            self.assertTrue(set(ref_schema["required"]) <= set(cert["run_record_ref"]))
            self.assertTrue(set(cert["run_record_ref"]) <= set(ref_schema["properties"]))
            self.assertNotIn("compression_spec", CERT_PDF.extract_certificate_from_pdf(CERT_PDF.render_certificate_pdf(cert))["run_record_ref"])

    def test_qr_captions_are_readable(self):
        import re
        cert = CERT.issue_certificate(self.record, signing_seed=self.seed, key_id=self.key_id)
        pdf = CERT_PDF.render_certificate_pdf(cert)
        captions = re.findall(rb"q ([0-9.]+) ([0-9.]+) ([0-9.]+) rg BT /F[123] ([0-9.]+) Tf [0-9.]+ [0-9.]+ Td \((Key: [^)]*|SHA: [^)]*)\) Tj", pdf)
        self.assertEqual(len(captions), 2)
        for r, g, b, size, text in captions:
            self.assertGreaterEqual(float(size), 7.0)
            for channel in (r, g, b):
                self.assertLessEqual(float(channel), 0.25)


if __name__ == "__main__":
    unittest.main()
