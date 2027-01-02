# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Anchor-bank manifest (reference data) for XLNC AIM certificates.

Holds IDs, counts, hashes and summary values only. Anchor text and per-anchor
locations are never stored in the manifest. The manifest records that
homogeneity across sources is not established and that stability monitoring is
in progress. Anchor bank records are modeled on reference-material practices
described in ISO 17034; XLNC does not claim that the anchor bank meets ISO 17034.

Offline only. Standard library only.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping

from aim.deploy import certificate as CERT

SCHEMA = "xlnc.aim.anchor_bank_manifest.v1"
HOMOGENEITY_STATEMENT = "homogeneity across sources not established"
STABILITY_STATEMENT = "stability monitoring in progress"

_MANIFEST_PATH = Path(__file__).resolve().parent / "schemas" / "anchor_bank_manifest_v1.json"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")

# Keys that would carry anchor text or per-anchor values; never allowed.
FORBIDDEN_KEYS = frozenset({
    "text", "texts", "anchor_text", "anchor_texts", "body", "content", "prompt",
    "assigned_value_by_anchor", "locations_by_anchor", "anchors",
})

REQUIRED_KEYS = (
    "schema", "anchor_bank_id", "anchor_bank_id_kind", "scale", "n_texts_in_frame",
    "n_anchors_with_assigned_values", "anchors_by_source", "n_texts_without_assigned_values",
    "assigned_values", "assigned_value_uncertainty", "anchors_by_band", "homogeneity",
    "stability", "last_checked", "custody", "anchor_text_published", "row_wording",
    "short_row_wording", "scope_note",
)


def _walk_keys(obj: Any):
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            yield str(k)
            yield from _walk_keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_keys(v)


def validate_anchor_bank_manifest(doc: Mapping[str, Any]) -> None:
    if not isinstance(doc, Mapping):
        raise CERT.CertificateError("Anchor-bank manifest must be a JSON object")
    if doc.get("schema") != SCHEMA:
        raise CERT.CertificateError(f"Unsupported anchor-bank manifest schema: {doc.get('schema')!r}")
    if set(doc.keys()) != set(REQUIRED_KEYS):
        raise CERT.CertificateError("Anchor-bank manifest keys do not match the manifest schema")
    bad = sorted(set(_walk_keys(doc)) & FORBIDDEN_KEYS)
    if bad:
        raise CERT.CertificateError(f"Anchor-bank manifest must not carry anchor text or per-anchor values: {bad}")
    if not _HEX64.match(str(doc.get("anchor_bank_id"))):
        raise CERT.CertificateError("anchor_bank_id must be a SHA-256 hex digest")
    if doc.get("anchor_text_published") is not False:
        raise CERT.CertificateError("anchor_text_published must be false")
    by_src = doc["anchors_by_source"]
    if sum(int(v) for v in by_src.values()) != int(doc["n_anchors_with_assigned_values"]):
        raise CERT.CertificateError("anchors_by_source does not sum to n_anchors_with_assigned_values")
    if int(doc["n_anchors_with_assigned_values"]) + int(doc["n_texts_without_assigned_values"]) != int(doc["n_texts_in_frame"]):
        raise CERT.CertificateError("Anchor counts do not sum to n_texts_in_frame")
    for src, bands in doc["anchors_by_band"].items():
        if sum(int(v) for v in bands.values()) != int(by_src[src]):
            raise CERT.CertificateError(f"anchors_by_band[{src}] does not sum to anchors_by_source[{src}]")
    if doc["homogeneity"].get("statement") != HOMOGENEITY_STATEMENT:
        raise CERT.CertificateError(f"homogeneity statement must be {HOMOGENEITY_STATEMENT!r}")
    if doc["stability"].get("statement") != STABILITY_STATEMENT:
        raise CERT.CertificateError(f"stability statement must be {STABILITY_STATEMENT!r}")
    CERT._check_no_expiry_keys(doc)


def load_anchor_bank_manifest(path: str | Path | None = None) -> dict[str, Any]:
    doc = json.loads(Path(path or _MANIFEST_PATH).read_text(encoding="utf-8"))
    validate_anchor_bank_manifest(doc)
    return doc


def manifest_sha256(doc: Mapping[str, Any]) -> str:
    return hashlib.sha256(CERT.canonical_json(doc)).hexdigest()


def anchor_bank_reference(doc: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Reference block a certificate or export can carry: IDs, counts, hashes, statements."""
    m = dict(doc) if doc is not None else load_anchor_bank_manifest()
    validate_anchor_bank_manifest(m)
    return copy.deepcopy({
        "schema": SCHEMA,
        "anchor_bank_id": m["anchor_bank_id"],
        "manifest_sha256": manifest_sha256(m),
        "n_anchors_with_assigned_values": m["n_anchors_with_assigned_values"],
        "anchors_by_source": m["anchors_by_source"],
        "homogeneity_statement": m["homogeneity"]["statement"],
        "stability_statement": m["stability"]["statement"],
        "last_checked": m["last_checked"],
        "row_wording": m["row_wording"],
        "anchor_text_published": False,
    })
