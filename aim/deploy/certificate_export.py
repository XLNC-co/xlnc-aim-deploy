# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Exports for XLNC AIM certificates: flat JSON summary, CSV, and draft evidence-pack mappings.

Supports both single-run certificates (xlnc.aim.certificate.v1) and multi-item
certificates (xlnc.aim.certificate_multi.v1). Maps existing measurement evidence
and states which fields are not yet measured or missing. Does not claim legal,
regulatory, or standards conformity. Offline only; standard library only.
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any, Mapping, Sequence, Union

from aim.deploy import certificate as CERT
from aim.deploy import certificate_multi as MULTI
from aim.deploy import uncertainty as UNC

FLAT_EXPORT_SCHEMA = "xlnc.aim.certificate_export_flat.v1"
EVIDENCE_PACK_SCHEMA = "xlnc.aim.certificate_evidence_pack.v1"
DRAFT_TEMPLATE_STATUS = "DRAFT_AWAITING_LAW_REVIEW"

EXPORT_NOTICE = (
    "This export maps existing AIM measurement evidence and states which fields "
    "are not yet measured or missing. It is not an accredited certificate and "
    "does not establish that any model or user meets any legal or regulatory requirement."
)

ALLOWED_TEMPLATES: tuple[str, ...] = (
    "general",
    "eu_ai_act_art15",
    "auditor_evidence",
    "insurer_questionnaire",
)

CSV_COLUMNS: tuple[str, ...] = (
    "schema",
    "source_schema",
    "certificate_id",
    "certificate_sha256",
    "issued_at_utc",
    "status_label",
    "sample",
    "accreditation_status",
    "aim_deploy_version",
    "pack_id",
    "pack_manifest_sha256",
    "pack_signature_status",
    "level_named_by_caller",
    "n_items",
    "n_ratings",
    "location",
    "units",
    "method",
    "se",
    "se_independence",
    "recorded_range_low",
    "recorded_range_high",
    "u_c",
    "nu_eff",
    "k",
    "interval_95",
    "stored_u_drift_interim_logit",
    "stored_u_drift_interim_nu",
    "stored_u_drift_interim_label",
    "linking_error_logit",
    "linking_error_statement",
    "decision_rule",
    "decision_rule_statement",
    "validity_model",
    "run_id_or_item_set_sha256",
    "record_or_pack_sha256",
    "judge_endpoints",
    "signature_key_id",
    "missing_evidence_fields",
)


def _display_unmeasured(val: Any) -> Any:
    if val is None:
        return "not yet measured"
    return val


def _format_interval(val: Any) -> str:
    if val is None:
        return "not yet measured"
    if isinstance(val, (list, tuple)) and len(val) == 2:
        return f"[{val[0]}, {val[1]}]"
    return str(val)


