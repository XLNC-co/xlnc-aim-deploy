# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Multi-item and multi-occasion XLNC AIM certificates (xlnc.aim.certificate_multi.v1).

Wraps one or more completed aim.deploy.run_record.v1 documents into a single
certificate with a SHA-256 record linking each run record, the item set, the
calibration pack, and the scoring engine.

Offline only. Verification needs only the Python standard library; Ed25519
signing uses the optional cryptography extra (or pure-Python fallback only for
verification via pack_signature).
"""
from __future__ import annotations

import hashlib
import json
import math
import secrets
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from aim.deploy import certificate as CERT

SCHEMA = "xlnc.aim.certificate_multi.v1"
DOMAIN_PREFIX = b"xlnc.aim.certificate_multi.v1\x00"
DOMAIN_PREFIX_LABEL = "xlnc.aim.certificate_multi.v1\\x00"

SHA256_RECORD_DESCRIPTION = (
    "SHA-256 record linking this certificate to each run record, the item set, "
    "the calibration pack, and the scoring engine."
)


def _sha256_canonical(obj: Any) -> str:
    return hashlib.sha256(CERT.canonical_json(obj)).hexdigest()


def multi_signing_payload(certificate: Mapping[str, Any]) -> bytes:
    """Return the exact bytes signed by Ed25519 for a multi-item certificate."""
    body = {k: v for k, v in certificate.items() if k != "signature"}
    return DOMAIN_PREFIX + CERT.canonical_json(body)


def multi_certificate_sha256(certificate: Mapping[str, Any]) -> str:
    """SHA-256 hex digest of the canonical JSON of the multi-item certificate."""
    return hashlib.sha256(CERT.canonical_json(certificate)).hexdigest()


def _build_pack_record(record: Mapping[str, Any]) -> dict[str, Any]:
    pack = record["pack"]
    cal = record.get("calibration") or {}
    result = record["result"]
    core = {
        "pack_id": CERT.public_pack_label(pack["pack_id"], cal.get("created")),
        "pack_sha256": str(pack["manifest_sha256"]),
        "manifest_sha256": str(pack["manifest_sha256"]),
        "signature_status": str(pack.get("signature_status") or "UNKNOWN"),
        "key_id": pack.get("key_id"),
        "calibration_created": cal.get("created"),
        "table_sha256": str(result["table_sha256"]),
        "calibration_data_sha256": str(result["step_values_sha256"]),
    }
    return {**core, "pack_record_sha256": _sha256_canonical(core)}


def _build_engine_record(record: Mapping[str, Any]) -> dict[str, Any]:
    build = record.get("build") or {}
    engine = record.get("engine") or {}
    core = {
        "build_version": str(build.get("version") or "2.3.0"),
        "build_commit": build.get("commit"),
        "software_sha256": CERT.software_fingerprint(engine),
    }
    return {**core, "engine_record_sha256": _sha256_canonical(core)}


def _item_set_fingerprint_entries(run_entries: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            **({"compressed_record_sha256": str(entry["compressed_record_sha256"])}
               if "compressed_record_sha256" in entry else {}),
            "index": int(entry["index"]),
            "label": str(entry["label"]),
            "run_id": str(entry["run_id"]),
            "record_sha256": str(entry["record_sha256"]),
            "input_sha256s": list(entry["input_sha256s"]),
        }
        for entry in run_entries
    ]


def issue_multi_certificate(
    records: Sequence[Mapping[str, Any]],
    *,
    labels: Optional[Sequence[str]] = None,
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
    issuer_log_path: Optional[str] = None,
    private_endpoint_mapping: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    """Build (and optionally Ed25519-sign) an xlnc.aim.certificate_multi.v1 document."""
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)) or len(records) == 0:
        raise CERT.CertificateError("records must be a non-empty sequence of run_record mappings")
    if labels is not None:
        if len(labels) != len(records):
            raise CERT.CertificateError("labels length must match records length")
        label_list = [str(lb).strip() for lb in labels]
        if any(not lb for lb in label_list):
            raise CERT.CertificateError("labels must be non-empty strings")
    else:
        label_list = [f"item-{idx + 1}" for idx in range(len(records))]

    if signing_seed is not None and not key_id:
        raise CERT.CertificateError("key_id is required when signing_seed is provided")
    if key_id is not None and signing_seed is None:
        raise CERT.CertificateError("signing_seed is required when key_id is provided")

    scope_list = list(CERT.DEFAULT_SCOPE_STATEMENTS if scope_statements is None else scope_statements)
    non_claims_list = list(CERT.DEFAULT_NON_CLAIMS if non_claims is None else non_claims)
    if not scope_list or any(not isinstance(s, str) or not s.strip() for s in scope_list):
        raise CERT.CertificateError("scope statements must be non-empty")
    if not non_claims_list or any(not isinstance(s, str) or not s.strip() for s in non_claims_list):
        raise CERT.CertificateError("non_claims must be non-empty")

    for rec in records:
        CERT.validate_run_record_for_certificate(rec)

    first = records[0]
    first_pack = _build_pack_record(first)
    first_engine = _build_engine_record(first)
    first_level = int(first["result"]["level_named_by_caller"])
    first_units = str(first["result"]["units"])

    run_entries: list[dict[str, Any]] = []
    all_judges: list[str] = []
    seen_judges: set[str] = set()

    for idx, (rec, label) in enumerate(zip(records, label_list)):
        pack_rec = _build_pack_record(rec)
        if pack_rec["pack_record_sha256"] != first_pack["pack_record_sha256"]:
            raise CERT.CertificateError(
                f"Record {idx} pack does not match record 0 pack ({pack_rec['pack_id']} vs {first_pack['pack_id']})"
            )
        eng_rec = _build_engine_record(rec)
        if eng_rec["engine_record_sha256"] != first_engine["engine_record_sha256"]:
            raise CERT.CertificateError(
                f"Record {idx} engine build does not match record 0 engine build"
            )
        res = rec["result"]
        if int(res["level_named_by_caller"]) != first_level:
            raise CERT.CertificateError(
                f"Record {idx} level ({res['level_named_by_caller']}) does not match record 0 level ({first_level})"
            )
        if str(res["units"]) != first_units:
            raise CERT.CertificateError(f"Record {idx} units do not match record 0 units")

        for jid in CERT._extract_judge_identities(rec):
            if jid not in seen_judges:
                seen_judges.add(jid)
                all_judges.append(jid)

        inputs = rec.get("inputs") or []
        input_shas = [
            str(entry["input_sha256"])
            for entry in inputs
            if isinstance(entry, Mapping) and entry.get("input_sha256")
        ]
        run_entries.append(
            {
                "index": idx,
                "label": label,
                "run_id": str(rec["run_id"]),
                "record_sha256": str(rec["record_sha256"]),
                "started_utc": str(rec["started_utc"]),
                "finished_utc": str(rec["finished_utc"]),
                "ratings_source": str(rec["ratings_source"]),
                "order_sha256": rec.get("order_sha256"),
                "input_sha256s": input_shas,
                "level_named_by_caller": int(res["level_named_by_caller"]),
                "n_ratings": int(res["n_ratings"]),
                "location": float(res["location"]),
                "se_reported": float(res["se"]),
            }
        )

    if not all_judges:
        raise CERT.CertificateError("scope judge_endpoints must be non-empty")
    all_judges.sort()

    item_set_sha256 = _sha256_canonical(_item_set_fingerprint_entries(run_entries))
    locations = [e["location"] for e in run_entries]
    ses = [e["se_reported"] for e in run_entries]
    n_items = len(run_entries)
    mean_loc = sum(locations) / n_items
    if n_items >= 2:
        between_sd: Optional[float] = math.sqrt(
            sum((x - mean_loc) ** 2 for x in locations) / (n_items - 1)
        )
    else:
        between_sd = None
    se_rms = math.sqrt(sum(s * s for s in ses) / n_items)
    total_ratings = sum(e["n_ratings"] for e in run_entries)

    synth_result = {
        "location": mean_loc,
        "se": se_rms,
        "se_engine": first["result"].get("se_engine"),
        "se_seat": first["result"].get("se_seat"),
        "range_low": mean_loc - 2.0 * se_rms,
        "range_high": mean_loc + 2.0 * se_rms,
    }

    cert_id = certificate_id or (
        ("XLNC-SAMPLE-" if sample else "XLNC-CERT-") + secrets.token_hex(16)
    )
    issued_ts = issued_at_utc or max(e["finished_utc"] for e in run_entries)
    private_map: dict[str, str] = {}
    # A model used through a private host in any run is private for the whole certificate.
    public_by_record = [set(CERT._public_judges(rec, private_map)) for rec in records]
    reverse = {identity: ref for ref, identity in private_map.items()}
    public_judges = sorted({reverse.get(jid, jid) for jid in all_judges})

    if sample:
        status_label = CERT.STATUS_SAMPLE
        unsigned_warning = None if signing_seed is not None else CERT.UNSIGNED_WARNING
    elif signing_seed is not None:
        status_label = CERT.STATUS_SIGNED
        unsigned_warning = None
    else:
        status_label = CERT.STATUS_UNSIGNED
        unsigned_warning = CERT.UNSIGNED_WARNING

    cert: dict[str, Any] = {
        "schema": SCHEMA,
        "title": CERT.CERTIFICATE_TITLE,
        "certificate_id": cert_id,
        "issued_at_utc": issued_ts,
        "status_label": status_label,
        "sample": bool(sample),
        "sample_notice": CERT.SAMPLE_NOTICE if sample else None,
        "issuer": {
            "organization": "XLNC LLC",
            "url": "https://xlnc.co",
            "accreditation_status": "NOT_ACCREDITED",
        },
        "aim_deploy_version": first_engine["build_version"],
        "attestation": CERT.ATTESTATION_STATEMENT,
        "sha256_record": {
            "description": SHA256_RECORD_DESCRIPTION,
            "item_count": n_items,
            "item_set_sha256": item_set_sha256,
            "run_records": run_entries,
            "pack": first_pack,
            "engine": first_engine,
            "judge_identities": public_judges,
        },
        "measurement": {
            "level_named_by_caller": first_level,
            "n_items": n_items,
            "total_ratings": total_ratings,
            "mean_location": mean_loc,
            "min_location": min(locations),
            "max_location": max(locations),
            "between_item_sd": between_sd,
            "se_reported_rms": se_rms,
            "units": first_units,
            "measurand": CERT.MEASURAND_STATEMENT,
            "method_name": CERT.METHOD_NAME,
        },
        "uncertainty": CERT._build_uncertainty_block(
            result=synth_result,
            pack_id=str(first["pack"]["pack_id"]),
            judge_ids=all_judges,
            enable_gum_u_c=enable_gum_u_c,
            gum_components=gum_components,
        ),
        "surveillance": CERT._build_surveillance_block(
            pack_id=str(first["pack"]["pack_id"]),
            level=first_level,
            judge_ids=all_judges,
        ),
        "decision_rule": None,
        "decision_rule_statement": CERT.DECISION_RULE_UNMEASURED_STATEMENT,
        "validity": {
            "model": CERT.VALIDITY_MODEL,
            "summary": CERT.VALIDITY_SUMMARY,
            "invalidation_triggers": list(CERT.VALIDITY_TRIGGERS),
        },
        "scope": {
            "calibrated_range": "MHC L8-L12 (level named by caller; this result makes no level claim)",
            "subject_scope": (
                "AI outputs only. AIM calibrations were done on AI outputs, not on people, "
                "and have not been checked for scoring individual people."
            ),
            "pack_id": first_pack["pack_id"],
            "judge_endpoints": public_judges,
            "statements": scope_list,
        },
        "non_claims": non_claims_list,
        "notices": {
            "non_accreditation": CERT.NON_ACCREDITATION_NOTICE,
            "reproduction": CERT.REPRODUCTION_NOTICE,
            "signature_meaning": CERT.SIGNATURE_MEANING_NOTICE,
            "unsigned_warning": unsigned_warning,
        },
        "terms_acceptance": CERT._normalize_terms_acceptance(terms_acceptance),
        "signature": None,
    }

    CERT._check_new_certificate_publication(
        cert, records, private_map,
        issuer_log_path is not None or private_endpoint_mapping is not None,
        sample=sample,
    )
    if private_map and issuer_log_path is not None:
        CERT._check_private_log_path(issuer_log_path)

    if signing_seed is not None:
        pub_bytes, sig_bytes = CERT._sign_ed25519(signing_seed, multi_signing_payload(cert))
        cert["signature"] = {
            "algorithm": "Ed25519",
            "key_id": str(key_id),
            "public_key_sha256": CERT.public_key_sha256(pub_bytes),
            "signature_hex": sig_bytes.hex(),
        }

    CERT._check_no_expiry_keys(cert)
    if issuer_log_path is not None:
        CERT.append_issuer_log(issuer_log_path, cert)
    if private_map:
        if issuer_log_path is not None:
            CERT._write_private_endpoint_mapping(issuer_log_path, cert_id, private_map)
        if private_endpoint_mapping is not None:
            private_endpoint_mapping.update(private_map)
    return cert


def verify_multi_certificate(
    certificate: Mapping[str, Any],
    *,
    trusted_public_keys: Optional[Mapping[str, str]] = None,
    run_records: Optional[Sequence[Mapping[str, Any]]] = None,
) -> dict[str, Any]:
    """Verify an xlnc.aim.certificate_multi.v1 document offline."""
    errors: list[str] = []
    if not isinstance(certificate, Mapping):
        return {"ok": False, "status": "INVALID", "errors": ["Certificate must be a JSON object"]}

    if certificate.get("schema") != SCHEMA:
        errors.append(f"Unsupported schema: {certificate.get('schema')!r}")

    try:
        CERT._check_no_expiry_keys(certificate)
    except CERT.CertificateError as exc:
        errors.append(str(exc))

    sha_rec = certificate.get("sha256_record")
    if not isinstance(sha_rec, Mapping):
        errors.append("Missing sha256_record object")
    else:
        entries = sha_rec.get("run_records")
        if not isinstance(entries, list) or not entries:
            errors.append("sha256_record.run_records must be a non-empty list")
        else:
            if sha_rec.get("item_count") != len(entries):
                errors.append("sha256_record.item_count does not match run_records length")
            expected_item_set_sha = _sha256_canonical(_item_set_fingerprint_entries(entries))
            if sha_rec.get("item_set_sha256") != expected_item_set_sha:
                errors.append("sha256_record.item_set_sha256 mismatch")

            pack_block = sha_rec.get("pack")
            if isinstance(pack_block, Mapping):
                pack_core = {k: v for k, v in pack_block.items() if k != "pack_record_sha256"}
                if pack_block.get("pack_record_sha256") != _sha256_canonical(pack_core):
                    errors.append("sha256_record.pack.pack_record_sha256 mismatch")
            else:
                errors.append("Missing sha256_record.pack")

            eng_block = sha_rec.get("engine")
            if isinstance(eng_block, Mapping):
                eng_core = {k: v for k, v in eng_block.items() if k != "engine_record_sha256"}
                if eng_block.get("engine_record_sha256") != _sha256_canonical(eng_core):
                    errors.append("sha256_record.engine.engine_record_sha256 mismatch")
            else:
                errors.append("Missing sha256_record.engine")

            if run_records is not None:
                if len(run_records) != len(entries):
                    errors.append(
                        f"Supplied run_records count ({len(run_records)}) does not match certificate ({len(entries)})"
                    )
                else:
                    for idx, (rec, entry) in enumerate(zip(run_records, entries)):
                        try:
                            CERT.validate_run_record_for_certificate(rec)
                        except CERT.CertificateError as exc:
                            errors.append(f"Run record {idx} invalid: {exc}")
                            continue
                        if rec.get("record_sha256") != entry.get("record_sha256"):
                            errors.append(f"Run record {idx} record_sha256 mismatch")
                        if "compressed_record_sha256" in entry and CERT.compressed_record_sha256(rec) != entry.get("compressed_record_sha256"):
                            errors.append(f"Run record {idx} record content mismatch")

    sig = certificate.get("signature")
    if sig is None:
        if errors:
            return {"ok": False, "status": "INVALID", "errors": errors}
        return {
            "ok": True,
            "status": "UNSIGNED",
            "errors": [],
            "certificate_id": certificate.get("certificate_id"),
            "certificate_sha256": multi_certificate_sha256(certificate),
        }

    if not isinstance(sig, Mapping):
        errors.append("signature must be an object or null")
        return {"ok": False, "status": "INVALID", "errors": errors}

    keys = trusted_public_keys if trusted_public_keys is not None else CERT.XLNC_TRUSTED_CERT_PUBLIC_KEYS
    key_id = sig.get("key_id")
    if not isinstance(key_id, str) or key_id not in keys:
        errors.append(f"Untrusted or unknown key_id: {key_id!r}")
        return {"ok": False, "status": "UNTRUSTED_KEY", "errors": errors}

    pub_bytes = bytes.fromhex(keys[key_id])
    if sig.get("public_key_sha256") != CERT.public_key_sha256(pub_bytes):
        errors.append("signature.public_key_sha256 does not match trusted public key")
    try:
        sig_bytes = bytes.fromhex(str(sig.get("signature_hex") or ""))
    except ValueError:
        sig_bytes = b""
        errors.append("signature.signature_hex is not valid hex")

    if "domain_prefix" in sig and sig.get("domain_prefix") != DOMAIN_PREFIX_LABEL:
        errors.append("Unexpected signature domain_prefix")

    if not errors and not CERT.verify_ed25519(pub_bytes, multi_signing_payload(certificate), sig_bytes):
        errors.append("Ed25519 signature verification failed")

    if errors:
        return {"ok": False, "status": "INVALID", "errors": errors}

    return {
        "ok": True,
        "status": "VERIFIED_TRUSTED",
        "errors": [],
        "certificate_id": certificate.get("certificate_id"),
        "certificate_sha256": multi_certificate_sha256(certificate),
        "key_id": key_id,
    }


def write_multi_certificate(path: str | Path, certificate: Mapping[str, Any]) -> None:
    """Write a multi-item certificate JSON deterministically."""
    Path(path).write_text(
        json.dumps(certificate, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
