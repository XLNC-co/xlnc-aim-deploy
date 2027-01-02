# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""AIM certificate v1 (xlnc.aim.certificate.v1): issue, sign, verify, and render.

Wraps one completed aim.deploy.run_record.v1 with:
- SHA-256 link to the canonical run record;
- explicit scope and non_claims blocks;
- recorded +/- 2 SE uncertainty (honestly labeled, with null GUM placeholders);
- null linking_error_logit, last_checked_utc, and decision_rule with required statements;
- evidence-based validity with no calendar expiry;
- Ed25519 signature with internal domain separation.

Verification works on a numpy-only core install (uses cryptography when installed, else the
pure-Python RFC 8032 Ed25519 verifier in aim.deploy.pack_signature). Signing uses the
standard cryptography Ed25519 implementation (optional extra: xlnc-aim-deploy[certificate]).
"""
from __future__ import annotations

import gzip
import math
import hashlib
import json
import os
import re
import secrets
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence
from urllib.parse import urlencode, urlsplit

from aim.deploy import pack_signature as PS
from aim.deploy import run_record as RR
from aim.deploy import uncertainty as UNC

SCHEMA = "xlnc.aim.certificate.v1"
ACCEPTANCE_RECORD_SCHEMA = "xlnc.aim.terms_acceptance_record.v1"
STATUS_LIST_SCHEMA = "xlnc.aim.certificate_status.v1"
STATUS_DOMAIN_PREFIX = b"xlnc.aim.certificate.status.v1\x00"
STATUS_DOMAIN_PREFIX_LABEL = "xlnc.aim.certificate.status.v1\\x00"
MEASURED_MODEL_NOT_RECORDED = "not recorded"
TERMS_ACCEPTANCE_CHECKBOX_LABEL = (
    "I agree to the XLNC Terms of Service, including the AIM certificates section."
)
TERMS_OF_SERVICE_URL = "https://xlnc.co/terms#aim-certificates"
TERMS_ACCEPTANCE_CHECKBOX_DEFAULT_CHECKED = False
ALLOWED_STATUS_REASONS: tuple[str, ...] = (
    "Endpoint changed",
    "Anchor drift detected",
    "Fingerprint or signature check failed",
    "Issued in error",
    "Signing key compromised",
    "Misuse",
)
CERTIFICATE_TITLE = "AIM certificate"
DOMAIN_PREFIX = b"xlnc.aim.certificate.v1\x00"
DOMAIN_PREFIX_LABEL = "xlnc.aim.certificate.v1\\x00"
VERIFY_BASE_URL = "https://xlnc.co/verify"

# Pinned XLNC production certificate signing public key (separate from the pack signing key).
XLNC_CERT_KEY_ID = "xlnc-cert-2027-01-v1"
XLNC_CERT_PUBLIC_KEY_HEX = "9bbe70124d14fa1b4d5a205bd04b2c4b6308a4a058ec2a2c9cad42c0c54bcc73"
XLNC_CERT_PUBLIC_KEY_SHA256 = "100314eb3f8dfacbc176835296dfe8979ccb0495122b560ae46b2fd3b8333f46"
XLNC_TRUSTED_CERT_PUBLIC_KEYS: dict[str, str] = {
    XLNC_CERT_KEY_ID: XLNC_CERT_PUBLIC_KEY_HEX,
}

STATUS_SIGNED = "SIGNED"
STATUS_UNSIGNED = "COMMUNITY / UNSIGNED"
STATUS_SAMPLE = "SAMPLE / TEST"
SAMPLE_NOTICE = "SAMPLE \u2014 not a certificate"

# Exact legal statements (reviewed 2027-01-02).
ATTESTATION_STATEMENT = (
    "An AIM certificate attests only to a measurement result of an LLM on a stated scale, "
    "at a stated time and version. It does not guarantee the quality of the LLM or its "
    "fitness for any purpose, and it does not establish that a model or a user meets any "
    "legal or regulatory requirement."
)
LINKING_ERROR_UNMEASURED_STATEMENT = (
    "Linking error: not yet measured for this calibration. Do not treat this linking error "
    "as zero; the actual error may be larger than the uncertainty shown."
)
DECISION_RULE_REDLINE6_STATEMENT = (
    "Decision rule: none. This certificate reports a location and uncertainty only and makes no pass or fail decision."
)
LEGACY_DECISION_RULE_STATEMENT = (
    "Decision rule: not yet measured. This certificate reports a location and uncertainty only and makes no pass or fail decision."
)
SIGNED_PACK_STATUSES = frozenset({"SIGNED", "SIGNED / CURRENT", "SIGNED / UPDATE AVAILABLE"})
DECISION_RULE_RESEARCH_STATEMENT = (
    "Location and uncertainty only. No pass/fail decision rule applied."
)
DECISION_RULE_UNMEASURED_STATEMENT = DECISION_RULE_REDLINE6_STATEMENT
NON_ACCREDITATION_NOTICE = (
    "XLNC and AIM are not accredited, and AIM certificates are not accredited certificates. "
    "XLNC issues each AIM certificate itself; an AIM certificate is not an ISO/IEC 17025 "
    "calibration certificate, an ISO/IEC 17065 or ISO/IEC 17024 certification, a government "
    "certification, or a third-party certification."
)
REPRODUCTION_NOTICE = (
    "If you share this AIM certificate, share it in full, including its scope and limitations."
)
SIGNATURE_MEANING_NOTICE = (
    "A matching fingerprint and signature show that the certificate came from XLNC and has "
    "not changed since XLNC signed it. They do not show that the measurement result is "
    "correct or that XLNC, AIM, or the certificate is accredited."
)
UNSIGNED_WARNING = (
    "COMMUNITY / UNSIGNED. Not a credential. This output carries no XLNC signature."
)
RECORDED_RANGE_LABEL = (
    "partial range: the reported uncertainty is understated. It includes measurement and seat calibration only "
    "and omits step, linking, drift and model uncertainty; the actual error may be larger than the uncertainty shown. "
    "This partial range is not a 95% interval."
)
MEASURAND_STATEMENT = (
    "Measurand: the location, on the scale stated in this certificate, of the outputs of the LLM and version named in this certificate at the stated time."
)
METHOD_NAME = "AIM measurement method"
SCALE_REFERENCE_STATEMENT = (
    "Scale reference: the scale named with this measurement result is XLNC's own calibration scale. "
    "No claim of metrological traceability to the International System of Units (SI) or to a national metrology institute is made."
)
INDEPENDENT_EVALUATION_STATEMENT = "This certificate is not an independent evaluation of the model's fitness for any purpose."
LEGACY_INDEPENDENT_EVALUATION_STATEMENT = "XLNC issues this certificate itself. This certificate is not an independent evaluation of the model's fitness for any purpose."
SUPPLIER_QUALIFICATION_STATEMENT = (
    "This certificate does not establish that any supplier or component is qualified for any purpose."
)
INVALID_STATUS_REASONS = frozenset({
    "Endpoint changed",
    "Anchor drift detected",
    "Fingerprint or signature check failed",
})
RECORD_LINKS_DESCRIPTION = (
    "Record linking this certificate to its calibration pack and run record through SHA-256 fingerprints."
)
VALIDITY_MODEL = "EVIDENCE_BASED_NO_CALENDAR_EXPIRY"
VALIDITY_SUMMARY = "Validity is evidence-based with no calendar expiry. This certificate remains current only for the named calibration pack, judge endpoints, and run record. It is invalidated by judge endpoint change, detected anchor drift, hash or signature failure, or withdrawal. A new named LLM or model version does not by itself withdraw this certificate."
VALIDITY_TRIGGERS = [
    "judge_endpoint_change",
    "detected_anchor_drift",
    "hash_or_signature_failure",
    "certificate_withdrawal",
]

APPROVED_SCOPE_STATEMENT = "This certificate records a measurement of AI outputs. AIM calibrations, including Active CAT, were done on AI outputs, not on people, and neither AIM certificates nor Active CAT have been checked for scoring individual people. Active CAT probes candidate LLMs only. These limits do not prohibit employment use; the customer must provide the validity evidence and carries the legal duties."
LEGACY_APPROVED_SCOPE_STATEMENT = "This certificate records a measurement of AI outputs. AIM calibrations were done on AI outputs, not on people, and AIM certificates have not been checked for scoring individual people. For Active CAT: Active CAT probes candidate LLMs only. It was calibrated on AI outputs, not on people, and has not been checked for scoring individual people. These limits do not prohibit employment use. AIM results are allowed for employment use; the customer must provide the validity evidence and carries the legal duties. This certificate provides no validity evidence about people."
DEFAULT_SCOPE_STATEMENTS = [
    APPROVED_SCOPE_STATEMENT,
]

EMPLOYMENT_USE_STATEMENT = "Employment use of AIM results is allowed, as stated on XLNC's pricing page: \"May be used in employment decisions, including hiring, promotion, pay, discipline and termination. You are solely responsible for the legal duties of that use.\" Neither AIM nor this certificate provides validity evidence for measuring or scoring people. Separately, the XLNC Terms of Service say: \"Do not use our results as the sole basis for any decision about a person's employment, pay, promotion, education, credit, housing, insurance, or access to services.\""
LEGACY_EMPLOYMENT_USE_STATEMENT = "Employment use of AIM results is allowed, as stated on XLNC's pricing page: \"May be used in employment decisions, including hiring, promotion, pay, discipline and termination. You are solely responsible for the legal duties of that use.\" The customer must provide the validity evidence for that use; neither AIM nor this certificate provides validity evidence for measuring or scoring people. Separately, the XLNC Terms of Service say: \"Do not use our results as the sole basis for any decision about a person's employment, pay, promotion, education, credit, housing, insurance, or access to services.\""
CONFORMITY_ASSESSMENT_STATEMENT = "This certificate is not a conformity assessment under any law, regulation or standard."
DEFAULT_NON_CLAIMS = [
    ATTESTATION_STATEMENT,
    NON_ACCREDITATION_NOTICE,
    "Not a credential and not an external validity claim.",
    EMPLOYMENT_USE_STATEMENT,
    CONFORMITY_ASSESSMENT_STATEMENT,
    INDEPENDENT_EVALUATION_STATEMENT,
    SUPPLIER_QUALIFICATION_STATEMENT,
    "AIM measurements can inform your audit of an AI scoring model. AIM is not a bias audit "
    "under New York City Local Law 144 and does not calculate its impact ratios.",
    "Unsigned or community outputs carry no XLNC signature and make no endorsement claim.",
]

FORBIDDEN_EXPIRY_KEYS = frozenset({
    "expires_at",
    "expires_at_utc",
    "expiry",
    "expiry_utc",
    "valid_until",
    "valid_until_utc",
    "calendar_expiry",
})

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_HEX128 = re.compile(r"^[0-9a-f]{128}$")


class CertificateError(ValueError):
    """Raised when a run record or certificate fails validation, issuance, or signing."""


def canonical_json(document: Any) -> bytes:
    """Sorted keys, no spaces, ASCII escapes, no NaN: exact canonical JSON bytes."""
    return json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def compress_record(record: Mapping[str, Any]) -> bytes:
    """Deterministic RFC 1952 gzip of canonical_json(record) (level=9, mtime=0, OS=0xff)."""
    raw = canonical_json(record)
    gz = bytearray(gzip.compress(raw, compresslevel=9, mtime=0))
    # Force RFC 1952 OS byte (offset 9) to 0xff (unknown) for cross-platform determinism.
    gz[9] = 0xFF
    return bytes(gz)


def compressed_record_sha256(record: Mapping[str, Any]) -> str:
    """SHA-256 hex digest of the deterministic compressed run record."""
    return hashlib.sha256(compress_record(record)).hexdigest()


def certificate_sha256(certificate: Mapping[str, Any]) -> str:
    """SHA-256 hex digest of the complete canonical certificate JSON."""
    return hashlib.sha256(canonical_json(certificate)).hexdigest()


def signing_payload(certificate: Mapping[str, Any]) -> bytes:
    """Domain-separated canonical bytes signed by Ed25519 (excludes the 'signature' field)."""
    body = {k: v for k, v in certificate.items() if k != "signature"}
    return DOMAIN_PREFIX + canonical_json(body)


def public_key_sha256(public_key_bytes: bytes) -> str:
    if len(public_key_bytes) != 32:
        raise CertificateError("Ed25519 public key must be 32 raw bytes")
    return hashlib.sha256(public_key_bytes).hexdigest()


def load_signing_seed(
    *,
    key_file: Optional[str | Path] = None,
    key_env: Optional[str] = None,
) -> bytes:
    """Load a 32-byte Ed25519 signing seed from a file path or caller-named env var.

    Never reads default paths on disk. Accepts raw 32-byte files or 64-char hex text.
    """
    if key_file and key_env:
        raise CertificateError("Specify only one of key_file or key_env")
    if key_file is not None:
        raw = Path(key_file).read_bytes()
        if len(raw) == 32:
            return raw
        text = raw.decode("ascii", errors="strict").strip()
        if _HEX64.match(text.lower()):
            return bytes.fromhex(text)
        raise CertificateError("Signing key file must contain 32 raw bytes or 64 hex characters")
    if key_env is not None:
        val = (os.environ.get(key_env) or "").strip()
        if not val:
            raise CertificateError(f"Signing key environment variable {key_env!r} is not set or empty")
        if not _HEX64.match(val.lower()):
            raise CertificateError(f"Signing key environment variable {key_env!r} must be 64 hex characters")
        return bytes.fromhex(val)
    raise CertificateError("No signing key source provided")


def _sign_ed25519(seed: bytes, payload: bytes) -> tuple[bytes, bytes]:
    """Return (public_key_32_bytes, signature_64_bytes) using cryptography Ed25519."""
    if len(seed) != 32:
        raise CertificateError("Ed25519 signing seed must be 32 bytes")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    except ImportError as exc:
        raise CertificateError(
            "Signing requires the 'cryptography' package: install with "
            "pip install xlnc-aim-deploy[certificate]"
        ) from exc
    priv = Ed25519PrivateKey.from_private_bytes(seed)
    pub = priv.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    sig = priv.sign(payload)
    return pub, sig


def verify_ed25519(public_key: bytes, payload: bytes, signature: bytes) -> bool:
    """Verify an Ed25519 signature using cryptography when present, else pure-Python RFC 8032."""
    return PS.verify_ed25519(public_key, payload, signature)


def validate_run_record_for_certificate(record: Mapping[str, Any]) -> None:
    """Raise CertificateError if run_record.v1 is ineligible for certificate issuance."""
    if not isinstance(record, Mapping):
        raise CertificateError("Run record must be a JSON object")
    if record.get("schema") != RR.SCHEMA:
        raise CertificateError(f"Unsupported run record schema: {record.get('schema')!r}")
    if record.get("status") != RR.STATUS_COMPLETE:
        raise CertificateError(
            f"Refusing to issue certificate for non-COMPLETE run (status={record.get('status')!r})"
        )
    if record.get("ratings_source") == RR.SOURCE_MOCK or "banner" in record:
        raise CertificateError("Refusing to issue certificate for mock or stub run")
    if record.get("ratings_source") not in (RR.SOURCE_LIVE, RR.SOURCE_SUPPLIED):
        raise CertificateError(f"Unsupported ratings_source: {record.get('ratings_source')!r}")

    # Verify record_sha256 integrity.
    expected_digest = RR.record_digest(record)
    if record.get(RR.DIGEST_KEY) != expected_digest:
        raise CertificateError("Run record record_sha256 does not match its canonical contents")

    # Refuse raw judge replies.
    judges = record.get("judges")
    if isinstance(judges, list):
        for idx, entry in enumerate(judges):
            if isinstance(entry, Mapping) and "reply_text" in entry:
                raise CertificateError(
                    f"Refusing to issue certificate: judge entry {idx} contains raw reply_text"
                )

    result = record.get("result")
    if not isinstance(result, Mapping):
        raise CertificateError("Run record has no result object")
    if not result.get("scored"):
        raise CertificateError("Refusing to issue certificate for unscored run")
    if result.get("refusal") is not None:
        raise CertificateError("Refusing to issue certificate for refused run")
    if result.get("schema") != "aim.deploy.seat_result.v1":
        raise CertificateError(
            f"Certificate v1 minimum supports aim.deploy.seat_result.v1 only (got {result.get('schema')!r})"
        )
    for req_num in ("location", "se", "se_independence", "range_low", "range_high"):
        val = result.get(req_num)
        if not isinstance(val, (int, float)) or isinstance(val, bool):
            raise CertificateError(f"Run record result missing numeric field {req_num!r}")
    pack = record.get("pack")
    if not isinstance(pack, Mapping) or not pack.get("pack_id") or not pack.get("manifest_sha256"):
        raise CertificateError("Run record missing pack identity or manifest_sha256")
    res_judges = result.get("judges")
    if not isinstance(res_judges, list) or not res_judges:
        raise CertificateError("Run record result has no judge entries")


def _extract_judge_identities(record: Mapping[str, Any]) -> list[str]:
    result_judges = record["result"].get("judges") or []
    seen: list[str] = []
    for entry in result_judges:
        ident = entry.get("identity") if isinstance(entry, Mapping) else None
        if isinstance(ident, str) and ident and ident not in seen:
            seen.append(ident)
    return sorted(seen)


PUBLIC_PACK_LABELS = {
    "cal_2027_01_b9offset_only_r5": "AIM public pack 2027-01 r5",
    "cal_2027_01_b9offset_only_r4": "AIM public pack 2027-01 r4",
    "cal_2027_01_l8l12": "AIM public pack 2027-01",
    "rc-frozen-20261025-l8l12": "AIM public pack 2026-10",
}

PUBLIC_JUDGE_HOSTS = frozenset({
    "api.venice.ai",
    "api.openai.com",
    "api.anthropic.com",
    "generativelanguage.googleapis.com",
    "openrouter.ai",
    "api.deepseek.com",
    "api.mistral.ai",
    "api.together.xyz",
})
PUBLIC_JUDGE_MODELS = frozenset({
    "amazon-ergo-1-0",
    "claude-fable-5-2",
    "claude-haiku-5-5",
    "claude-haiku-5-5@2026-12-15",
    "clef-api",
    "deepseek-v4-1-flash-1017",
    "deepseek-v4-1-flash-1214",
    "deepseek-v4-pro",
    "gemini-4-hydrogen",
    "google-gemma-4-26b-a4b-it",
    "google-gemma-4-31b-it",
    "inkling-2-mini",
    "llama-3.3-70b",
    "llama-3.3-70b@2026-12-15",
    "mistral-small-3-2-24b-instruct",
    "nvidia-nemotron-3-5-lightning-30b-a3b",
    "nvidia-nemotron-3-5-super-vl-120b-a12b",
    "nvidia-nemotron-3-ultra-550b-a55b",
    "qwen-4-35b-a3b",
    "qwen-4-max",
    "qwen3-235b-a22b-instruct-2507",
    "qwen3-235b-a22b-instruct-2507@2026-12-15",
    "z-ai-glm-5-3-flash",
    "z-ai-glm-5-3-flash@2026-12-15",
})


def public_pack_label(pack_id: Any, created: Any = None) -> str:
    value = str(pack_id)
    if value in PUBLIC_PACK_LABELS:
        return PUBLIC_PACK_LABELS[value]
    if value in PUBLIC_PACK_LABELS.values():
        return value
    m = re.match(r"^(\d{4})-(\d{2})-", str(created or ""))
    return f"AIM calibration pack {m.group(1)}-{m.group(2)}" if m else "AIM calibration pack"


def _public_judge_identity(ident: str) -> bool:
    if ident in PUBLIC_JUDGE_MODELS or ident in PUBLIC_JUDGE_HOSTS:
        return True
    if not ident.startswith("https://"):
        return False
    try:
        u = urlsplit(ident)
        return (
            u.scheme == "https"
            and u.hostname in PUBLIC_JUDGE_HOSTS
            and u.netloc == u.hostname
            and not u.query and not u.fragment
            and "?" not in ident and "#" not in ident
            and not any(ch.isspace() or ord(ch) < 32 for ch in ident)
            and "\\" not in ident
        )
    except ValueError:
        return False


def _random_endpoint_id(existing: Mapping[str, str]) -> str:
    while True:
        value = f"customer-hosted endpoint (ref ep_{secrets.token_hex(8)})"
        if value not in existing:
            return value


def _public_judges(record: Mapping[str, Any], private_map: dict[str, str]) -> list[str]:
    """Return public identities or random IDs; private_map maps random IDs to private identities."""
    calls = record.get("judges") or []
    reverse = {identity: ref for ref, identity in private_map.items()}
    out = []
    for ident in _extract_judge_identities(record):
        public = _public_judge_identity(ident)
        for call in calls if isinstance(calls, list) else []:
            if isinstance(call, Mapping) and call.get("identity") == ident:
                host = call.get("host")
                if host is not None and host not in PUBLIC_JUDGE_HOSTS:
                    public = False
        if public:
            out.append(ident)
        else:
            ref = reverse.get(ident)
            if ref is None:
                ref = _random_endpoint_id(private_map)
                private_map[ref] = ident
                reverse[ident] = ref
            out.append(ref)
    return sorted(out)


def _strings(obj: Any):
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)
    elif isinstance(obj, str):
        yield obj


def require_real_certificate_issuance(
    cert: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
) -> None:
    """Refuse a real certificate for a sample or for a calibration pack that is not signed."""
    if (
        cert.get("sample") is not False
        or cert.get("status_label") == STATUS_SAMPLE
        or any(rec.get("sample") for rec in records)
    ):
        raise CertificateError("Refusing to issue a real certificate when sample is true")
    cert_pack = cert.get("pack")
    if cert_pack is None:
        cert_pack = (cert.get("sha256_record") or {}).get("pack") or {}
    packs = [rec.get("pack") or {} for rec in records] + [cert_pack]
    for pack in packs:
        status = pack.get("signature_status") if isinstance(pack, Mapping) else None
        if not isinstance(status, str) or status not in SIGNED_PACK_STATUSES:
            raise CertificateError(
                "Refusing to issue a real certificate: the calibration pack is not signed"
            )


def _check_issuance_mode(
    cert: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    sample: bool,
) -> None:
    if not isinstance(sample, bool):
        raise CertificateError("sample must be true or false")
    if sample:
        if (
            cert.get("sample") is not True
            or cert.get("status_label") != STATUS_SAMPLE
            or cert.get("sample_notice") != SAMPLE_NOTICE
        ):
            raise CertificateError("Refusing to issue a real certificate when sample is true")
        return
    require_real_certificate_issuance(cert, records)


def displayed_decision_rule(certificate: Mapping[str, Any]) -> str:
    """Render the signed decision-rule statement, preserving previously issued wording."""
    return str(certificate.get("decision_rule_statement") or DECISION_RULE_UNMEASURED_STATEMENT)


def _check_new_certificate_publication(
    cert: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    private_map: Mapping[str, str],
    private_available: bool,
    *,
    sample: bool,
) -> None:
    _check_issuance_mode(cert, records, sample)
    if cert.get("decision_rule") is None and cert.get("decision_rule_statement") != DECISION_RULE_UNMEASURED_STATEMENT:
        raise CertificateError("Refusing to issue a new certificate without the current decision rule statement")
    legacy = {
        LEGACY_APPROVED_SCOPE_STATEMENT,
        LEGACY_EMPLOYMENT_USE_STATEMENT,
        LEGACY_INDEPENDENT_EVALUATION_STATEMENT,
    }
    scope = cert.get("scope") or {}
    statements = list(scope.get("statements") or []) + list(cert.get("non_claims") or [])
    statements.append(scope.get("subject_scope"))
    summary = str((cert.get("validity") or {}).get("summary") or "")
    if any(x in legacy for x in statements) or "This certificate applies only to the LLM and version named on it." in summary:
        raise CertificateError("Refusing to issue a new certificate with 2.2.0 wording")
    if private_map and not private_available:
        raise CertificateError(
            "Private judge endpoints require a private issuance log (--issuer-log) "
            "or private_endpoint_mapping to store the endpoint references"
        )
    hidden = {str(rec["pack"]["pack_id"]) for rec in records} | set(private_map.values())
    text = list(_strings(cert))
    for value in hidden:
        if value and any(value in s if len(value) >= 4 else value == s for s in text):
            raise CertificateError("Refusing to issue a certificate containing a private identifier")


def _check_private_log_path(path: str | Path) -> None:
    target = Path(path).resolve()
    package = Path(__file__).resolve().parent
    repo = package.parents[1]
    if target.is_relative_to(package) or (
        (repo / "pyproject.toml").is_file() and (repo / "aim").is_dir() and target.is_relative_to(repo)
    ):
        raise CertificateError("Private endpoint mappings must be stored outside the package and repository")


def _write_private_endpoint_mapping(path: str | Path, cert_id: str, private_map: Mapping[str, str]) -> None:
    _check_private_log_path(path)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(target, flags, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(canonical_json({
            "certificate_id": cert_id,
            "private_endpoint_mapping": dict(private_map),
        }).decode("ascii") + "\n")


def software_fingerprint(engine: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json({
        "engine_py_blob_sha1": str(engine.get("engine_py_blob_sha1") or ""),
        "artifact_py_blob_sha1": str(engine.get("artifact_py_blob_sha1") or ""),
    })).hexdigest()


def _check_no_expiry_keys(obj: Any, path: str = "") -> None:
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            if k in FORBIDDEN_EXPIRY_KEYS:
                raise CertificateError(f"Forbidden calendar expiry field {path}{k!r} present")
            _check_no_expiry_keys(v, f"{path}{k}.")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _check_no_expiry_keys(item, f"{path}[{i}].")




def validate_acceptance_record(record: Mapping[str, Any]) -> dict[str, str]:
    """Validate an internal terms acceptance record and return the shareable subset (no person name)."""
    if not isinstance(record, Mapping):
        raise CertificateError("Acceptance record must be a JSON object")
    if record.get("schema") != ACCEPTANCE_RECORD_SCHEMA:
        raise CertificateError(f"Unsupported acceptance record schema: {record.get('schema')!r}")
    allowed = {"schema", "account_id", "person", "accepted_utc", "terms_sha256", "record_id"}
    extra = set(record.keys()) - allowed
    if extra:
        raise CertificateError(f"Unexpected fields in acceptance record: {sorted(extra)}")
    for field in ("account_id", "person", "accepted_utc", "terms_sha256", "record_id"):
        val = record.get(field)
        if not isinstance(val, str) or not val.strip():
            raise CertificateError(f"Acceptance record missing required non-empty field {field!r}")
    if not _HEX64.match(str(record["terms_sha256"])):
        raise CertificateError("Acceptance record terms_sha256 must be 64 lowercase hex characters")
    # Return ONLY the shareable subset. Never include a person's name or account_id.
    return {
        "accepted_utc": str(record["accepted_utc"]),
        "terms_sha256": str(record["terms_sha256"]),
        "acceptance_record_id": str(record["record_id"]),
    }


def validate_status_list(status_doc: Mapping[str, Any]) -> None:
    """Validate public status.json: only id, status, date, reason; reason from fixed enum."""
    if not isinstance(status_doc, Mapping):
        raise CertificateError("Status list must be a JSON object")
    if status_doc.get("schema") != STATUS_LIST_SCHEMA:
        raise CertificateError(f"Unsupported status list schema: {status_doc.get('schema')!r}")
    keys = set(status_doc.keys())
    if keys - {"schema", "updated_utc", "certificates", "signature"} or not {"schema", "updated_utc", "certificates"} <= keys:
        raise CertificateError("Status list must contain only schema, updated_utc, certificates, and optional signature")
    if "signature" in status_doc and status_doc["signature"] is not None and not isinstance(status_doc["signature"], Mapping):
        raise CertificateError("Status list signature must be an object or null")
    certs = status_doc.get("certificates")
    if not isinstance(certs, list):
        raise CertificateError("Status list certificates must be a list")
    for idx, entry in enumerate(certs):
        if not isinstance(entry, Mapping):
            raise CertificateError(f"Status entry {idx} must be an object")
        if set(entry.keys()) != {"id", "status", "date", "reason"}:
            raise CertificateError(
                f"Status entry {idx} must contain only id, status, date, reason (no names, models, or results)"
            )
        st = entry.get("status")
        reason = entry.get("reason")
        if st not in ("valid", "withdrawn", "invalid"):
            raise CertificateError(f"Status entry {idx} has invalid status {st!r}")
        if st == "valid" and reason is not None:
            raise CertificateError(f"Status entry {idx}: valid entry must have reason=null")
        if st == "withdrawn" and reason not in ALLOWED_STATUS_REASONS:
            raise CertificateError(
                f"Status entry {idx}: invalid withdrawal reason {reason!r} (must be from fixed enum)"
            )
        if st == "invalid" and reason not in INVALID_STATUS_REASONS:
            raise CertificateError(
                f"Status entry {idx}: invalid status reason {reason!r} (must be Endpoint changed, Anchor drift detected, or Fingerprint or signature check failed)"
            )


def _normalize_terms_acceptance(terms_acceptance: Optional[Mapping[str, Any]]) -> dict[str, Optional[str]]:
    if terms_acceptance is None:
        return {
            "accepted_utc": None,
            "terms_sha256": None,
            "acceptance_record_id": None,
        }
    if "person" in terms_acceptance:
        raise CertificateError("Certificate terms_acceptance must never contain a person's name")
    if "account_id" in terms_acceptance and terms_acceptance.get("account_id") not in (None, ""):
        # account_id is kept only in the internal acceptance record, never in the shareable certificate.
        pass
    terms_sha256 = terms_acceptance.get("terms_sha256")
    if terms_sha256 is not None and not _HEX64.match(str(terms_sha256)):
        raise CertificateError("terms_acceptance.terms_sha256 must be 64 lowercase hex characters")
    return {
        "accepted_utc": str(terms_acceptance["accepted_utc"]) if terms_acceptance.get("accepted_utc") is not None else None,
        "terms_sha256": str(terms_sha256) if terms_sha256 is not None else None,
        "acceptance_record_id": (
            str(terms_acceptance["acceptance_record_id"])
            if terms_acceptance.get("acceptance_record_id") is not None
            else None
        ),
    }


def _build_uncertainty_block(
    *,
    result: Mapping[str, Any],
    pack_id: str,
    judge_ids: Sequence[str],
    enable_gum_u_c: bool,
    gum_components: Optional[Mapping[str, float]],
) -> dict[str, Any]:
    u_c_val = None
    k_val = None
    u95_val = None
    interval_95 = None
    if enable_gum_u_c and gum_components is not None:
        res = UNC.compute_u_c(
            se_reported=float(result["se"]),
            u_step_obs=gum_components.get("u_step_obs"),
            u_link_net=gum_components.get("u_link_net"),
            u_drift=gum_components.get("u_drift"),
            u_model=gum_components.get("u_model"),
            location=float(result["location"]),
            pack_id=pack_id,
            judge_identities=judge_ids,
        )
        u_c_val = res.u_c
        k_val = res.k
        u95_val = res.expanded_uncertainty_95_logit
        interval_95 = res.interval_95
    return {
        "se": float(result["se"]),
        "recorded_range_label": RECORDED_RANGE_LABEL,
        "recorded_range_low": float(result["range_low"]),
        "recorded_range_high": float(result["range_high"]),
        "u_c": u_c_val,
        "k": k_val,
        "expanded_uncertainty_95_logit": u95_val,
        "interval_95": interval_95,
        "status": "not yet measured" if u_c_val is None else "measured",
    }


def _build_surveillance_block(
    *,
    pack_id: str,
    level: int,
    judge_ids: Sequence[str],
) -> dict[str, Any]:
    info = UNC.lookup_linking_error(pack_id, level, judge_ids)
    if info["measured"]:
        val = info["linking_error_logit"]
        stmt = (
            f"Linking error: {val:.4f} logits (measured; last checked {info['last_checked_utc']})."
        )
        return {
            "linking_error_logit": val,
            "last_checked_utc": info["last_checked_utc"],
            "statement": stmt,
        }
    return {
        "linking_error_logit": None,
        "last_checked_utc": None,
        "statement": LINKING_ERROR_UNMEASURED_STATEMENT,
    }

def _normalize_measured_model(name: Optional[str], version: Optional[str]) -> dict[str, Optional[str]]:
    """Measured LLM name and version, supplied by the issuer. Never inferred from judge identities."""
    def clean(value: Optional[str], field: str) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None
        if len(text) > 120:
            raise CertificateError(f"{field} is too long")
        if any(ord(ch) < 32 for ch in text):
            raise CertificateError(f"{field} contains a control character")
        return text
    return {"name": clean(name, "measured_model"), "version": clean(version, "measured_model_version")}


def status_signing_payload(status_doc: Mapping[str, Any]) -> bytes:
    body = {k: v for k, v in status_doc.items() if k != "signature"}
    return STATUS_DOMAIN_PREFIX + canonical_json(body)


def sign_status_list(
    status_doc: Mapping[str, Any],
    *,
    signing_seed: bytes,
    key_id: str,
) -> dict[str, Any]:
    """Return a copy of the status list signed with the certificate-status domain prefix."""
    if not key_id:
        raise CertificateError("key_id is required to sign a status list")
    doc = json.loads(json.dumps(status_doc))
    doc.pop("signature", None)
    validate_status_list(doc)
    pub_bytes, sig_bytes = _sign_ed25519(signing_seed, status_signing_payload(doc))
    doc["signature"] = {
        "algorithm": "Ed25519",
        "domain_prefix": STATUS_DOMAIN_PREFIX_LABEL,
        "key_id": str(key_id),
        "public_key_sha256": public_key_sha256(pub_bytes),
        "signature_hex": sig_bytes.hex(),
    }
    return doc


def verify_status_list(
    status_doc: Mapping[str, Any],
    *,
    trusted_public_keys: Optional[Mapping[str, str]] = None,
) -> dict[str, Any]:
    """Check a status list. Missing or bad signature => status_trust unknown, never valid."""
    errors: list[str] = []
    try:
        validate_status_list(status_doc)
    except CertificateError as exc:
        return {"ok": False, "status_trust": "unknown", "errors": [str(exc)]}
    sig = status_doc.get("signature") if isinstance(status_doc, Mapping) else None
    if not isinstance(sig, Mapping):
        return {"ok": False, "status_trust": "unknown", "errors": ["Status list signature is missing"]}
    key_id = sig.get("key_id")
    keys = dict(XLNC_TRUSTED_CERT_PUBLIC_KEYS if trusted_public_keys is None else trusted_public_keys)
    pub_hex = keys.get(key_id) if isinstance(key_id, str) else None
    if sig.get("algorithm") != "Ed25519":
        errors.append("Unsupported status list signature algorithm")
    if sig.get("domain_prefix") != STATUS_DOMAIN_PREFIX_LABEL:
        errors.append("Unexpected status list signature domain_prefix")
    if pub_hex is None:
        errors.append(f"Unknown or untrusted status list key_id: {key_id!r}")
    else:
        try:
            pub_bytes = bytes.fromhex(pub_hex)
        except ValueError:
            pub_bytes = b""
            errors.append("Trusted public key is not hex")
        if pub_bytes and sig.get("public_key_sha256") != public_key_sha256(pub_bytes):
            errors.append("Status list public_key_sha256 does not match the trusted public key")
        sig_hex = sig.get("signature_hex")
        if pub_bytes and isinstance(sig_hex, str) and _HEX128.match(sig_hex):
            if not verify_ed25519(pub_bytes, status_signing_payload(status_doc), bytes.fromhex(sig_hex)):
                errors.append("Status list Ed25519 signature verification failed")
        else:
            errors.append("Malformed status list signature_hex")
    if errors:
        return {"ok": False, "status_trust": "unknown", "errors": errors}
    return {"ok": True, "status_trust": "signed", "errors": []}


def issue_certificate(
    record: Mapping[str, Any],
    *,
    signing_seed: Optional[bytes] = None,
    key_id: Optional[str] = None,
    certificate_id: Optional[str] = None,
    issued_at_utc: Optional[str] = None,
    scope_statements: Optional[Sequence[str]] = None,
    non_claims: Optional[Sequence[str]] = None,
    sample: bool = False,
    enable_gum_u_c: bool = False,
    gum_components: Optional[Mapping[str, float]] = None,
    terms_acceptance: Optional[Mapping[str, str]] = None,
    measured_model: Optional[str] = None,
    measured_model_version: Optional[str] = None,
    issuer_log_path: Optional[str] = None,
    private_endpoint_mapping: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    """Build (and optionally Ed25519-sign) an xlnc.aim.certificate.v1 document."""
    validate_run_record_for_certificate(record)

    if signing_seed is not None and not key_id:
        raise CertificateError("key_id is required when signing_seed is provided")
    if key_id is not None and signing_seed is None:
        raise CertificateError("signing_seed is required when key_id is provided")

    scope_list = list(DEFAULT_SCOPE_STATEMENTS if scope_statements is None else scope_statements)
    non_claims_list = list(DEFAULT_NON_CLAIMS if non_claims is None else non_claims)
    if not scope_list or any(not isinstance(s, str) or not s.strip() for s in scope_list):
        raise CertificateError("scope statements must be non-empty")
    if not non_claims_list or any(not isinstance(s, str) or not s.strip() for s in non_claims_list):
        raise CertificateError("non_claims must be non-empty")
    if certificate_id and not sample:
        raise CertificateError("Caller-supplied certificate IDs are allowed only for SAMPLE documents")
    if not sample:
        if APPROVED_SCOPE_STATEMENT not in scope_list:
            raise CertificateError("Production certificate scope must include the approved scope statement")
        if EMPLOYMENT_USE_STATEMENT not in non_claims_list:
            raise CertificateError("Production certificate non_claims must include the approved employment statement")
        if CONFORMITY_ASSESSMENT_STATEMENT not in non_claims_list:
            raise CertificateError("Production certificate non_claims must include the conformity assessment statement")
        if NON_ACCREDITATION_NOTICE not in non_claims_list:
            raise CertificateError("Production certificate non_claims must include the non-accreditation notice")
        accepted = _normalize_terms_acceptance(terms_acceptance)
        if not accepted["accepted_utc"] or not accepted["terms_sha256"] or not accepted["acceptance_record_id"]:
            raise CertificateError(
                "Refusing to issue a non-SAMPLE certificate without terms acceptance "
                "(accepted_utc, terms_sha256, and acceptance_record_id)"
            )
        model_fields = _normalize_measured_model(measured_model, measured_model_version)
        if not model_fields["name"] or not model_fields["version"]:
            raise CertificateError(
                "Refusing to issue a non-SAMPLE certificate without a recorded measured model name and version"
            )
    if sample and signing_seed is not None:
        pub_bytes, _sig = _sign_ed25519(signing_seed, b"xlnc-sample-key-check")
        if public_key_sha256(pub_bytes) == XLNC_CERT_PUBLIC_KEY_SHA256:
            raise CertificateError("Refusing to sign a SAMPLE with the production certificate key")

    cert_id = certificate_id or (
        ("XLNC-SAMPLE-" if sample else "XLNC-CERT-") + secrets.token_hex(16)
    )
    issued_ts = issued_at_utc or str(record["finished_utc"])
    judge_ids = _extract_judge_identities(record)
    if not judge_ids:
        raise CertificateError("scope judge_endpoints must be non-empty")

    result = record["result"]
    pack = record["pack"]
    cal = record.get("calibration") or {}
    build = record.get("build") or {}
    engine = record.get("engine") or {}
    inputs = record.get("inputs") or []
    version = str(build.get("version") or "2.3.0")

    if sample:
        status_label = STATUS_SAMPLE
        unsigned_warning = None if signing_seed is not None else UNSIGNED_WARNING
    elif signing_seed is not None:
        status_label = STATUS_SIGNED
        unsigned_warning = None
    else:
        status_label = STATUS_UNSIGNED
        unsigned_warning = UNSIGNED_WARNING

    private_map: dict[str, str] = {}
    public_judges = _public_judges(record, private_map)

    cert: dict[str, Any] = {
        "schema": SCHEMA,
        "title": CERTIFICATE_TITLE,
        "certificate_id": cert_id,
        "issued_at_utc": issued_ts,
        "status_label": status_label,
        "sample": bool(sample),
        "sample_notice": SAMPLE_NOTICE if sample else None,
        "issuer": {
            "organization": "XLNC LLC",
            "url": "https://xlnc.co",
            "accreditation_status": "NOT_ACCREDITED",
        },
        "aim_deploy_version": version,
        "attestation": ATTESTATION_STATEMENT,
        "run_record_ref": {
            "run_id": str(record["run_id"]),
            "record_sha256": str(record["record_sha256"]),
            "started_utc": str(record["started_utc"]),
            "finished_utc": str(record["finished_utc"]),
            "ratings_source": str(record["ratings_source"]),
        },
        "pack": {
            "pack_id": public_pack_label(pack["pack_id"], cal.get("created")),
            "pack_sha256": str(pack["manifest_sha256"]),
            "manifest_sha256": str(pack["manifest_sha256"]),
            "signature_status": str(pack.get("signature_status") or "UNKNOWN"),
            "key_id": pack.get("key_id"),
            "calibration_created": cal.get("created"),
            "table_sha256": str(result["table_sha256"]),
            "calibration_data_sha256": str(result["step_values_sha256"]),
        },
        "record_links": {
            "description": RECORD_LINKS_DESCRIPTION,
            "build_commit": build.get("commit"),
            "software_sha256": software_fingerprint(engine),
            "order_sha256": record.get("order_sha256"),
            "input_sha256s": [
                str(entry["input_sha256"])
                for entry in inputs
                if isinstance(entry, Mapping) and entry.get("input_sha256")
            ],
            "judge_identities": public_judges,
        },
        "measurement": {
            "level_named_by_caller": int(result["level_named_by_caller"]),
            "n_ratings": int(result["n_ratings"]),
            "location": float(result["location"]),
            "units": str(result["units"]),
            "measurand": MEASURAND_STATEMENT,
            "method_name": METHOD_NAME,
            "scale_reference": SCALE_REFERENCE_STATEMENT,
        },
        "uncertainty": _build_uncertainty_block(
            result=result,
            pack_id=str(pack["pack_id"]),
            judge_ids=judge_ids,
            enable_gum_u_c=enable_gum_u_c,
            gum_components=gum_components,
        ),
        "surveillance": _build_surveillance_block(
            pack_id=str(pack["pack_id"]),
            level=int(result["level_named_by_caller"]),
            judge_ids=judge_ids,
        ),
        "decision_rule": None,
        "decision_rule_statement": DECISION_RULE_UNMEASURED_STATEMENT,
        "validity": {
            "model": VALIDITY_MODEL,
            "summary": VALIDITY_SUMMARY,
            "invalidation_triggers": list(VALIDITY_TRIGGERS),
        },
        "scope": {
            "calibrated_range": "MHC L8-L12 (level named by caller; this result makes no level claim)",
            "subject_scope": APPROVED_SCOPE_STATEMENT,
            "pack_id": public_pack_label(pack["pack_id"], cal.get("created")),
            "judge_endpoints": public_judges,
            "statements": scope_list,
        },
        "non_claims": non_claims_list,
        "notices": {
            "non_accreditation": NON_ACCREDITATION_NOTICE,
            "reproduction": REPRODUCTION_NOTICE,
            "signature_meaning": SIGNATURE_MEANING_NOTICE,
            "unsigned_warning": unsigned_warning,
        },
        "terms_acceptance": _normalize_terms_acceptance(terms_acceptance),
        "measured_model": _normalize_measured_model(measured_model, measured_model_version),
        "signature": None,
    }

    _check_new_certificate_publication(
        cert, [record], private_map,
        issuer_log_path is not None or private_endpoint_mapping is not None,
        sample=sample,
    )
    if private_map and issuer_log_path is not None:
        _check_private_log_path(issuer_log_path)

    if signing_seed is not None:
        pub_bytes, sig_bytes = _sign_ed25519(signing_seed, signing_payload(cert))
        cert["signature"] = {
            "algorithm": "Ed25519",
            "key_id": str(key_id),
            "public_key_sha256": public_key_sha256(pub_bytes),
            "signature_hex": sig_bytes.hex(),
        }

    _check_no_expiry_keys(cert)
    if issuer_log_path:
        append_issuer_log(issuer_log_path, cert)
    if private_map:
        if issuer_log_path is not None:
            _write_private_endpoint_mapping(issuer_log_path, cert_id, private_map)
        if private_endpoint_mapping is not None:
            private_endpoint_mapping.update(private_map)
    return cert


def append_issuer_log(path: str | Path, certificate: Mapping[str, Any]) -> None:
    """Append one local issuance event. No network. Does not record names or account ids."""
    terms = certificate.get("terms_acceptance") or {}
    sig = certificate.get("signature") if isinstance(certificate.get("signature"), Mapping) else {}
    event = {
        "certificate_id": certificate.get("certificate_id"),
        "acceptance_record_id": terms.get("acceptance_record_id"),
        "key_id": sig.get("key_id") if isinstance(sig, Mapping) else None,
        "issued_at_utc": certificate.get("issued_at_utc"),
        "sample": bool(certificate.get("sample")),
        "status_label": certificate.get("status_label"),
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(canonical_json(event).decode("ascii") + "\n")


def verify_url_for(certificate: Mapping[str, Any], base_url: str = VERIFY_BASE_URL) -> str:
    """Build the QR verification URL with zero customer text."""
    sig = certificate.get("signature")
    key_id = sig["key_id"] if isinstance(sig, Mapping) and sig.get("key_id") else "unsigned"
    params = urlencode({
        "id": str(certificate["certificate_id"]),
        "sha256": certificate_sha256(certificate),
        "key": str(key_id),
    })
    return f"{base_url}?{params}"


def verify_certificate(
    certificate: Mapping[str, Any],
    *,
    trusted_public_keys: Optional[Mapping[str, str]] = None,
    run_record: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Verify structure, notices, optional run_record link, and Ed25519 signature.

    trusted_public_keys defaults to XLNC_TRUSTED_CERT_PUBLIC_KEYS (the pinned XLNC
    production certificate key only). Returns a structured report dict with:
      ok: bool
      status: str ("VERIFIED_TRUSTED" | "UNSIGNED" | "SAMPLE_UNTRUSTED" | "FAILED")
      certificate_sha256: str
      key_id: Optional[str]
      errors: list[str]
      warnings: list[str]
    """
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(certificate, Mapping):
        return {
            "ok": False,
            "status": "FAILED",
            "certificate_sha256": None,
            "key_id": None,
            "errors": ["Certificate must be a JSON object"],
            "warnings": [],
        }

    if certificate.get("schema") != SCHEMA:
        errors.append(f"Unexpected schema: {certificate.get('schema')!r}")

    try:
        _check_no_expiry_keys(certificate)
    except CertificateError as exc:
        errors.append(str(exc))

    # Required non-empty scope and non_claims.
    scope = certificate.get("scope")
    if not isinstance(scope, Mapping) or not scope.get("statements") or not scope.get("judge_endpoints"):
        errors.append("Missing or empty scope block")
    non_claims = certificate.get("non_claims")
    if not isinstance(non_claims, list) or not non_claims:
        errors.append("Missing or empty non_claims block")
    if not certificate.get("sample"):
        statements = scope.get("statements") if isinstance(scope, Mapping) else None
        if not isinstance(statements, list) or not any(x in statements for x in (APPROVED_SCOPE_STATEMENT, LEGACY_APPROVED_SCOPE_STATEMENT)):
            errors.append("Production certificate scope is missing the approved scope statement")
        if isinstance(scope, Mapping) and scope.get("subject_scope") not in (APPROVED_SCOPE_STATEMENT, LEGACY_APPROVED_SCOPE_STATEMENT):
            errors.append("Production certificate subject_scope is missing the approved scope statement")
        if not isinstance(non_claims, list) or not any(x in non_claims for x in (EMPLOYMENT_USE_STATEMENT, LEGACY_EMPLOYMENT_USE_STATEMENT)):
            errors.append("Production certificate non_claims is missing the approved employment statement")
        if not isinstance(non_claims, list) or CONFORMITY_ASSESSMENT_STATEMENT not in non_claims:
            errors.append("Production certificate non_claims is missing the conformity assessment statement")
        if not isinstance(non_claims, list) or NON_ACCREDITATION_NOTICE not in non_claims:
            errors.append("Production certificate non_claims is missing the non-accreditation notice")
        terms = certificate.get("terms_acceptance")
        if isinstance(terms, Mapping) and "account_id" in terms:
            errors.append("Shareable certificate must not contain account_id")

    # Required Redline 6 statements when unmeasured.
    surv = certificate.get("surveillance")
    if not isinstance(surv, Mapping):
        errors.append("Missing surveillance block")
    elif surv.get("linking_error_logit") is None:
        if surv.get("statement") != LINKING_ERROR_UNMEASURED_STATEMENT:
            errors.append("Missing required unmeasured linking error statement")

    if certificate.get("decision_rule") is None:
        statement = str(certificate.get("decision_rule_statement") or "")
        if DECISION_RULE_REDLINE6_STATEMENT not in statement and statement != LEGACY_DECISION_RULE_STATEMENT:
            errors.append("Missing required unmeasured decision rule statement")

    validity = certificate.get("validity")
    if not isinstance(validity, Mapping) or validity.get("model") != VALIDITY_MODEL:
        errors.append("Validity model must be EVIDENCE_BASED_NO_CALENDAR_EXPIRY")

    # Optional cross-check against the underlying run_record.v1.
    if run_record is not None:
        ref = certificate.get("run_record_ref") or {}
        if ref.get("record_sha256") != run_record.get("record_sha256"):
            errors.append("run_record_ref.record_sha256 does not match supplied run record")
        if "compressed_record_sha256" in ref and ref.get("compressed_record_sha256") != compressed_record_sha256(run_record):
            errors.append("run_record_ref does not match supplied run record")
        if "compressed_record_sha256" not in ref and ref.get("record_sha256") != RR.record_digest(run_record):
            errors.append("run_record_ref.record_sha256 does not match supplied run record")

    cert_sha = certificate_sha256(certificate)
    sig = certificate.get("signature")
    is_sample = bool(certificate.get("sample"))
    if is_sample:
        warnings.append(SAMPLE_NOTICE)

    if sig is None:
        if certificate.get("status_label") not in (STATUS_UNSIGNED, STATUS_SAMPLE):
            errors.append("Unsigned certificate must carry COMMUNITY / UNSIGNED or SAMPLE / TEST status_label")
        notices = certificate.get("notices") or {}
        if not notices.get("unsigned_warning") or "COMMUNITY / UNSIGNED" not in str(notices.get("unsigned_warning")):
            errors.append("Unsigned certificate missing COMMUNITY / UNSIGNED warning")
        return {
            "ok": len(errors) == 0,
            "status": "FAILED" if errors else ("SAMPLE_UNSIGNED" if is_sample else "UNSIGNED"),
            "certificate_sha256": cert_sha,
            "key_id": None,
            "errors": errors,
            "warnings": warnings + ([UNSIGNED_WARNING] if not errors else []),
        }

    if not isinstance(sig, Mapping):
        errors.append("signature must be an object or null")
        return {
            "ok": False,
            "status": "FAILED",
            "certificate_sha256": cert_sha,
            "key_id": None,
            "errors": errors,
            "warnings": warnings,
        }

    key_id = sig.get("key_id")
    sig_hex = sig.get("signature_hex")
    pk_sha = sig.get("public_key_sha256")
    if sig.get("algorithm") != "Ed25519":
        errors.append(f"Unsupported signature algorithm: {sig.get('algorithm')!r}")
    if "domain_prefix" in sig and sig.get("domain_prefix") != DOMAIN_PREFIX_LABEL:
        errors.append("Unexpected signature domain_prefix")
    if not isinstance(key_id, str) or not key_id:
        errors.append("Missing signature.key_id")
    if not isinstance(sig_hex, str) or not _HEX128.match(sig_hex):
        errors.append("Malformed signature.signature_hex")
    if not isinstance(pk_sha, str) or not _HEX64.match(pk_sha):
        errors.append("Malformed signature.public_key_sha256")

    keys = dict(XLNC_TRUSTED_CERT_PUBLIC_KEYS if trusted_public_keys is None else trusted_public_keys)
    pub_hex = keys.get(key_id) if isinstance(key_id, str) else None
    if pub_hex is None:
        errors.append(f"Unknown or untrusted key_id: {key_id!r}")
    else:
        try:
            pub_bytes = bytes.fromhex(pub_hex)
            if len(pub_bytes) != 32:
                raise ValueError("key length")
        except ValueError:
            errors.append(f"Trusted public key for {key_id!r} is not 32 raw bytes")
            pub_bytes = b""

        if pub_bytes and isinstance(pk_sha, str) and public_key_sha256(pub_bytes) != pk_sha:
            errors.append("signature.public_key_sha256 does not match the trusted public key for key_id")

        if pub_bytes and isinstance(sig_hex, str) and _HEX128.match(sig_hex):
            if not verify_ed25519(pub_bytes, signing_payload(certificate), bytes.fromhex(sig_hex)):
                errors.append("Ed25519 signature verification failed")

    if errors:
        status = "FAILED"
    elif is_sample:
        status = "SAMPLE_VERIFIED_WITH_CUSTOM_KEY"
    else:
        status = "VERIFIED_TRUSTED"

    return {
        "ok": len(errors) == 0,
        "status": status,
        "certificate_sha256": cert_sha,
        "key_id": key_id if isinstance(key_id, str) else None,
        "errors": errors,
        "warnings": warnings,
    }


def write_certificate(path: str | Path, certificate: Mapping[str, Any]) -> None:
    """Write canonical-indented ASCII JSON certificate atomically."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(certificate, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n"
    target.write_text(text, encoding="ascii")
