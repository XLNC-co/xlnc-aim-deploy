# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Loader for the sealed Phase 1 Passive Narrow-Band MHC pack v1.1.

The shipped file is data/mhc_passive_narrowband_v1.1.json. This module reads
local files only. It makes no network call and writes nothing. The existing
8-item passive bank stays in data/mhc_canonical_items_v1.json and is not
replaced by this file.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping, Optional

SCHEMA = "xlnc.mhc.passive_narrowband_items.v1.1"
VERSION = "1.1"
SCALE_ID = "MHC"
DEFAULT_RELATIVE = Path("data") / "mhc_passive_narrowband_v1.1.json"
SHIPPED_SHA256 = "1d4afbdf9ab90b16a3934f73df73f46b457a437162b8e7cb1ab268068bc2b675"
LICENSE = "Apache-2.0"
CALIBRATION_STATUS = "calibrated_phase1_lean_venice_4judge"
EXPECTED_ITEM_COUNT = 11
EXPECTED_NARROW_BAND = 8
EXPECTED_ANCHORS = 3
EXPECTED_K_EFF_ADMITTED = 6.883
EXPECTED_K_EFF_CAT_3 = 2.68
EXPECTED_K_EFF_CAT_4 = 3.392
PHASE_B_BASELINE_FIELDS = (
    "phase_b_baseline_delta_i",
    "phase_b_baseline_se_delta_i",
    "phase_b_baseline_infit_mnsq",
    "phase_b_baseline_outfit_mnsq",
    "phase_b_baseline_discrimination_r",
)
ANCHOR_IDS = ("MHC-L08-D3", "MHC-L10-D2", "MHC-L12-D1")
OVERFIT_ANCHOR_IDS = ("MHC-L08-D3", "MHC-L12-D1")
UNSIGNED_NOTE = (
    "COMMUNITY / UNSIGNED. This Phase 1 Passive Narrow-Band MHC pack is an "
    "exploratory instrument shipped beside the 8-item bank. It is not a credential."
)

_PATH_OVERRIDE = None
_CACHE = None


class PassiveNarrowbandError(ValueError):
    """The passive narrow-band pack is present but not a usable v1.1 document."""


