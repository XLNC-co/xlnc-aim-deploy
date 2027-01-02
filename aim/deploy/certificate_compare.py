# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Before-and-after model change comparison (as-found / as-left) for XLNC AIM certificates.

Implements:
1. Paired text-resampled bootstrap difference with ICC-aware cluster SE
   (resampling items within each source so all judges of a resampled item move together).
2. As-found / as-left certificate linkage connecting a new certificate to a previous
   certificate under the same calibration pack and caller-named level, optionally
   integrating aim.deploy.same_panel_compare results and paired bootstrap results.

Offline only. Uses only the Python standard library and numpy.
"""
from __future__ import annotations

import datetime as _dt
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import numpy as np

from aim.deploy import certificate as CERT
from aim.deploy import certificate_multi as MULTI

SCHEMA = "xlnc.aim.certificate_as_found_as_left.v1"
PAIRED_BOOTSTRAP_SCHEMA = "xlnc.aim.paired_bootstrap_comparison.v1"

NO_CHANGE_CAVEAT = (
    "'No change detected' is not evidence of no change. A paired result near 0 "
    "also cannot separate a stable source artifact from a stable linking or baseline artifact."
)


def _one_way_icc(groups: Sequence[Sequence[float]]) -> Optional[float]:
    """Compute one-way random-effects ICC(1) across multi-judge item clusters."""
    valid = [g for g in groups if len(g) >= 2]
    if len(valid) < 2:
        return None
    k_groups = len(valid)
    ns = np.array([len(g) for g in valid], dtype=float)
    n_total = float(np.sum(ns))
    all_vals = np.concatenate([np.asarray(g, dtype=float) for g in valid])
    grand_mean = float(np.mean(all_vals))
    ss_between = float(sum(len(g) * (float(np.mean(g)) - grand_mean) ** 2 for g in valid))
    ss_within = float(sum(float(np.sum((np.asarray(g, dtype=float) - float(np.mean(g))) ** 2)) for g in valid))
    df_between = k_groups - 1
    df_within = n_total - k_groups
    if df_between <= 0 or df_within <= 0:
        return None
    ms_between = ss_between / df_between
    ms_within = ss_within / df_within
    n0 = (n_total - float(np.sum(ns ** 2)) / n_total) / df_between
    if n0 <= 0:
        return None
    denom = ms_between + (n0 - 1.0) * ms_within
    if denom <= 0:
        return 0.0
    return float((ms_between - ms_within) / denom)


def _bootstrap_source(
    item_arrays: Sequence[np.ndarray],
    *,
    n_bootstrap: int,
    rng: np.random.Generator,
    alpha: float,
) -> dict[str, Any]:
    n_items = len(item_arrays)
    item_sums = np.array([float(np.sum(arr)) for arr in item_arrays], dtype=float)
    item_counts = np.array([len(arr) for arr in item_arrays], dtype=float)
    item_means = item_sums / item_counts
    pooled_mean = float(np.sum(item_sums) / np.sum(item_counts))

    if n_items >= 2:
        se_cluster: Optional[float] = float(np.std(item_means, ddof=1) / math.sqrt(n_items))
    else:
        se_cluster = None

    icc = _one_way_icc([arr.tolist() for arr in item_arrays])

    if n_items >= 2 and n_bootstrap > 0:
        idx = rng.integers(0, n_items, size=(n_bootstrap, n_items))
        boot_sums = np.sum(item_sums[idx], axis=1)
        boot_counts = np.sum(item_counts[idx], axis=1)
        boot_means = boot_sums / boot_counts
        lo = float(np.quantile(boot_means, alpha / 2.0))
        hi = float(np.quantile(boot_means, 1.0 - alpha / 2.0))
        excludes_zero = bool(lo > 0.0 or hi < 0.0)
        ci95: Optional[list[float]] = [lo, hi]
    else:
        ci95 = None
        excludes_zero = False

    return {
        "n_items": n_items,
        "n_paired_reads": int(np.sum(item_counts)),
        "estimate": pooled_mean,
        "se_item_cluster": se_cluster,
        "icc_within_item": icc,
        "ci95": ci95,
        "excludes_zero": excludes_zero,
        "classification": "CHANGE_DETECTED" if excludes_zero else "NO_CHANGE_DETECTED",
    }


def compare_paired_reads(
    before_reads: Sequence[Mapping[str, Any]],
    after_reads: Sequence[Mapping[str, Any]],
    *,
    n_bootstrap: int = 2000,
    seed: int = 0,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Compare paired before/after reads using text-resampled bootstrap within source.

    Each read mapping must contain:
      - item_id (str)
      - judge_id (str)
      - score (finite number)
      - source (optional str, default 'default')

    Pairs are matched on (source, item_id, judge_id). During bootstrap, items are
    resampled with replacement within each source so all judges of a resampled
    item move together.
    """
    if not (0.0 < alpha < 1.0):
        raise CERT.CertificateError(f"alpha must be in (0, 1), got {alpha!r}")
    if n_bootstrap < 0:
        raise CERT.CertificateError(f"n_bootstrap must be >= 0, got {n_bootstrap!r}")

    def _index(reads: Sequence[Mapping[str, Any]], label: str) -> dict[tuple[str, str, str], float]:
        out: dict[tuple[str, str, str], float] = {}
        for i, row in enumerate(reads):
            if not isinstance(row, Mapping):
                raise CERT.CertificateError(f"{label}[{i}] must be a mapping")
            item_id = row.get("item_id")
            judge_id = row.get("judge_id")
            score = row.get("score")
            source = str(row.get("source") or "default")
            if not isinstance(item_id, str) or not item_id:
                raise CERT.CertificateError(f"{label}[{i}].item_id must be a non-empty string")
            if not isinstance(judge_id, str) or not judge_id:
                raise CERT.CertificateError(f"{label}[{i}].judge_id must be a non-empty string")
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(float(score)):
                raise CERT.CertificateError(f"{label}[{i}].score must be a finite number")
            key = (source, item_id, judge_id)
            if key in out:
                raise CERT.CertificateError(f"Duplicate {label} read for key {key!r}")
            out[key] = float(score)
        return out

    idx_before = _index(before_reads, "before_reads")
    idx_after = _index(after_reads, "after_reads")
    common_keys = sorted(set(idx_before.keys()) & set(idx_after.keys()))
    if not common_keys:
        raise CERT.CertificateError("No matched (source, item_id, judge_id) pairs between before and after reads")

    by_source_item: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    judges: set[str] = set()
    for src, item_id, judge_id in common_keys:
        delta = idx_after[(src, item_id, judge_id)] - idx_before[(src, item_id, judge_id)]
        by_source_item[src][item_id].append(delta)
        judges.add(judge_id)

    rng = np.random.default_rng(seed)
    per_source: dict[str, dict[str, Any]] = {}
    all_item_arrays: list[np.ndarray] = []

    for src in sorted(by_source_item.keys()):
        items_sorted = [
            np.asarray(by_source_item[src][iid], dtype=float)
            for iid in sorted(by_source_item[src].keys())
        ]
        per_source[src] = _bootstrap_source(items_sorted, n_bootstrap=n_bootstrap, rng=rng, alpha=alpha)
        all_item_arrays.extend(items_sorted)

    # Pooled bootstrap: resample items within each source, then pool all deltas
    n_total_items = len(all_item_arrays)
    all_item_sums = np.array([float(np.sum(a)) for a in all_item_arrays], dtype=float)
    all_item_counts = np.array([len(a) for a in all_item_arrays], dtype=float)
    pooled_est = float(np.sum(all_item_sums) / np.sum(all_item_counts))
    pooled_se_cluster: Optional[float] = (
        float(np.std(all_item_sums / all_item_counts, ddof=1) / math.sqrt(n_total_items))
        if n_total_items >= 2
        else None
    )
    pooled_icc = _one_way_icc([a.tolist() for a in all_item_arrays])

    if n_total_items >= 2 and n_bootstrap > 0:
        boot_num = np.zeros(n_bootstrap, dtype=float)
        boot_den = np.zeros(n_bootstrap, dtype=float)
        for src in sorted(by_source_item.keys()):
            src_arrs = [
                np.asarray(by_source_item[src][iid], dtype=float)
                for iid in sorted(by_source_item[src].keys())
            ]
            s_sums = np.array([float(np.sum(a)) for a in src_arrs], dtype=float)
            s_cnts = np.array([len(a) for a in src_arrs], dtype=float)
            s_n = len(src_arrs)
            s_idx = rng.integers(0, s_n, size=(n_bootstrap, s_n))
            boot_num += np.sum(s_sums[s_idx], axis=1)
            boot_den += np.sum(s_cnts[s_idx], axis=1)
        pooled_boot = boot_num / boot_den
        p_lo = float(np.quantile(pooled_boot, alpha / 2.0))
        p_hi = float(np.quantile(pooled_boot, 1.0 - alpha / 2.0))
        pooled_ci: Optional[list[float]] = [p_lo, p_hi]
        pooled_excl = bool(p_lo > 0.0 or p_hi < 0.0)
    else:
        pooled_ci = None
        pooled_excl = False

    return {
        "schema": PAIRED_BOOTSTRAP_SCHEMA,
        "bootstrap_method": "resample items within source; all judges of a resampled item move together",
        "n_bootstrap": n_bootstrap,
        "seed": seed,
        "alpha": alpha,
        "n_paired_reads": len(common_keys),
        "n_items": n_total_items,
        "n_judges": len(judges),
        "pooled": {
            "estimate": pooled_est,
            "se_item_cluster": pooled_se_cluster,
            "icc_within_item": pooled_icc,
            "ci95": pooled_ci,
            "excludes_zero": pooled_excl,
            "classification": "CHANGE_DETECTED" if pooled_excl else "NO_CHANGE_DETECTED",
        },
        "per_source": per_source,
        "caveat": NO_CHANGE_CAVEAT,
    }


