# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""2.3.0 public certificate fields, private endpoint identifiers, and legacy verification."""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import certificate as C  # noqa: E402
from aim.deploy import certificate_multi as M  # noqa: E402
from aim.deploy import _cert_pdf as PDF  # noqa: E402
from aim.deploy import certificate_export as EXP  # noqa: E402
from aim.deploy import pack_signature as PS  # noqa: E402
from aim.deploy import run_record as RR  # noqa: E402
from test_certificate_multi import _make_record, TERMS_DEMO  # noqa: E402

PUBLIC = "mistral-small-3-2-24b-instruct"
PRIVATE = [
    "https://private-judge.customer.example/v1/chat?token=secret-test-value",
    "customer-private-model-xyz",
]
OPAQUE = re.compile(r"customer-hosted endpoint \(ref ep_[0-9a-f]{16}\)")
REMOVED = {
    "domain_prefix", "compressed_record_sha256", "compression_spec", "method_status",
    "se_independence", "nu_eff", "nu_meas", "nu_seat", "nu_drift", "nu_step_obs",
    "nu_model", "nu_link", "surveillance_ref", "engine_py_blob_sha1",
    "artifact_py_blob_sha1", "certificate_py_blob_sha1", "step_values_sha256",
}


def keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from keys(v)


def schema_errors(value, schema, path="$"):
    """Check the JSON Schema keywords used by the certificate schemas."""
    errors = []
    types = {
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str),
        "boolean": lambda v: isinstance(v, bool),
        "null": lambda v: v is None,
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    }
    if "type" in schema:
        ts = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(types[t](value) for t in ts):
            return [f"{path}: wrong type"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: wrong constant")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: not in enum")
    if "anyOf" in schema and not any(not schema_errors(value, s, path) for s in schema["anyOf"]):
        errors.append(f"{path}: no allowed alternative")
    if "oneOf" in schema and sum(not schema_errors(value, s, path) for s in schema["oneOf"]) != 1:
        errors.append(f"{path}: not exactly one alternative")
    for s in schema.get("allOf", []):
        errors += schema_errors(value, s, path)
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                errors.append(f"{path}.{k}: missing")
        for k, v in value.items():
            if k in props:
                errors += schema_errors(v, props[k], f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}.{k}: not allowed")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: too few items")
        if "items" in schema:
            for i, v in enumerate(value):
                errors += schema_errors(v, schema["items"], f"{path}[{i}]")
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: too short")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: pattern mismatch")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: below minimum")
    return errors