def flatten_certificate(certificate: Mapping[str, Any]) -> dict[str, Any]:
    """Return a deterministic flat JSON summary of a single or multi-item AIM certificate."""
    if not isinstance(certificate, Mapping):
        raise CERT.CertificateError("Certificate must be a JSON object")
    src_schema = certificate.get("schema")
    if src_schema not in (CERT.SCHEMA, MULTI.SCHEMA):
        raise CERT.CertificateError(f"Unsupported certificate schema for export: {src_schema!r}")

    is_multi = src_schema == MULTI.SCHEMA
    cert_sha = MULTI.multi_certificate_sha256(certificate) if is_multi else CERT.certificate_sha256(certificate)
    meas = certificate["measurement"]
    unc = certificate["uncertainty"]
    surv = certificate["surveillance"]
    sig = certificate.get("signature")

    if is_multi:
        sha_rec = certificate["sha256_record"]
        pack = sha_rec["pack"]
        n_items = int(meas["n_items"])
        n_ratings = int(meas["total_ratings"])
        location = float(meas["mean_location"])
        ref_primary = str(sha_rec["item_set_sha256"])
        ref_secondary = str(pack["pack_record_sha256"])
        judges = list(sha_rec["judge_identities"])
    else:
        pack = certificate["pack"]
        run_ref = certificate["run_record_ref"]
        n_items = 1
        n_ratings = int(meas["n_ratings"])
        location = float(meas["location"])
        ref_primary = str(run_ref["run_id"])
        ref_secondary = str(run_ref["record_sha256"])
        judges = list(certificate["scope"]["judge_endpoints"])

    u_c_val = unc.get("u_c")
    nu_eff_val = None if u_c_val is None else unc.get("nu_eff")
    k_val = unc.get("k")
    interval_95_val = unc.get("interval_95")
    stored_comps = UNC.load_u_c_components()
    stored_drift = stored_comps["u_drift_interim"]
    linking_val = surv.get("linking_error_logit")
    dec_rule = certificate.get("decision_rule")

    missing: list[str] = []
    if u_c_val is None:
        missing.append("uncertainty.u_c")
    if k_val is None:
        missing.append("uncertainty.k")
    if interval_95_val is None:
        missing.append("uncertainty.interval_95")
    if linking_val is None:
        missing.append("surveillance.linking_error_logit")
    if dec_rule is None:
        missing.append("decision_rule")
    if sig is None:
        missing.append("signature")
    if not certificate.get("policy_metadata"):
        missing.append("policy_metadata")

    return {
        "schema": FLAT_EXPORT_SCHEMA,
        "source_schema": str(src_schema),
        "export_notice": EXPORT_NOTICE,
        "certificate_id": str(certificate["certificate_id"]),
        "certificate_sha256": cert_sha,
        "issued_at_utc": str(certificate["issued_at_utc"]),
        "status_label": str(certificate["status_label"]),
        "sample": bool(certificate["sample"]),
        "accreditation_status": str(certificate["issuer"]["accreditation_status"]),
        "aim_deploy_version": str(certificate["aim_deploy_version"]),
        "pack_id": str(pack["pack_id"]),
        "pack_manifest_sha256": str(pack["manifest_sha256"]),
        "pack_signature_status": str(pack["signature_status"]),
        "level_named_by_caller": int(meas["level_named_by_caller"]),
        "n_items": n_items,
        "n_ratings": n_ratings,
        "location": location,
        "units": str(meas["units"]),
        "method": str(meas["method_name"]),
        "se": float(unc["se"]),
        "se_independence": float(unc["se_independence"]),
        "recorded_range_low": float(unc["recorded_range_low"]),
        "recorded_range_high": float(unc["recorded_range_high"]),
        "u_c": _display_unmeasured(u_c_val),
        "nu_eff": _display_unmeasured(nu_eff_val),
        "k": "not reported" if k_val is None else k_val,
        "interval_95": _format_interval(interval_95_val),
        "stored_u_drift_interim_logit": float(stored_drift["value_logit"]),
        "stored_u_drift_interim_nu": int(stored_drift["nu"]),
        "stored_u_drift_interim_label": str(stored_drift["label"]),
        "linking_error_logit": _display_unmeasured(linking_val),
        "linking_error_statement": str(surv["statement"]),
        "decision_rule": "not yet measured" if dec_rule is None else json.dumps(dec_rule, sort_keys=True),
        "decision_rule_statement": str(certificate["decision_rule_statement"]),
        "validity_model": str(certificate["validity"]["model"]),
        "run_id_or_item_set_sha256": ref_primary,
        "record_or_pack_sha256": ref_secondary,
        "judge_endpoints": judges,
        "signature_key_id": None if sig is None else str(sig["key_id"]),
        "missing_evidence_fields": missing,
        "non_accreditation_notice": str(certificate["notices"]["non_accreditation"]),
        "reproduction_notice": str(certificate["notices"]["reproduction"]),
        "non_claims": list(certificate["non_claims"]),
    }


