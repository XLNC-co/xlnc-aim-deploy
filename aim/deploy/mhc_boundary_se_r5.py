# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Loader for the sealed Cal-2027.01 r5 MHC boundary SE artifact.

The shipped file is data/mhc_boundary_se_r5_v1.json. This module reads local
files only. It makes no network call and writes nothing. Frozen Oct 25 cut
SEs stay in data/cut_se_cert_r2.json and are not replaced by this file.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Mapping, Optional

SCHEMA = "aim.deploy.mhc_boundary_se.v1"
ARTIFACT_ID = "mhc-boundary-se-r5-v1"
DEFAULT_RELATIVE = Path("data") / "mhc_boundary_se_r5_v1.json"
SHIPPED_SHA256 = "20c7317f8de7ab1343f275f60ce2447a1b9b1d7b846cd07f0f3c734a1b07cd9e"
CALIBRATION_PACK_ID = "cal_2027_01_b9offset_only_r5"
LINKED_FRAME_SHA256 = "775ed8c5f659817e7aab3bc87f0d578ea2cc1e6f29f0cf20f965c78109a6401f"
Z_99 = 2.5758293035489004
Z_99_TABLE = 2.576
BOUNDARY_KEYS = ("7|8", "8|9", "9|10", "10|11", "11|12", "12|13")
COVARIANCE_LEVELS = ("L8", "L9", "L10", "L11", "L12")
LEVEL_PRIMARY_BOUNDARY = {
    8: "8|9",
    9: "9|10",
    10: "10|11",
    11: "11|12",
    12: "12|13",
}
BOUNDARY_FIELDS = (
    "oct25_canonical_bayesian_boundary_logit",
    "se_cut_oct25_logit",
    "se_cut_r5_logit",
    "boot_se_logit",
    "panel_jackknife_se_logit",
)
COVARIANCE_FIELDS = (
    "primary_boundary",
    "se_theta_frame",
    "se_cut_r5_optA",
    "cov_theta_cut",
    "corr_theta_cut",
    "var_theta_minus_cut",
    "se_theta_minus_cut",
    "variance_cancellation_pct",
)
UPPER_TAIL_BOUNDARY = "12|13"
UPPER_TAIL_SE_CUT = 0.2147
UPPER_TAIL_BOOT_SE = 0.1893
UPPER_TAIL_PANEL_JACKKNIFE_SE = 0.1013
LABEL_R5 = "Cal-2027.01 r5"
LABEL_OCT25 = "Oct 25 frozen ruler"
UNSIGNED_NOTE = (
    "COMMUNITY / UNSIGNED. These boundary SE values are exploratory reporting "
    "aids and they are not a credential."
)

_PATH_OVERRIDE = None
_CACHE = None


class BoundarySeR5Error(ValueError):
    """The r5 boundary SE artifact is present but not a usable v1 document."""