def set_passive_narrowband_path_override(path):
    """Test hook. Pass a path or None to restore the default lookup."""
    global _PATH_OVERRIDE, _CACHE
    _PATH_OVERRIDE = None if path is None else Path(path)
    _CACHE = None


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_passive_narrowband_path(root: Optional[Path] = None) -> Path:
    if _PATH_OVERRIDE is not None:
        return Path(_PATH_OVERRIDE)
    base = repo_root() if root is None else Path(root)
    return base / DEFAULT_RELATIVE


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _as_float(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PassiveNarrowbandError("%s must be a finite number." % field)
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise PassiveNarrowbandError("%s must be a finite number." % field)
    return number


def _as_int(value, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise PassiveNarrowbandError("%s must be an integer." % field)
    return int(value)


def _require_text(value, field):
    if not isinstance(value, str) or not value:
        raise PassiveNarrowbandError("%s is missing." % field)
    return value


def _copy_mapping(value, field):
    if not isinstance(value, Mapping):
        raise PassiveNarrowbandError("%s is not an object." % field)
    return dict(value)


def validate_passive_narrowband(doc) -> dict:
    if not isinstance(doc, Mapping):
        raise PassiveNarrowbandError("The passive narrow-band pack is not a JSON object.")
    if doc.get("schema") != SCHEMA:
        raise PassiveNarrowbandError(
            "The passive narrow-band schema is not xlnc.mhc.passive_narrowband_items.v1.1."
        )
    if doc.get("version") != VERSION:
        raise PassiveNarrowbandError("version must be 1.1.")
    if doc.get("scale_id") != SCALE_ID:
        raise PassiveNarrowbandError("scale_id must be MHC.")
    if doc.get("license") != LICENSE:
        raise PassiveNarrowbandError("license must be Apache-2.0.")
    if doc.get("calibration_status") != CALIBRATION_STATUS:
        raise PassiveNarrowbandError(
            "calibration_status must be calibrated_phase1_lean_venice_4judge."
        )
    counts_in = _copy_mapping(doc.get("admitted_counts"), "admitted_counts")
    admitted_counts = {
        "narrow_band": _as_int(counts_in.get("narrow_band"), "admitted_counts.narrow_band"),
        "universal_equating_anchors": _as_int(
            counts_in.get("universal_equating_anchors"),
            "admitted_counts.universal_equating_anchors",
        ),
        "total": _as_int(counts_in.get("total"), "admitted_counts.total"),
        "by_boundary": _copy_mapping(counts_in.get("by_boundary"), "admitted_counts.by_boundary"),
    }
    if admitted_counts["narrow_band"] != EXPECTED_NARROW_BAND:
        raise PassiveNarrowbandError("admitted_counts.narrow_band must be 8.")
    if admitted_counts["universal_equating_anchors"] != EXPECTED_ANCHORS:
        raise PassiveNarrowbandError("admitted_counts.universal_equating_anchors must be 3.")
    if admitted_counts["total"] != EXPECTED_ITEM_COUNT:
        raise PassiveNarrowbandError("admitted_counts.total must be 11.")
    items_in = doc.get("items")
    if not isinstance(items_in, list) or len(items_in) != EXPECTED_ITEM_COUNT:
        raise PassiveNarrowbandError("items must contain 11 entries.")
    items = []
    seen = set()
    for index, raw in enumerate(items_in):
        if not isinstance(raw, Mapping):
            raise PassiveNarrowbandError("items[%d] is not an object." % index)
        item = dict(raw)
        item_id = _require_text(item.get("item_id"), "items[%d].item_id" % index)
        if item_id in seen:
            raise PassiveNarrowbandError("items[%d].item_id is duplicated." % index)
        seen.add(item_id)
        _require_text(item.get("item_role"), "items[%d].item_role" % index)
        items.append(item)
    routing = _copy_mapping(doc.get("cat_routing_policy"), "cat_routing_policy")
    _require_text(routing.get("coarse_locator_item_id"), "cat_routing_policy.coarse_locator_item_id")
    anchors = routing.get("universal_equating_anchors")
    if list(anchors or []) != list(ANCHOR_IDS):
        raise PassiveNarrowbandError(
            "cat_routing_policy.universal_equating_anchors must list the three equating anchors."
        )
    convention = _copy_mapping(doc.get("fit_value_convention"), "fit_value_convention")
    baseline_fields = convention.get("phase_b_baseline_fields")
    if list(baseline_fields or []) != list(PHASE_B_BASELINE_FIELDS):
        raise PassiveNarrowbandError(
            "fit_value_convention.phase_b_baseline_fields must keep the Phase B baseline names."
        )
    _require_text(convention.get("phase_b_baseline_source"), "fit_value_convention.phase_b_baseline_source")
    admission_note = _require_text(
        convention.get("anchor_admission_note"),
        "fit_value_convention.anchor_admission_note",
    )
    if "Guttman-like overfit" not in admission_note:
        raise PassiveNarrowbandError(
            "fit_value_convention.anchor_admission_note must keep the anchor overfit disclosure."
        )
    by_id = {item["item_id"]: item for item in items}
    for item_id in OVERFIT_ANCHOR_IDS:
        row = by_id.get(item_id)
        if row is None:
            raise PassiveNarrowbandError("%s is missing from items." % item_id)
        for field in PHASE_B_BASELINE_FIELDS:
            if field not in row:
                raise PassiveNarrowbandError("%s.%s is missing." % (item_id, field))
            _as_float(row.get(field), "%s.%s" % (item_id, field))
        disclosure = _require_text(row.get("fit_disclosure"), "%s.fit_disclosure" % item_id)
        if "Guttman-like overfit" not in disclosure:
            raise PassiveNarrowbandError("%s.fit_disclosure must keep the overfit disclosure." % item_id)
    k_eff_admitted = _as_float(doc.get("k_eff_admitted_bank"), "k_eff_admitted_bank")
    if k_eff_admitted != EXPECTED_K_EFF_ADMITTED:
        raise PassiveNarrowbandError("k_eff_admitted_bank must be 6.883.")
    k_eff_cat_3 = _as_float(doc.get("k_eff_cat_3_rubrics"), "k_eff_cat_3_rubrics")
    if k_eff_cat_3 != EXPECTED_K_EFF_CAT_3:
        raise PassiveNarrowbandError("k_eff_cat_3_rubrics must be 2.68.")
    k_eff_cat_4 = _as_float(doc.get("k_eff_cat_4_rubrics"), "k_eff_cat_4_rubrics")
    if k_eff_cat_4 != EXPECTED_K_EFF_CAT_4:
        raise PassiveNarrowbandError("k_eff_cat_4_rubrics must be 3.392.")
    boundary_note = _require_text(doc.get("boundary_status_note"), "boundary_status_note")
    supersedes = doc.get("supersedes")
    return {
        "schema": SCHEMA,
        "version": VERSION,
        "scale_id": SCALE_ID,
        "license": LICENSE,
        "calibration_status": CALIBRATION_STATUS,
        "linked_frame_sha256": doc.get("linked_frame_sha256"),
        "judge_pack_id": doc.get("judge_pack_id"),
        "contains_bank_text": bool(doc.get("contains_bank_text")),
        "contains_per_text_values": bool(doc.get("contains_per_text_values")),
        "boundary_status_note": boundary_note,
        "rho_item_within_text": _as_float(doc.get("rho_item_within_text"), "rho_item_within_text"),
        "rho_item_cross_judge": _as_float(doc.get("rho_item_cross_judge"), "rho_item_cross_judge"),
        "k_eff_admitted_bank": k_eff_admitted,
        "k_eff_cat_3_rubrics": k_eff_cat_3,
        "k_eff_cat_4_rubrics": k_eff_cat_4,
        "cat_routing_policy": routing,
        "admitted_counts": admitted_counts,
        "items": items,
        "item_count": EXPECTED_ITEM_COUNT,
        "supersedes": dict(supersedes) if isinstance(supersedes, Mapping) else {},
        "fit_value_convention": convention,
        "sha256": None,
    }


def load_passive_narrowband(path=None, *, root=None, required=True, check_sha256=True):
    """Load and validate the v1.1 pack. SHA256 is checked on the shipped file."""
    global _CACHE
    use_cache = path is None and root is None and _PATH_OVERRIDE is None and check_sha256
    if use_cache and _CACHE is not None:
        return _CACHE
    target = Path(path) if path is not None else default_passive_narrowband_path(root)
    if not target.is_file():
        if required:
            raise PassiveNarrowbandError("The passive narrow-band pack file is missing.")
        return None
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if check_sha256 and digest != SHIPPED_SHA256:
        raise PassiveNarrowbandError("The passive narrow-band pack sha256 does not match.")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PassiveNarrowbandError("The passive narrow-band pack file could not be read.") from exc
    pack = validate_passive_narrowband(doc)
    pack["sha256"] = digest
    pack["path"] = str(target)
    if use_cache:
        _CACHE = pack
    return pack


def items(pack=None) -> list:
    loaded = pack if pack is not None else load_passive_narrowband()
    return list(loaded["items"])


def admitted_counts(pack=None) -> dict:
    loaded = pack if pack is not None else load_passive_narrowband()
    return dict(loaded["admitted_counts"])


def cat_routing_policy(pack=None) -> dict:
    loaded = pack if pack is not None else load_passive_narrowband()
    return dict(loaded["cat_routing_policy"])


def fit_value_convention(pack=None) -> dict:
    loaded = pack if pack is not None else load_passive_narrowband()
    return dict(loaded["fit_value_convention"])


def routing_summary(pack=None) -> dict:
    loaded = pack if pack is not None else load_passive_narrowband()
    routing = loaded["cat_routing_policy"]
    return {
        "coarse_locator_item_id": routing.get("coarse_locator_item_id"),
        "universal_equating_anchors": list(routing.get("universal_equating_anchors") or []),
        "matched_narrow_band_per_task": routing.get("matched_narrow_band_per_task"),
        "max_rubrics_per_task": routing.get("max_rubrics_per_task"),
        "disagreement_threshold_logit": routing.get("disagreement_threshold_logit"),
        "empirical_mean_calls_per_text": routing.get("empirical_mean_calls_per_text"),
        "r_cat_vs_full8": routing.get("r_cat_vs_full8"),
        "rmse_cat_vs_full8_logit": routing.get("rmse_cat_vs_full8_logit"),
    }


def qa_disclosure(pack=None) -> str:
    loaded = pack if pack is not None else load_passive_narrowband()
    convention = loaded["fit_value_convention"]
    return (
        "Phase 1 Passive Narrow-Band MHC pack v1.1 admits 11 items "
        "(8 narrow-band and 3 universal equating anchors). "
        "Two universal equating anchors show Guttman-like overfit on the "
        "Phase 1 Lean corpus and are retained by design. "
        "This Phase 1 pack is not used for live scoring. "
        "By default, the Cal-2027.01 r5 pack scores with Passive v3.0, and older calibration packs use the existing 8-item bank."
    )


def public_config_view(pack=None) -> dict:
    loaded = pack if pack is not None else load_passive_narrowband()
    return {
        "present": True,
        "schema": loaded["schema"],
        "version": loaded["version"],
        "scale_id": loaded["scale_id"],
        "license": loaded["license"],
        "calibration_status": loaded["calibration_status"],
        "sha256": loaded.get("sha256") or SHIPPED_SHA256,
        "item_count": loaded["item_count"],
        "admitted_counts": {
            "narrow_band": loaded["admitted_counts"]["narrow_band"],
            "universal_equating_anchors": loaded["admitted_counts"]["universal_equating_anchors"],
            "total": loaded["admitted_counts"]["total"],
        },
        "k_eff_admitted_bank": loaded["k_eff_admitted_bank"],
        "k_eff_cat_3_rubrics": loaded["k_eff_cat_3_rubrics"],
        "k_eff_cat_4_rubrics": loaded["k_eff_cat_4_rubrics"],
        "routing_summary": routing_summary(loaded),
        "boundary_status_note": loaded["boundary_status_note"],
        "qa_disclosure": qa_disclosure(loaded),
        "fit_value_convention": {
            "phase_b_baseline_fields": list(loaded["fit_value_convention"]["phase_b_baseline_fields"]),
            "anchor_admission_note": loaded["fit_value_convention"]["anchor_admission_note"],
        },
        "unsigned_note": UNSIGNED_NOTE,
        "scoring_note": (
            "This pack is shipped beside the existing 8-item passive bank. "
            "Oct 25 scoring and the 8-item bank stay unchanged."
        ),
    }
