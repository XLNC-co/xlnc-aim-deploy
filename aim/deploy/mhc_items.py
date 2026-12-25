# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Loader for the additive MHC multi-item bank schema aim.deploy.mhc_items.v1.

The shipped default path is data/mhc_canonical_items_v1.json. When that file is
absent, callers fall back to single-read holistic mode. This module reads local
files only. It makes no network call and writes nothing.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping, Optional

SCHEMA = "aim.deploy.mhc_items.v1"
DEFAULT_RELATIVE = Path("data") / "mhc_canonical_items_v1.json"
ALLOWED_STATUS = ("declared_uncalibrated", "calibrated_venice_r5")
CATEGORIES = (0, 1, 2, 3, 4, 5, 6, 7, 8)
LEVEL_MIDPOINT_DELTA = {
    8: -1.9926,
    9: -1.4963,
    10: -0.9905,
    11: -0.1412,
    12: 1.0843,
}

_PATH_OVERRIDE = None


class ItemBankError(ValueError):
    """The item bank file is present but not a usable aim.deploy.mhc_items.v1 document."""


def set_items_path_override(path):
    """Test hook. Pass a path or None to restore the default lookup."""
    global _PATH_OVERRIDE
    _PATH_OVERRIDE = None if path is None else Path(path)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_items_path(root: Optional[Path] = None) -> Path:
    if _PATH_OVERRIDE is not None:
        return Path(_PATH_OVERRIDE)
    base = repo_root() if root is None else Path(root)
    return base / DEFAULT_RELATIVE


def _as_float(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ItemBankError("%s must be a finite number." % field)
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ItemBankError("%s must be a finite number." % field)
    return number


def _as_optional_float(value, field):
    if value is None:
        return None
    return _as_float(value, field)


def validate_item_bank(doc) -> dict:
    if not isinstance(doc, Mapping):
        raise ItemBankError("The item bank is not a JSON object.")
    if doc.get("schema") != SCHEMA:
        raise ItemBankError("The item bank schema is not aim.deploy.mhc_items.v1.")
    scale_id = doc.get("scale_id")
    if not isinstance(scale_id, str) or not scale_id:
        raise ItemBankError("scale_id is missing.")
    status = doc.get("calibration_status")
    if status not in ALLOWED_STATUS:
        raise ItemBankError("calibration_status must be declared_uncalibrated or calibrated_venice_r5.")
    categories = doc.get("categories")
    if list(categories or []) != list(CATEGORIES):
        raise ItemBankError("categories must be the integers 0 through 8.")
    rho = doc.get("rho_item_within_text")
    rho_value = 0.15 if rho is None else _as_float(rho, "rho_item_within_text")
    if rho_value < 0.0 or rho_value >= 1.0:
        raise ItemBankError("rho_item_within_text must be in [0, 1).")
    items_in = doc.get("items")
    if not isinstance(items_in, list) or not items_in:
        raise ItemBankError("items must be a non-empty list.")
    items = []
    seen = set()
    for index, raw in enumerate(items_in):
        if not isinstance(raw, Mapping):
            raise ItemBankError("items[%d] is not an object." % index)
        item_id = raw.get("item_id")
        if not isinstance(item_id, str) or not item_id or item_id in seen:
            raise ItemBankError("items[%d].item_id is missing or repeated." % index)
        seen.add(item_id)
        level = raw.get("target_level")
        if type(level) is not int or level not in (8, 9, 10, 11, 12):
            raise ItemBankError("items[%d].target_level must be an integer 8 to 12." % index)
        dimension = raw.get("dimension")
        if not isinstance(dimension, str) or not dimension:
            raise ItemBankError("items[%d].dimension is missing." % index)
        delta = raw.get("delta_i")
        if delta is None:
            delta_i = LEVEL_MIDPOINT_DELTA[level]
        else:
            delta_i = _as_float(delta, "items[%d].delta_i" % index)
        se_delta = _as_optional_float(raw.get("se_delta_i"), "items[%d].se_delta_i" % index)
        prompt = raw.get("public_rubric_prompt")
        if prompt is not None and not isinstance(prompt, str):
            raise ItemBankError("items[%d].public_rubric_prompt must be text or null." % index)
        user_template = raw.get("user_template")
        if user_template is not None and not isinstance(user_template, str):
            raise ItemBankError("items[%d].user_template must be text or null." % index)
        items.append({
            "item_id": item_id,
            "target_level": level,
            "dimension": dimension,
            "delta_i": delta_i,
            "se_delta_i": se_delta,
            "infit_mnsq": _as_optional_float(raw.get("infit_mnsq"), "items[%d].infit_mnsq" % index),
            "outfit_mnsq": _as_optional_float(raw.get("outfit_mnsq"), "items[%d].outfit_mnsq" % index),
            "discrimination_r": _as_optional_float(raw.get("discrimination_r"), "items[%d].discrimination_r" % index),
            "public_rubric_prompt": prompt,
            "user_template": user_template,
            "provenance": raw.get("provenance") if isinstance(raw.get("provenance"), str) else None,
        })
    matrix = doc.get("rho_item_matrix")
    rho_matrix = None
    if isinstance(matrix, Mapping):
        rho_matrix = {}
        for key, value in matrix.items():
            if not isinstance(key, str) or "|" not in key:
                raise ItemBankError("rho_item_matrix keys must be item_id|item_id.")
            rho_matrix[key] = _as_float(value, "rho_item_matrix")
    return {
        "schema": SCHEMA,
        "scale_id": scale_id,
        "license": doc.get("license") if isinstance(doc.get("license"), str) else "Apache-2.0",
        "calibration_status": status,
        "linked_frame_sha256": doc.get("linked_frame_sha256"),
        "judge_pack_id": doc.get("judge_pack_id"),
        "categories": list(CATEGORIES),
        "rho_item_within_text": rho_value,
        "rho_item_matrix": rho_matrix,
        "rho_item_matrix_sha256": doc.get("rho_item_matrix_sha256"),
        "rho_item_cross_judge": _as_optional_float(doc.get("rho_item_cross_judge"), "rho_item_cross_judge") or 0.0,
        "contains_bank_text": bool(doc.get("contains_bank_text")),
        "contains_per_text_values": bool(doc.get("contains_per_text_values")),
        "items": items,
        "item_count": len(items),
        "uncalibrated": status == "declared_uncalibrated",
    }


def load_item_bank(path=None, *, root=None, required=False):
    """Load and validate the item bank. Missing file returns None unless required."""
    target = Path(path) if path is not None else default_items_path(root)
    if not target.is_file():
        if required:
            raise ItemBankError("The item bank file is missing.")
        return None
    try:
        doc = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ItemBankError("The item bank file could not be read.") from exc
    return validate_item_bank(doc)


def item_count_or_holistic(path=None, *, root=None) -> int:
    try:
        bank = load_item_bank(path, root=root, required=False)
    except ItemBankError:
        return 1
    if not bank:
        return 1
    return int(bank["item_count"])
