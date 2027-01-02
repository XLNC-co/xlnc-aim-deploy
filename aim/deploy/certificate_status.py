# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Public status list management for XLNC AIM certificates (xlnc.aim.certificate_status.v1).

Manages and validates status.json entries containing only id, status, date, and
a reason from the fixed six-value enum. No customer names, model names, or
measurement results are permitted. Offline only; signing is handled separately.
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any, Mapping, Optional

from aim.deploy import certificate as CERT

SCHEMA = CERT.STATUS_LIST_SCHEMA

ALLOWED_STATUS_REASONS: tuple[str, ...] = (
    "Endpoint changed",
    "Anchor drift detected",
    "Fingerprint or signature check failed",
    "Issued in error",
    "Signing key compromised",
    "Misuse",
)

ALLOWED_STATUS_VALUES: tuple[str, ...] = ("valid", "withdrawn")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")


def _now_utc_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_iso_date(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise CERT.CertificateError(f"{label} must be YYYY-MM-DD, got {value!r}")
    try:
        _dt.date.fromisoformat(value)
    except ValueError as exc:
        raise CERT.CertificateError(f"{label} is not a valid calendar date: {value!r}") from exc
    return value


def _validate_utc_timestamp(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _UTC_RE.match(value):
        raise CERT.CertificateError(f"{label} must be an ISO-8601 UTC timestamp, got {value!r}")
    return value


def validate_status_entry(entry: Mapping[str, Any], index: Optional[int] = None) -> dict[str, Any]:
    """Validate one status.json entry and return a normalized copy."""
    prefix = f"Status entry {index}" if index is not None else "Status entry"
    if not isinstance(entry, Mapping):
        raise CERT.CertificateError(f"{prefix} must be a JSON object")
    if set(entry.keys()) != {"id", "status", "date", "reason"}:
        raise CERT.CertificateError(
            f"{prefix} must contain only id, status, date, and reason (no names, models, or results)"
        )
    cert_id = entry.get("id")
    if not isinstance(cert_id, str) or not cert_id.strip() or any(ch.isspace() for ch in cert_id):
        raise CERT.CertificateError(f"{prefix}: id must be a non-empty string with no whitespace")
    st = entry.get("status")
    if st not in ALLOWED_STATUS_VALUES:
        raise CERT.CertificateError(f"{prefix}: invalid status {st!r}")
    date_str = _validate_iso_date(entry.get("date"), f"{prefix}.date")
    reason = entry.get("reason")
    if st == "valid":
        if reason is not None:
            raise CERT.CertificateError(f"{prefix}: valid entry must have reason=null")
    else:
        if reason not in ALLOWED_STATUS_REASONS:
            raise CERT.CertificateError(
                f"{prefix}: invalid withdrawal reason {reason!r}; must be one of {ALLOWED_STATUS_REASONS}"
            )
    return {
        "id": cert_id,
        "status": st,
        "date": date_str,
        "reason": reason,
    }


def validate_status_list(status_doc: Mapping[str, Any]) -> None:
    """Validate a complete xlnc.aim.certificate_status.v1 document."""
    CERT.validate_status_list(status_doc)
    _validate_utc_timestamp(status_doc.get("updated_utc"), "updated_utc")
    seen_ids: set[str] = set()
    for idx, entry in enumerate(status_doc["certificates"]):
        norm = validate_status_entry(entry, index=idx)
        if norm["id"] in seen_ids:
            raise CERT.CertificateError(f"Duplicate certificate id in status list: {norm['id']!r}")
        seen_ids.add(norm["id"])


def init_status_list(*, updated_utc: Optional[str] = None) -> dict[str, Any]:
    """Create a new empty xlnc.aim.certificate_status.v1 document."""
    ts = updated_utc or _now_utc_iso()
    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "updated_utc": ts,
        "certificates": [],
    }
    validate_status_list(doc)
    return doc


def upsert_status_entry(
    status_doc: Mapping[str, Any],
    *,
    certificate_id: str,
    status: str,
    date: str,
    reason: Optional[str] = None,
    updated_utc: Optional[str] = None,
) -> dict[str, Any]:
    """Return a validated copy of status_doc with the entry added or updated."""
    validate_status_list(status_doc)
    new_entry = validate_status_entry(
        {
            "id": certificate_id,
            "status": status,
            "date": date,
            "reason": reason,
        }
    )
    entries = [copy.deepcopy(e) for e in status_doc["certificates"] if e["id"] != new_entry["id"]]
    entries.append(new_entry)
    entries.sort(key=lambda e: e["id"])
    out: dict[str, Any] = {
        "schema": SCHEMA,
        "updated_utc": updated_utc or _now_utc_iso(),
        "certificates": entries,
    }
    validate_status_list(out)
    return out


def load_status_list(path: str | Path) -> dict[str, Any]:
    """Read and validate a status.json file."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_status_list(doc)
    return doc


def write_status_list(path: str | Path, status_doc: Mapping[str, Any]) -> None:
    """Validate and write a status.json file deterministically."""
    validate_status_list(status_doc)
    Path(path).write_text(
        json.dumps(status_doc, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