def set_boundary_se_r5_path_override(path):
    """Test hook. Pass a path or None to restore the default lookup."""
    global _PATH_OVERRIDE, _CACHE
    _PATH_OVERRIDE = None if path is None else Path(path)
    _CACHE = None


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_boundary_se_r5_path(root: Optional[Path] = None) -> Path:
    if _PATH_OVERRIDE is not None:
        return Path(_PATH_OVERRIDE)
    base = repo_root() if root is None else Path(root)
    return base / DEFAULT_RELATIVE


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _as_float(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BoundarySeR5Error("%s must be a finite number." % field)
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise BoundarySeR5Error("%s must be a finite number." % field)
    return number


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _require_text(value, field):
    if not isinstance(value, str) or not value:
        raise BoundarySeR5Error("%s is missing." % field)
    return value


def _copy_mapping(row, fields, prefix):
    if not isinstance(row, Mapping):
        raise BoundarySeR5Error("%s is not an object." % prefix)
    out = {}
    for field in fields:
        if field not in row:
            raise BoundarySeR5Error("%s.%s is missing." % (prefix, field))
        if field == "primary_boundary":
            out[field] = _require_text(row.get(field), "%s.%s" % (prefix, field))
        else:
            out[field] = _as_float(row.get(field), "%s.%s" % (prefix, field))
    return out


def validate_boundary_se_r5(doc) -> dict:
    if not isinstance(doc, Mapping):
        raise BoundarySeR5Error("The r5 boundary SE artifact is not a JSON object.")
    if doc.get("schema") != SCHEMA:
        raise BoundarySeR5Error("The r5 boundary SE schema is not aim.deploy.mhc_boundary_se.v1.")
    if doc.get("artifact_id") != ARTIFACT_ID:
        raise BoundarySeR5Error("artifact_id must be mhc-boundary-se-r5-v1.")
    if doc.get("license") != "Apache-2.0":
        raise BoundarySeR5Error("license must be Apache-2.0.")
    if doc.get("calibration_pack_id") != CALIBRATION_PACK_ID:
        raise BoundarySeR5Error("calibration_pack_id must be cal_2027_01_b9offset_only_r5.")
    if doc.get("linked_frame_sha256") != LINKED_FRAME_SHA256:
        raise BoundarySeR5Error("linked_frame_sha256 does not match the Oct 25 frame.")
    boundaries_in = doc.get("boundaries")
    if not isinstance(boundaries_in, Mapping):
        raise BoundarySeR5Error("boundaries is missing.")
    if tuple(boundaries_in) != BOUNDARY_KEYS and set(boundaries_in) != set(BOUNDARY_KEYS):
        raise BoundarySeR5Error("boundaries must cover 7|8 through 12|13.")
    boundaries = {}
    for key in BOUNDARY_KEYS:
        if key not in boundaries_in:
            raise BoundarySeR5Error("boundaries.%s is missing." % key)
        row = dict(boundaries_in[key]) if isinstance(boundaries_in[key], Mapping) else None
        if row is None:
            raise BoundarySeR5Error("boundaries.%s is not an object." % key)
        cleaned = _copy_mapping(row, BOUNDARY_FIELDS, "boundaries.%s" % key)
        for extra in (
            "exploratory_r5_boundary_logit",
            "delta_cut_logit",
            "boot_variance_share_pct",
            "panel_variance_share_pct",
            "se_reduction_vs_oct25_pct",
        ):
            if extra in row:
                cleaned[extra] = _as_float(row.get(extra), "boundaries.%s.%s" % (key, extra))
        boundaries[key] = cleaned
    cov_in = doc.get("matched_panel_covariance")
    if not isinstance(cov_in, Mapping):
        raise BoundarySeR5Error("matched_panel_covariance is missing.")
    covariance = {}
    for level in COVARIANCE_LEVELS:
        if level not in cov_in:
            raise BoundarySeR5Error("matched_panel_covariance.%s is missing." % level)
        row = cov_in[level]
        cleaned = _copy_mapping(row, COVARIANCE_FIELDS, "matched_panel_covariance.%s" % level)
        cleaned["level"] = level
        expected_boundary = LEVEL_PRIMARY_BOUNDARY[int(level[1:])]
        if cleaned["primary_boundary"] != expected_boundary:
            raise BoundarySeR5Error(
                "matched_panel_covariance.%s.primary_boundary must be %s." % (level, expected_boundary)
            )
        covariance[level] = cleaned
    widths_in = doc.get("ci99_half_widths_z2576")
    if not isinstance(widths_in, Mapping):
        raise BoundarySeR5Error("ci99_half_widths_z2576 is missing.")
    widths = {}
    for pack_key in ("active_20task_pack", "passive_20text_portfolio"):
        rows = widths_in.get(pack_key)
        if not isinstance(rows, list) or len(rows) != 5:
            raise BoundarySeR5Error("ci99_half_widths_z2576.%s must contain L8 through L12." % pack_key)
        cleaned_rows = []
        for index, raw in enumerate(rows):
            if not isinstance(raw, Mapping):
                raise BoundarySeR5Error("ci99_half_widths_z2576.%s[%d] is not an object." % (pack_key, index))
            level = _require_text(raw.get("level"), "ci99_half_widths_z2576.%s[%d].level" % (pack_key, index))
            if level != COVARIANCE_LEVELS[index]:
                raise BoundarySeR5Error(
                    "ci99_half_widths_z2576.%s[%d].level must be %s." % (pack_key, index, COVARIANCE_LEVELS[index])
                )
            cleaned_rows.append({
                "level": level,
                "primary_boundary": _require_text(
                    raw.get("primary_boundary"),
                    "ci99_half_widths_z2576.%s[%d].primary_boundary" % (pack_key, index),
                ),
                "stage_width": _as_float(raw.get("stage_width"), "stage_width"),
                "half_stage_width": _as_float(raw.get("half_stage_width"), "half_stage_width"),
                "stage_i_oct25_ci99_hw": _as_float(raw.get("stage_i_oct25_ci99_hw"), "stage_i_oct25_ci99_hw"),
                "stage_ii_pre_optA_ci99_hw": _as_float(raw.get("stage_ii_pre_optA_ci99_hw"), "stage_ii_pre_optA_ci99_hw"),
                "stage_ii_post_optA_ci99_hw": _as_float(raw.get("stage_ii_post_optA_ci99_hw"), "stage_ii_post_optA_ci99_hw"),
                "stage_iii_pre_optA_ci99_hw": _as_float(raw.get("stage_iii_pre_optA_ci99_hw"), "stage_iii_pre_optA_ci99_hw"),
                "stage_iii_post_optA_ci99_hw": _as_float(raw.get("stage_iii_post_optA_ci99_hw"), "stage_iii_post_optA_ci99_hw"),
                "stage_iii_post_optA_cons_ci99_hw": _as_float(
                    raw.get("stage_iii_post_optA_cons_ci99_hw"), "stage_iii_post_optA_cons_ci99_hw"
                ),
                "reduction_post_vs_oct25_pct": _as_float(
                    raw.get("reduction_post_vs_oct25_pct"), "reduction_post_vs_oct25_pct"
                ),
                "clears_half_stage_99pct": bool(raw.get("clears_half_stage_99pct")),
            })
        widths[pack_key] = cleaned_rows
    disclosure = _require_text(doc.get("disclosure"), "disclosure")
    upper = boundaries[UPPER_TAIL_BOUNDARY]
    if upper["se_cut_r5_logit"] != UPPER_TAIL_SE_CUT:
        raise BoundarySeR5Error("boundaries.12|13.se_cut_r5_logit must be 0.2147.")
    if upper["boot_se_logit"] != UPPER_TAIL_BOOT_SE:
        raise BoundarySeR5Error("boundaries.12|13.boot_se_logit must be 0.1893.")
    if upper["panel_jackknife_se_logit"] != UPPER_TAIL_PANEL_JACKKNIFE_SE:
        raise BoundarySeR5Error("boundaries.12|13.panel_jackknife_se_logit must be 0.1013.")
    summary = doc.get("calibration_summary") if isinstance(doc.get("calibration_summary"), Mapping) else {}
    return {
        "schema": SCHEMA,
        "artifact_id": ARTIFACT_ID,
        "license": "Apache-2.0",
        "scale": doc.get("scale") if isinstance(doc.get("scale"), str) else "mhc",
        "calibration_pack_id": CALIBRATION_PACK_ID,
        "linked_frame_sha256": LINKED_FRAME_SHA256,
        "status": doc.get("status") if isinstance(doc.get("status"), str) else None,
        "contains_anchor_text": bool(doc.get("contains_anchor_text")),
        "contains_per_text_values": bool(doc.get("contains_per_text_values")),
        "origin_scale_convention": dict(doc.get("origin_scale_convention") or {}),
        "calibration_summary": dict(summary),
        "boundaries": boundaries,
        "matched_panel_covariance": covariance,
        "ci99_half_widths_z2576": widths,
        "disclosure": disclosure,
        "sha256": None,
    }


def load_boundary_se_r5(path=None, *, root=None, required=True, check_sha256=True):
    """Load and validate the r5 boundary SE artifact. SHA256 is checked on the shipped file."""
    global _CACHE
    use_cache = path is None and root is None and _PATH_OVERRIDE is None and check_sha256
    if use_cache and _CACHE is not None:
        return _CACHE
    target = Path(path) if path is not None else default_boundary_se_r5_path(root)
    if not target.is_file():
        if required:
            raise BoundarySeR5Error("The r5 boundary SE artifact file is missing.")
        return None
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    shipped = path is None and _PATH_OVERRIDE is None
    if check_sha256 and digest != SHIPPED_SHA256:
        if shipped or path is not None or _PATH_OVERRIDE is not None:
            raise BoundarySeR5Error("The r5 boundary SE artifact sha256 does not match.")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BoundarySeR5Error("The r5 boundary SE artifact file could not be read.") from exc
    pack = validate_boundary_se_r5(doc)
    pack["sha256"] = digest
    pack["path"] = str(target)
    if use_cache:
        _CACHE = pack
    return pack


def boundaries(artifact=None) -> dict:
    pack = artifact if artifact is not None else load_boundary_se_r5()
    return dict(pack["boundaries"])


def matched_panel_covariance(artifact=None) -> dict:
    pack = artifact if artifact is not None else load_boundary_se_r5()
    return dict(pack["matched_panel_covariance"])


def ci99_half_widths_z2576(artifact=None) -> dict:
    pack = artifact if artifact is not None else load_boundary_se_r5()
    widths = pack["ci99_half_widths_z2576"]
    return {
        "active_20task_pack": list(widths["active_20task_pack"]),
        "passive_20text_portfolio": list(widths["passive_20text_portfolio"]),
    }


def disclosure(artifact=None) -> str:
    pack = artifact if artifact is not None else load_boundary_se_r5()
    return pack["disclosure"]


def upper_tail_disclosure_12_13(artifact=None) -> dict:
    """Transparent upper-tail disclosure for boundary 12|13."""
    pack = artifact if artifact is not None else load_boundary_se_r5()
    row = pack["boundaries"][UPPER_TAIL_BOUNDARY]
    summary = pack.get("calibration_summary") or {}
    n_upper = summary.get("n_upper_tail_anchor_texts")
    n_total = summary.get("n_anchor_texts_total")
    note = (
        "Boundary 12|13 Cal-2027.01 r5 se_cut = 0.2147 (boot_se = 0.1893, "
        "panel_jackknife_se = 0.1013). The upper-tail SE stays larger than the "
        "other r5 cuts because only %s of %s staying-panel anchors sit in the "
        "upper tail. Frozen Oct 25 se_cut for 12|13 remains 0.2831. This is "
        "exploratory reporting and it is not a credential."
        % (n_upper if n_upper is not None else 60, n_total if n_total is not None else 294)
    )
    return {
        "boundary": UPPER_TAIL_BOUNDARY,
        "se_cut": float(row["se_cut_r5_logit"]),
        "boot_se": float(row["boot_se_logit"]),
        "panel_jackknife_se": float(row["panel_jackknife_se_logit"]),
        "se_cut_oct25": float(row["se_cut_oct25_logit"]),
        "n_upper_tail_anchor_texts": n_upper,
        "n_anchor_texts_total": n_total,
        "note": note,
        "label": LABEL_R5,
        "oct25_label": LABEL_OCT25,
        "unsigned_note": UNSIGNED_NOTE,
    }


def _level_key(level) -> Optional[str]:
    if isinstance(level, str) and level[:1] in ("L", "l") and level[1:].isdigit():
        level = int(level[1:])
    if isinstance(level, bool) or not isinstance(level, int):
        try:
            level = int(level)
        except (TypeError, ValueError):
            return None
    if level in LEVEL_PRIMARY_BOUNDARY:
        return "L%d" % level
    return None


def covariance_for_boundary(boundary, artifact=None) -> Optional[dict]:
    pack = artifact if artifact is not None else load_boundary_se_r5()
    for row in pack["matched_panel_covariance"].values():
        if row.get("primary_boundary") == boundary:
            return dict(row)
    return None


def nearest_boundary_key(theta, artifact=None) -> Optional[str]:
    if not _finite_number(theta):
        return None
    pack = artifact if artifact is not None else load_boundary_se_r5()
    best = None
    best_dist = None
    value = float(theta)
    for key in BOUNDARY_KEYS:
        cut = pack["boundaries"][key]["oct25_canonical_bayesian_boundary_logit"]
        dist = abs(value - float(cut))
        if best is None or dist < best_dist:
            best = key
            best_dist = dist
    return best


def resolve_boundary_key(*, boundary=None, level=None, theta=None, artifact=None) -> Optional[str]:
    if isinstance(boundary, str) and boundary in BOUNDARY_KEYS:
        return boundary
    level_key = _level_key(level)
    if level_key is not None:
        return LEVEL_PRIMARY_BOUNDARY[int(level_key[1:])]
    return nearest_boundary_key(theta, artifact=artifact)


def oct25_combined_se(se_theta, se_cut_oct25) -> Optional[float]:
    if not _finite_number(se_theta) or not _finite_number(se_cut_oct25):
        return None
    return math.sqrt(float(se_theta) ** 2 + float(se_cut_oct25) ** 2)


def r5_matched_panel_combined_se(se_theta, se_cut_r5, cov_theta_cut=0.0, *, var_theta_minus_cut=None,
                                 se_theta_frame=None) -> Optional[float]:
    """Covariance-adjusted SE(theta - cut). Variance is floored at 0."""
    if not _finite_number(se_theta) or not _finite_number(se_cut_r5):
        return None
    se_t = float(se_theta)
    se_c = float(se_cut_r5)
    if (
        var_theta_minus_cut is not None
        and _finite_number(var_theta_minus_cut)
        and _finite_number(se_theta_frame)
        and abs(se_t - float(se_theta_frame)) <= 1e-12
    ):
        var = float(var_theta_minus_cut)
    else:
        cov = float(cov_theta_cut) if _finite_number(cov_theta_cut) else 0.0
        var = se_t ** 2 + se_c ** 2 - 2.0 * cov
    return math.sqrt(max(0.0, var))


def ci99_half_width(se, z=Z_99) -> Optional[float]:
    if not _finite_number(se) or not _finite_number(z):
        return None
    return float(z) * float(se)


def ci99_pair(center, se, z=Z_99):
    hw = ci99_half_width(se, z=z)
    if hw is None or not _finite_number(center):
        return None
    mid = float(center)
    return (mid - hw, mid + hw)


def combined_boundary_report(se_theta, *, boundary=None, level=None, theta=None, artifact=None,
                             z=Z_99) -> dict:
    """Oct 25 frozen and Cal-2027.01 r5 matched-panel combined SE and 99% CI."""
    pack = artifact if artifact is not None else load_boundary_se_r5()
    key = resolve_boundary_key(boundary=boundary, level=level, theta=theta, artifact=pack)
    if key is None:
        raise BoundarySeR5Error("A boundary, level, or theta is required.")
    row = pack["boundaries"][key]
    cov_row = covariance_for_boundary(key, artifact=pack)
    se_cut_oct25 = float(row["se_cut_oct25_logit"])
    se_cut_r5 = float(row["se_cut_r5_logit"])
    se_oct25 = oct25_combined_se(se_theta, se_cut_oct25)
    cov = float(cov_row["cov_theta_cut"]) if cov_row else 0.0
    se_r5 = r5_matched_panel_combined_se(
        se_theta,
        se_cut_r5,
        cov,
        var_theta_minus_cut=(cov_row or {}).get("var_theta_minus_cut"),
        se_theta_frame=(cov_row or {}).get("se_theta_frame"),
    )
    cut = float(row["oct25_canonical_bayesian_boundary_logit"])
    theta_minus_cut = None
    if _finite_number(theta):
        theta_minus_cut = float(theta) - cut
    report = {
        "artifact_id": pack["artifact_id"],
        "sha256": pack.get("sha256"),
        "label_r5": LABEL_R5,
        "label_oct25": LABEL_OCT25,
        "boundary": key,
        "level": ("L%d" % int(_level_key(level)[1:])) if _level_key(level) else None,
        "cut_oct25": cut,
        "se_theta": float(se_theta) if _finite_number(se_theta) else None,
        "se_cut_oct25": se_cut_oct25,
        "se_cut_r5": se_cut_r5,
        "boot_se_r5": float(row["boot_se_logit"]),
        "panel_jackknife_se_r5": float(row["panel_jackknife_se_logit"]),
        "cov_theta_cut": cov if cov_row else None,
        "corr_theta_cut": float(cov_row["corr_theta_cut"]) if cov_row else None,
        "variance_cancellation_pct": float(cov_row["variance_cancellation_pct"]) if cov_row else None,
        "se_combined_oct25": se_oct25,
        "se_combined_r5": se_r5,
        "ci99_half_width_oct25": ci99_half_width(se_oct25, z=z),
        "ci99_half_width_r5": ci99_half_width(se_r5, z=z),
        "ci99_half_width_r5_z2576": ci99_half_width(se_r5, z=Z_99_TABLE),
        "z_99": float(z),
        "theta_minus_cut": theta_minus_cut,
        "ci_99_theta_oct25": ci99_pair(theta, se_oct25, z=z) if _finite_number(theta) else None,
        "ci_99_theta_r5": ci99_pair(theta, se_r5, z=z) if _finite_number(theta) else None,
        "ci_99_theta_minus_cut_oct25": ci99_pair(theta_minus_cut, se_oct25, z=z) if theta_minus_cut is not None else None,
        "ci_99_theta_minus_cut_r5": ci99_pair(theta_minus_cut, se_r5, z=z) if theta_minus_cut is not None else None,
        "matched_panel": cov_row is not None,
        "disclosure": pack["disclosure"],
        "unsigned_note": UNSIGNED_NOTE,
        "upper_tail_disclosure": upper_tail_disclosure_12_13(pack) if key == UPPER_TAIL_BOUNDARY else None,
    }
    if key == UPPER_TAIL_BOUNDARY:
        report["upper_tail_disclosure"] = upper_tail_disclosure_12_13(pack)
    return report


def attach_boundary_se_r5(doc, *, se_theta=None, theta=None, level=None, boundary=None) -> dict:
    """Add r5 matched-panel fields without changing existing Oct 25 score keys."""
    out = dict(doc) if isinstance(doc, Mapping) else {}
    se_value = se_theta
    if se_value is None:
        se_value = out.get("se_target") if out.get("se_target") is not None else out.get("se")
    theta_value = theta
    if theta_value is None:
        theta_value = out.get("location") if out.get("location") is not None else out.get("theta_hat")
    try:
        pack = load_boundary_se_r5()
        report = combined_boundary_report(
            se_value, boundary=boundary, level=level, theta=theta_value, artifact=pack,
        )
    except BoundarySeR5Error:
        out["boundary_se_r5"] = {
            "available": False,
            "reason": "The r5 boundary SE artifact could not be loaded.",
            "unsigned_note": UNSIGNED_NOTE,
        }
        return out
    out["boundary_se_r5"] = report
    out["se_combined_oct25"] = report["se_combined_oct25"]
    out["se_combined_r5"] = report["se_combined_r5"]
    out["ci_99_combined_oct25"] = report["ci_99_theta_oct25"]
    out["ci_99_combined_r5"] = report["ci_99_theta_r5"]
    out["upper_tail_disclosure_12_13"] = upper_tail_disclosure_12_13(pack)
    cap = out.get("capability")
    if isinstance(cap, Mapping):
        cap_out = dict(cap)
        cap_out["boundary_se_r5"] = {
            "se_combined_oct25": report["se_combined_oct25"],
            "se_combined_r5": report["se_combined_r5"],
            "ci99_half_width_oct25": report["ci99_half_width_oct25"],
            "ci99_half_width_r5": report["ci99_half_width_r5"],
            "boundary": report["boundary"],
            "label_r5": LABEL_R5,
            "label_oct25": LABEL_OCT25,
            "unsigned_note": UNSIGNED_NOTE,
        }
        if report.get("upper_tail_disclosure"):
            cap_out["boundary_se_r5"]["upper_tail_disclosure"] = report["upper_tail_disclosure"]
        out["capability"] = cap_out
    return out


def se_cut_summary(artifact=None) -> dict:
    pack = artifact if artifact is not None else load_boundary_se_r5()
    rows = {}
    for key in BOUNDARY_KEYS:
        row = pack["boundaries"][key]
        rows[key] = {
            "se_cut_oct25": row["se_cut_oct25_logit"],
            "se_cut_r5": row["se_cut_r5_logit"],
            "boot_se": row["boot_se_logit"],
            "panel_jackknife_se": row["panel_jackknife_se_logit"],
            "oct25_canonical_bayesian_boundary_logit": row["oct25_canonical_bayesian_boundary_logit"],
        }
    return rows


def public_config_view(artifact=None) -> dict:
    pack = artifact if artifact is not None else load_boundary_se_r5()
    return {
        "present": True,
        "artifact_id": pack["artifact_id"],
        "schema": pack["schema"],
        "sha256": pack.get("sha256") or SHIPPED_SHA256,
        "license": pack["license"],
        "calibration_pack_id": pack["calibration_pack_id"],
        "status": pack.get("status"),
        "label_r5": LABEL_R5,
        "label_oct25": LABEL_OCT25,
        "se_cut": se_cut_summary(pack),
        "matched_panel_covariance": pack["matched_panel_covariance"],
        "ci99_half_widths_z2576": pack["ci99_half_widths_z2576"],
        "disclosure": pack["disclosure"],
        "upper_tail_disclosure_12_13": upper_tail_disclosure_12_13(pack),
        "unsigned_note": UNSIGNED_NOTE,
    }
