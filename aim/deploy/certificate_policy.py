# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Policy metadata fields (fields only) for XLNC AIM certificates.

Provides structured references for impartiality policy, conflict declarations,
complaints and appeals, named signatory, and records retention for certificates
XLNC issues itself. Policy text awaits legal review and adoption; unset fields
remain null with status PENDING_LAW_REVIEW_AND_ADOPTION.

Offline only; standard library only.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Mapping, Optional

from aim.deploy import certificate as CERT
from aim.deploy import certificate_multi as MULTI

SCHEMA = "xlnc.aim.certificate_policy_refs.v1"
STATUS_PENDING = "PENDING_LAW_REVIEW_AND_ADOPTION"
STATUS_ADOPTED = "ADOPTED"
ALLOWED_POLICY_STATUSES = (STATUS_PENDING, STATUS_ADOPTED)

SCOPE_NOTE = (
    "Policy references for certificates XLNC issues itself. "
    "XLNC is not an accredited certification body; policy text awaits legal review and adoption."
)

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _opt_str(val: Any, field: str) -> Optional[str]:
    if val is None:
        return None
    if not isinstance(val, str) or not val.strip():
        raise CERT.CertificateError(f"{field} must be a non-empty string or null")
    return val.strip()


def _opt_sha256(val: Any, field: str) -> Optional[str]:
    s = _opt_str(val, field)
    if s is not None and not _HEX64.match(s):
        raise CERT.CertificateError(f"{field} must be 64 lowercase hex characters or null")
    return s


def build_policy_metadata(
    *,
    status: str = STATUS_PENDING,
    impartiality_policy_ref: Optional[Mapping[str, Any]] = None,
    conflict_declaration: Optional[Mapping[str, Any]] = None,
    complaints_appeals_ref: Optional[Mapping[str, Any]] = None,
    named_signatory: Optional[Mapping[str, Any]] = None,
    records_retention_ref: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Build and validate a policy metadata fields object (no policy prose)."""
    if status not in ALLOWED_POLICY_STATUSES:
        raise CERT.CertificateError(f"Invalid policy status {status!r}; expected one of {ALLOWED_POLICY_STATUSES}")

    imp = impartiality_policy_ref or {}
    conf = conflict_declaration or {}
    comp = complaints_appeals_ref or {}
    sig = named_signatory or {}
    ret = records_retention_ref or {}

    declared = conf.get("declared")
    if declared is not None and not isinstance(declared, bool):
        raise CERT.CertificateError("conflict_declaration.declared must be a boolean or null")

    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "status": status,
        "scope_note": SCOPE_NOTE,
        "impartiality_policy_ref": {
            "document_id": _opt_str(imp.get("document_id"), "impartiality_policy_ref.document_id"),
            "version": _opt_str(imp.get("version"), "impartiality_policy_ref.version"),
            "url": _opt_str(imp.get("url"), "impartiality_policy_ref.url"),
            "sha256": _opt_sha256(imp.get("sha256"), "impartiality_policy_ref.sha256"),
        },
        "conflict_declaration": {
            "declared": declared,
            "statement_ref": _opt_str(conf.get("statement_ref"), "conflict_declaration.statement_ref"),
        },
        "complaints_appeals_ref": {
            "document_id": _opt_str(comp.get("document_id"), "complaints_appeals_ref.document_id"),
            "version": _opt_str(comp.get("version"), "complaints_appeals_ref.version"),
            "url": _opt_str(comp.get("url"), "complaints_appeals_ref.url"),
            "contact_channel": _opt_str(comp.get("contact_channel"), "complaints_appeals_ref.contact_channel"),
        },
        "named_signatory": {
            "name": _opt_str(sig.get("name"), "named_signatory.name"),
            "role": _opt_str(sig.get("role"), "named_signatory.role"),
            "organization": _opt_str(sig.get("organization"), "named_signatory.organization"),
        },
        "records_retention_ref": {
            "document_id": _opt_str(ret.get("document_id"), "records_retention_ref.document_id"),
            "version": _opt_str(ret.get("version"), "records_retention_ref.version"),
            "url": _opt_str(ret.get("url"), "records_retention_ref.url"),
        },
    }
    validate_policy_metadata(doc)
    return doc


def validate_policy_metadata(doc: Mapping[str, Any]) -> None:
    """Validate an xlnc.aim.certificate_policy_refs.v1 object."""
    if not isinstance(doc, Mapping):
        raise CERT.CertificateError("Policy metadata must be a JSON object")
    expected_top = {
        "schema",
        "status",
        "scope_note",
        "impartiality_policy_ref",
        "conflict_declaration",
        "complaints_appeals_ref",
        "named_signatory",
        "records_retention_ref",
    }
    if set(doc.keys()) != expected_top:
        raise CERT.CertificateError(f"Policy metadata keys must be exactly {sorted(expected_top)}")
    if doc.get("schema") != SCHEMA:
        raise CERT.CertificateError(f"Unsupported policy metadata schema: {doc.get('schema')!r}")
    if doc.get("status") not in ALLOWED_POLICY_STATUSES:
        raise CERT.CertificateError(f"Invalid policy metadata status: {doc.get('status')!r}")
    CERT._check_no_expiry_keys(doc)

    # Validate nested structures
    imp = doc["impartiality_policy_ref"]
    if not isinstance(imp, Mapping) or set(imp.keys()) != {"document_id", "version", "url", "sha256"}:
        raise CERT.CertificateError("Invalid impartiality_policy_ref structure")
    _opt_sha256(imp.get("sha256"), "impartiality_policy_ref.sha256")

    conf = doc["conflict_declaration"]
    if not isinstance(conf, Mapping) or set(conf.keys()) != {"declared", "statement_ref"}:
        raise CERT.CertificateError("Invalid conflict_declaration structure")
    if conf.get("declared") is not None and not isinstance(conf.get("declared"), bool):
        raise CERT.CertificateError("conflict_declaration.declared must be bool or null")

    comp = doc["complaints_appeals_ref"]
    if not isinstance(comp, Mapping) or set(comp.keys()) != {"document_id", "version", "url", "contact_channel"}:
        raise CERT.CertificateError("Invalid complaints_appeals_ref structure")

    sig = doc["named_signatory"]
    if not isinstance(sig, Mapping) or set(sig.keys()) != {"name", "role", "organization"}:
        raise CERT.CertificateError("Invalid named_signatory structure")

    ret = doc["records_retention_ref"]
    if not isinstance(ret, Mapping) or set(ret.keys()) != {"document_id", "version", "url"}:
        raise CERT.CertificateError("Invalid records_retention_ref structure")


def build_policy_attachment(
    certificate: Mapping[str, Any],
    policy_metadata: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a sidecar policy attachment bound to a certificate by id and SHA-256."""
    validate_policy_metadata(policy_metadata)
    schema = certificate.get("schema")
    if schema == CERT.SCHEMA:
        cert_sha = CERT.certificate_sha256(certificate)
    elif schema == MULTI.SCHEMA:
        cert_sha = MULTI.multi_certificate_sha256(certificate)
    else:
        raise CERT.CertificateError(f"Unsupported certificate schema: {schema!r}")

    return {
        "schema": SCHEMA,
        "certificate_id": str(certificate["certificate_id"]),
        "certificate_sha256": cert_sha,
        "policy_metadata": copy.deepcopy(dict(policy_metadata)),
    }


def write_policy_metadata(path: str | Path, doc: Mapping[str, Any]) -> None:
    Path(path).write_text(
        json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