def export_certificate_json(certificate: Mapping[str, Any]) -> str:
    """Serialize a certificate's flat JSON summary deterministically."""
    flat = flatten_certificate(certificate)
    return json.dumps(flat, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def export_certificate_csv(
    certificates: Union[Mapping[str, Any], Sequence[Mapping[str, Any]]],
) -> str:
    """Serialize one or more certificates into a deterministic RFC 4180 CSV string."""
    if isinstance(certificates, Mapping):
        cert_list: Sequence[Mapping[str, Any]] = [certificates]
    else:
        cert_list = list(certificates)
        if not cert_list:
            raise CERT.CertificateError("At least one certificate is required for CSV export")

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
    writer.writeheader()
    for cert in cert_list:
        flat = flatten_certificate(cert)
        row: dict[str, Any] = {}
        for col in CSV_COLUMNS:
            val = flat.get(col)
            if isinstance(val, list):
                row[col] = "; ".join(str(x) for x in val)
            elif val is None:
                row[col] = ""
            else:
                row[col] = val
        writer.writerow(row)
    return buf.getvalue()


def export_evidence_pack(
    certificate: Mapping[str, Any],
    *,
    template: str = "general",
) -> dict[str, Any]:
    """Build a draft evidence-pack mapping for customer documentation.

    Maps existing certificate evidence to customer-facing slots and explicitly
    lists unmeasured and customer-owned fields. Marked DRAFT_AWAITING_LAW_REVIEW.
    """
    if template not in ALLOWED_TEMPLATES:
        raise CERT.CertificateError(f"Unsupported template {template!r}; expected one of {ALLOWED_TEMPLATES}")
    flat = flatten_certificate(certificate)

    common_evidence = {
        "measurement_result": {
            "level_named_by_caller": flat["level_named_by_caller"],
            "location": flat["location"],
            "units": flat["units"],
            "se": flat["se"],
            "recorded_range": [flat["recorded_range_low"], flat["recorded_range_high"]],
            "n_items": flat["n_items"],
            "n_ratings": flat["n_ratings"],
        },
        "uncertainty_and_limitations": {
            "u_c": flat["u_c"],
            "nu_eff": flat["nu_eff"],
            "k": flat["k"],
            "interval_95": flat["interval_95"],
            "stored_u_drift_interim": {
                "value_logit": flat["stored_u_drift_interim_logit"],
                "nu": flat["stored_u_drift_interim_nu"],
                "label": flat["stored_u_drift_interim_label"],
            },
            "linking_error_logit": flat["linking_error_logit"],
            "linking_error_statement": flat["linking_error_statement"],
            "decision_rule": flat["decision_rule"],
            "decision_rule_statement": flat["decision_rule_statement"],
        },
        "sha256_fingerprints": {
            "certificate_id": flat["certificate_id"],
            "certificate_sha256": flat["certificate_sha256"],
            "pack_id": flat["pack_id"],
            "pack_manifest_sha256": flat["pack_manifest_sha256"],
            "run_id_or_item_set_sha256": flat["run_id_or_item_set_sha256"],
            "record_or_pack_sha256": flat["record_or_pack_sha256"],
        },
        "validity_and_notices": {
            "validity_model": flat["validity_model"],
            "accreditation_status": flat["accreditation_status"],
            "non_accreditation_notice": flat["non_accreditation_notice"],
            "reproduction_notice": flat["reproduction_notice"],
            "non_claims": flat["non_claims"],
        },
    }

    template_sections: dict[str, dict[str, Any]] = {
        "general": {
            "intended_use": "Customer technical record of an AIM measurement result and its stated limitations.",
            "customer_owned_fields": [
                "deployment_context_and_intended_purpose",
                "human_oversight_and_governance_controls",
                "domain_specific_validity_evidence",
            ],
        },
        "eu_ai_act_art15": {
            "intended_use": (
                "Measurement evidence that a customer may include in its own EU AI Act Article 15 "
                "accuracy and robustness technical documentation."
            ),
            "mapped_article_15_topics": {
                "accuracy_metrics_and_uncertainty": common_evidence["measurement_result"],
                "stated_limitations_and_unmeasured_components": common_evidence["uncertainty_and_limitations"],
                "reproducibility_and_sha256_record": common_evidence["sha256_fingerprints"],
            },
            "customer_owned_fields": [
                "eu_ai_act_risk_classification",
                "cybersecurity_and_resilience_controls",
                "post_market_monitoring_plan",
                "conformity_assessment_and_legal_sign_off",
            ],
        },
        "auditor_evidence": {
            "intended_use": (
                "Measurement evidence that a customer may provide to an external auditor. "
                "AIM is not a bias audit under New York City Local Law 144 and does not calculate impact ratios."
            ),
            "customer_owned_fields": [
                "selection_rates_and_impact_ratios",
                "protected_group_disaggregation",
                "independent_auditor_attestation",
            ],
        },
        "insurer_questionnaire": {
            "intended_use": (
                "Measurement evidence and stated limitations that a customer may attach to an insurer questionnaire."
            ),
            "customer_owned_fields": [
                "production_incident_history",
                "model_change_management_policy",
                "downstream_harm_mitigation_controls",
            ],
        },
    }

    return {
        "schema": EVIDENCE_PACK_SCHEMA,
        "template": template,
        "draft_template_status": DRAFT_TEMPLATE_STATUS,
        "export_notice": EXPORT_NOTICE,
        "evidence": common_evidence,
        "template_mapping": template_sections[template],
        "missing_evidence_fields": flat["missing_evidence_fields"],
    }


def write_export(path: str | Path, content: str) -> None:
    Path(path).write_text(content, encoding="utf-8")