def _cert_summary(cert: Mapping[str, Any], role: str) -> dict[str, Any]:
    if not isinstance(cert, Mapping):
        raise CERT.CertificateError(f"{role} certificate must be a JSON object")
    schema = cert.get("schema")
    if schema == CERT.SCHEMA:
        return {
            "schema": schema,
            "certificate_id": str(cert["certificate_id"]),
            "certificate_sha256": CERT.certificate_sha256(cert),
            "issued_at_utc": str(cert["issued_at_utc"]),
            "status_label": str(cert["status_label"]),
            "pack_id": CERT.public_pack_label(cert["pack"]["pack_id"], cert["pack"].get("calibration_created")),
            "pack_manifest_sha256": str(cert["pack"]["manifest_sha256"]),
            "level_named_by_caller": int(cert["measurement"]["level_named_by_caller"]),
            "location": float(cert["measurement"]["location"]),
            "se": float(cert["uncertainty"]["se"]),
            "units": str(cert["measurement"]["units"]),
            "record_ref_sha256": str(cert["run_record_ref"]["record_sha256"]),
        }
    if schema == MULTI.SCHEMA:
        return {
            "schema": schema,
            "certificate_id": str(cert["certificate_id"]),
            "certificate_sha256": MULTI.multi_certificate_sha256(cert),
            "issued_at_utc": str(cert["issued_at_utc"]),
            "status_label": str(cert["status_label"]),
            "pack_id": CERT.public_pack_label(cert["sha256_record"]["pack"]["pack_id"], cert["sha256_record"]["pack"].get("calibration_created")),
            "pack_manifest_sha256": str(cert["sha256_record"]["pack"]["manifest_sha256"]),
            "level_named_by_caller": int(cert["measurement"]["level_named_by_caller"]),
            "location": float(cert["measurement"]["mean_location"]),
            "se": float(cert["uncertainty"]["se"]),
            "units": str(cert["measurement"]["units"]),
            "record_ref_sha256": str(cert["sha256_record"]["item_set_sha256"]),
        }
    raise CERT.CertificateError(f"Unsupported {role} certificate schema: {schema!r}")