class Certificate230Tests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = Path(td.name)
        self.seed = bytes.fromhex("44" * 32)
        self.key = "test-221-key"
        self.trusted = {self.key: PS.public_key_from_seed(self.seed).hex()}
        with contextlib.redirect_stdout(io.StringIO()):
            self.rec = _make_record(self.tmp, "one")
            self.rec2 = _make_record(self.tmp, "two", 0.25)

    @staticmethod
    def seal(r):
        r.pop("record_sha256", None)
        r["record_sha256"] = RR.record_digest(r)
        return r

    def with_judges(self, judges, base=None, host=None):
        r = copy.deepcopy(self.rec if base is None else base)
        template = r["result"]["judges"][0]
        entries = []
        for j in judges:
            e = copy.deepcopy(template)
            e["identity"] = j
            entries.append(e)
        r["result"]["judges"] = entries
        if host is not None:
            r["judges"] = [{"identity": j, "host": host} for j in judges]
        return self.seal(r)

    def issue(self, record=None, **kw):
        opts = dict(signing_seed=self.seed, key_id=self.key, measured_model="test-llm",
                    measured_model_version="test-version", terms_acceptance=TERMS_DEMO)
        opts.update(kw)
        return C.issue_certificate(self.rec if record is None else record, **opts)

    def multi(self, records=None, **kw):
        opts = dict(signing_seed=self.seed, key_id=self.key, terms_acceptance=TERMS_DEMO)
        opts.update(kw)
        if records is None:
            records = [self.rec, self.rec2]
        return M.issue_multi_certificate(records, **opts)

    def schemas(self):
        return [
            json.loads((TREE / "aim/deploy/schemas" / n).read_text())
            for n in ("xlnc_aim_certificate_v1.schema.json", "xlnc_aim_certificate_multi_v1.schema.json")
        ]

    def assert_private_absent(self, cert):
        raw = json.dumps(cert, ensure_ascii=False)
        for private in PRIVATE:
            self.assertNotIn(private, raw)
            self.assertNotIn(hashlib.sha256(private.encode()).hexdigest()[:16], raw)
            self.assertNotIn(hashlib.sha256(private.encode()).hexdigest()[-16:], raw)
        for leak in ("private-judge.customer.example", "customer-private-model-xyz",
                     "secret-test-value", "private_endpoint_mapping"):
            self.assertNotIn(leak, raw)

    def test_public_endpoints_unchanged(self):
        values = sorted(C.PUBLIC_JUDGE_MODELS | C.PUBLIC_JUDGE_HOSTS)
        values += ["https://api.openai.com/v1/chat/completions", "https://api.venice.ai/api/v1"]
        for value in values:
            self.assertTrue(C._public_judge_identity(value), value)
        rec = self.with_judges([PUBLIC, "api.anthropic.com", "https://openrouter.ai/api/v1"])
        expected = C._extract_judge_identities(rec)
        a, b = self.issue(rec), self.issue(rec)
        for cert in (a, b):
            self.assertEqual(cert["scope"]["judge_endpoints"], expected)
            self.assertEqual(cert["record_links"]["judge_identities"], expected)
        m = self.multi([rec])
        self.assertEqual(m["scope"]["judge_endpoints"], sorted(expected))
        default = self.issue()
        self.assertEqual(default["scope"]["judge_endpoints"], C._extract_judge_identities(self.rec))

    def test_random_private_ids_and_private_issuance_log(self):
        rec = self.with_judges([PUBLIC] + PRIVATE)
        rec2 = self.with_judges([PUBLIC] + PRIVATE, self.rec2)
        log = self.tmp / "private" / "issuer.jsonl"
        certs = [
            self.issue(rec, issuer_log_path=log),
            self.issue(rec, issuer_log_path=log),
            self.multi([rec, rec2], issuer_log_path=log),
        ]
        self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        mappings = {}
        for line in log.read_text().splitlines():
            e = json.loads(line)
            if "private_endpoint_mapping" in e:
                mappings[e["certificate_id"]] = e["private_endpoint_mapping"]
        all_ids = []
        schemas = self.schemas()
        for i, cert in enumerate(certs):
            self.assert_private_absent(cert)
            judges = cert["scope"]["judge_endpoints"]
            self.assertIn(PUBLIC, judges)
            private = [j for j in judges if j != PUBLIC]
            self.assertEqual(len(private), 2)
            for j in private:
                self.assertIsNotNone(OPAQUE.fullmatch(j), j)
            mapping = mappings[cert["certificate_id"]]
            self.assertEqual(set(mapping), set(private))
            self.assertEqual(sorted(mapping.values()), sorted(PRIVATE))
            all_ids += private
            self.assertEqual(schema_errors(cert, schemas[1 if i == 2 else 0]), [])
            verify = M.verify_multi_certificate if i == 2 else C.verify_certificate
            report = verify(cert, trusted_public_keys=self.trusted)
            self.assertTrue(report["ok"], report)
            self.assert_private_absent(EXP.flatten_certificate(cert))
        self.assertEqual(len(all_ids), len(set(all_ids)), "every issuance must use fresh random IDs")
        pdf = PDF.render_certificate_pdf(certs[0])
        self.assert_private_absent(PDF.extract_certificate_from_pdf(pdf))
        for private in PRIVATE:
            self.assertNotIn(private.encode(), pdf)

    def test_private_mapping_in_memory_and_required_storage(self):
        rec = self.with_judges(PRIVATE)
        mapping = {}
        cert = self.issue(rec, private_endpoint_mapping=mapping)
        self.assertEqual(sorted(mapping.values()), sorted(PRIVATE))
        self.assertEqual(set(mapping), set(cert["scope"]["judge_endpoints"]))
        self.assert_private_absent(cert)
        with self.assertRaises(C.CertificateError):
            self.issue(rec)
        with self.assertRaises(C.CertificateError):
            self.multi([rec])
        forbidden = TREE / "forbidden-issuer-log.jsonl"
        with self.assertRaises(C.CertificateError):
            self.issue(rec, issuer_log_path=str(forbidden))
        with self.assertRaises(C.CertificateError):
            self.multi([rec], issuer_log_path=str(forbidden))
        self.assertFalse(forbidden.exists())

    def test_only_allowlisted_hosts_and_models_are_public(self):
        for value in (
            "http://api.openai.com/v1",
            "https://api.openai.com.customer.example/v1",
            "https://user:pass@api.openai.com/v1",
            "https://api.openai.com/v1?key=private",
            "https://api.openai.com:8443/v1",
            "https://127.0.0.1/model",
            "fine-tuned-private-model",
        ):
            self.assertFalse(C._public_judge_identity(value), value)
            mapping = {}
            shown = C._public_judges(self.with_judges([value]), mapping)
            self.assertEqual(len(shown), 1)
            self.assertIsNotNone(OPAQUE.fullmatch(shown[0]))
            self.assertEqual(mapping[shown[0]], value)
        hosted = self.with_judges([PUBLIC], host="private.customer.example")
        mapping = {}
        cert = self.issue(hosted, private_endpoint_mapping=mapping)
        self.assertNotIn(PUBLIC, cert["scope"]["judge_endpoints"])
        self.assertNotIn("private.customer.example", json.dumps(cert))
        multi = self.multi([self.with_judges([PUBLIC]), self.with_judges([PUBLIC], self.rec2, host="private.customer.example")],
                           private_endpoint_mapping={})
        self.assertNotIn(PUBLIC, multi["scope"]["judge_endpoints"])

    def test_new_certificates_and_schema_omit_details(self):
        r = copy.deepcopy(self.rec)
        r["pack"]["pack_id"] = "cal_2027_01_b9offset_only_r5"
        self.seal(r)
        single, multi = self.issue(r), self.multi([r])
        for cert, schema, verify in (
            (single, self.schemas()[0], C.verify_certificate),
            (multi, self.schemas()[1], M.verify_multi_certificate),
        ):
            self.assertFalse(REMOVED & set(keys(cert)))
            self.assertFalse(REMOVED & set(keys(schema)))
            self.assertEqual(schema_errors(cert, schema), [])
            self.assertNotIn("offset", json.dumps(cert).lower())
            self.assertNotIn("gzip", json.dumps(cert).lower())
            pack = cert["pack"] if "pack" in cert else cert["sha256_record"]["pack"]
            self.assertEqual(pack["pack_id"], "AIM public pack 2027-01 r5")
            self.assertEqual(pack["pack_sha256"], r["pack"]["manifest_sha256"])
            self.assertEqual(cert["scope"]["pack_id"], pack["pack_id"])
            self.assertEqual(cert["uncertainty"]["status"], "not yet measured")
            self.assertEqual(cert["uncertainty"]["recorded_range_label"], C.RECORDED_RANGE_LABEL)
            report = verify(cert, trusted_public_keys=self.trusted)
            self.assertTrue(report["ok"], report)
        self.assertEqual(single["run_record_ref"]["record_sha256"], RR.record_digest(r))
        self.assertTrue(C.verify_certificate(single, trusted_public_keys=self.trusted, run_record=r)["ok"])
        bad = copy.deepcopy(r)
        bad["run_id"] = "changed"
        self.seal(bad)
        self.assertFalse(C.verify_certificate(single, trusted_public_keys=self.trusted, run_record=bad)["ok"])

    def test_signing_keeps_internal_domain_separation(self):
        cert = self.issue()
        body = {k: v for k, v in cert.items() if k != "signature"}
        self.assertEqual(C.signing_payload(cert), b"xlnc.aim.certificate.v1\x00" + C.canonical_json(body))
        multi = self.multi()
        self.assertTrue(M.multi_signing_payload(multi).startswith(b"xlnc.aim.certificate_multi.v1\x00"))

    def resign(self, cert, multi=False):
        cert.pop("signature", None)
        payload = M.multi_signing_payload(cert) if multi else C.signing_payload(cert)
        pub, sig = C._sign_ed25519(self.seed, payload)
        cert["signature"] = {
            "algorithm": "Ed25519",
            "domain_prefix": M.DOMAIN_PREFIX_LABEL if multi else C.DOMAIN_PREFIX_LABEL,
            "key_id": self.key,
            "public_key_sha256": C.public_key_sha256(pub),
            "signature_hex": sig.hex(),
        }
        return cert

    def test_legacy_220_certificates_still_verify(self):
        old = self.issue()
        old["aim_deploy_version"] = "2.2.0"
        old["run_record_ref"]["compressed_record_sha256"] = C.compressed_record_sha256(self.rec)
        old["uncertainty"]["method_status"] = old["uncertainty"].pop("status")
        self.resign(old)
        report = C.verify_certificate(old, trusted_public_keys=self.trusted, run_record=self.rec)
        self.assertTrue(report["ok"], report)
        pdf = PDF.render_certificate_pdf(old)
        self.assertEqual(PDF.check_pdf_page_binding(pdf, old), [])
        self.assertEqual(PDF.extract_certificate_from_pdf(pdf), old)

        oldm = self.multi()
        oldm["aim_deploy_version"] = "2.2.0"
        for entry, rec in zip(oldm["sha256_record"]["run_records"], [self.rec, self.rec2]):
            entry["compressed_record_sha256"] = C.compressed_record_sha256(rec)
        oldm["sha256_record"]["item_set_sha256"] = M._sha256_canonical(
            M._item_set_fingerprint_entries(oldm["sha256_record"]["run_records"]))
        self.resign(oldm, multi=True)
        report = M.verify_multi_certificate(oldm, trusted_public_keys=self.trusted, run_records=[self.rec, self.rec2])
        if not report["ok"]:
            # Keep failure informative; the exact historical fixture is checked separately.
            self.fail(report)

        bad = self.issue()
        self.resign(bad)
        bad["signature"]["domain_prefix"] = "unexpected"
        self.assertFalse(C.verify_certificate(bad, trusted_public_keys=self.trusted)["ok"])

    def test_no_new_issuance_with_220_wording(self):
        cases = [
            {"scope_statements": [C.APPROVED_SCOPE_STATEMENT, C.LEGACY_APPROVED_SCOPE_STATEMENT]},
            {"non_claims": list(C.DEFAULT_NON_CLAIMS) + [C.LEGACY_EMPLOYMENT_USE_STATEMENT]},
        ]
        for kw in cases:
            for sample in (False, True):
                with self.subTest(kw=list(kw), sample=sample):
                    with self.assertRaises(C.CertificateError):
                        self.issue(sample=sample, **kw)
                    with self.assertRaises(C.CertificateError):
                        self.multi(sample=sample, **kw)
        with mock.patch.object(C, "VALIDITY_SUMMARY",
                               "This certificate applies only to the LLM and version named on it."):
            with self.assertRaises(C.CertificateError):
                self.issue()

    def test_samples_remain_samples(self):
        for cert in (C.issue_certificate(self.rec, signing_seed=self.seed, key_id=self.key, sample=True),):
            self.assertTrue(cert["sample"])
            self.assertEqual(cert["status_label"], "SAMPLE / TEST")
            self.assertEqual(cert["sample_notice"], C.SAMPLE_NOTICE)
            printed = PDF.extract_printed_page_text(PDF.render_certificate_pdf(cert))
            self.assertIn("SAMPLE", printed)
        old = C.issue_certificate(self.rec, signing_seed=self.seed, key_id=self.key, sample=True)
        old["aim_deploy_version"] = "2.2.0"
        self.resign(old)
        printed = PDF.extract_printed_page_text(PDF.render_certificate_pdf(old))
        self.assertIn("SAMPLE", printed)
        old["sample"] = False
        old["status_label"] = "SIGNED"
        self.assertFalse(C.verify_certificate(old, trusted_public_keys=self.trusted)["ok"])


if __name__ == "__main__":
    unittest.main()