def build_as_found_as_left_record(
    as_found_certificate: Mapping[str, Any],
    as_left_certificate: Mapping[str, Any],
    *,
    same_panel_result: Optional[Mapping[str, Any]] = None,
    paired_bootstrap_result: Optional[Mapping[str, Any]] = None,
    change_description: Optional[str] = None,
    compared_at_utc: Optional[str] = None,
) -> dict[str, Any]:
    """Build an as-found / as-left comparison record linking two AIM certificates."""
    before = _cert_summary(as_found_certificate, "as_found")
    after = _cert_summary(as_left_certificate, "as_left")

    if before["pack_id"] != after["pack_id"] or before["pack_manifest_sha256"] != after["pack_manifest_sha256"]:
        raise CERT.CertificateError(
            f"Pack mismatch between as_found ({before['pack_id']}) and as_left ({after['pack_id']})"
        )
    if before["level_named_by_caller"] != after["level_named_by_caller"]:
        raise CERT.CertificateError(
            f"Level mismatch between as_found (L{before['level_named_by_caller']}) "
            f"and as_left (L{after['level_named_by_caller']})"
        )
    if before["units"] != after["units"]:
        raise CERT.CertificateError("Units mismatch between as_found and as_left certificates")

    delta_location = after["location"] - before["location"]
    ts = compared_at_utc or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if paired_bootstrap_result is not None:
        classification = str(paired_bootstrap_result["pooled"]["classification"])
        basis = "paired_bootstrap"
    elif same_panel_result is not None and isinstance(same_panel_result.get("ci95"), list):
        lo, hi = same_panel_result["ci95"]
        classification = "CHANGE_DETECTED" if (lo > 0.0 or hi < 0.0) else "NO_CHANGE_DETECTED"
        basis = "same_panel_compare"
    else:
        classification = "UNCLASSIFIED_NO_PAIRED_OR_SAME_PANEL_TEST"
        basis = "raw_location_difference_only"

    doc: dict[str, Any] = {
        "schema": SCHEMA,
        "compared_at_utc": ts,
        "pack_id": before["pack_id"],
        "pack_manifest_sha256": before["pack_manifest_sha256"],
        "level_named_by_caller": before["level_named_by_caller"],
        "units": before["units"],
        "change_description": change_description,
        "as_found": before,
        "as_left": after,
        "linkage": {
            "previous_certificate_id": before["certificate_id"],
            "previous_certificate_sha256": before["certificate_sha256"],
            "new_certificate_id": after["certificate_id"],
            "new_certificate_sha256": after["certificate_sha256"],
        },
        "delta_location": delta_location,
        "classification": classification,
        "classification_basis": basis,
        "same_panel_comparison": dict(same_panel_result) if same_panel_result is not None else None,
        "paired_bootstrap": dict(paired_bootstrap_result) if paired_bootstrap_result is not None else None,
        "caveat": NO_CHANGE_CAVEAT,
        "non_accreditation_notice": CERT.NON_ACCREDITATION_NOTICE,
    }
    CERT._check_no_expiry_keys(doc)
    return doc


def write_comparison(path: str | Path, doc: Mapping[str, Any]) -> None:
    Path(path).write_text(
        json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
