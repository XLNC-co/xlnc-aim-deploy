# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Loader for the sealed Phase 2 Active MHC CAT pack v1.

The shipped file is data/mhc_active_cat_v1.json. This module reads local
files only. It makes no network call and writes nothing. The existing
20-task Active MHC pack stays in data/mhc_active_tasks_v1.json and is not
replaced by this file.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping, Optional

SCHEMA = "aim.deploy.mhc_active_cat.v1"
VERSION = "1.0"
SCALE_ID = "mhc-l8l13-active-cat-phase2-lean"
DEFAULT_RELATIVE = Path("data") / "mhc_active_cat_v1.json"
SHIPPED_SHA256 = "04a18b78cbbe1ce9c5b7f5328ad572d6bb7e257a8ad0358dac649d47ebe5a3fb"
LICENSE = "Apache-2.0"
CALIBRATION_STATUS = "calibrated_r5_phase2_lean"
SCOPE_BOUNDARY = "Active CAT probes candidate LLMs only. It was calibrated on AI outputs, not on people, and has not been checked for scoring individual people."
EXPECTED_CANDIDATE_COUNT = 30
EXPECTED_ADMITTED_COUNT = 13
EXPECTED_ADMITTED_NEW = 8
EXPECTED_ADMITTED_ANCHOR = 5
EXPECTED_Q3_PRUNED = 12
EXPECTED_K_EFF = 12.0
ADMITTED_STATUSES = ("ADMITTED_NEW", "ADMITTED_ANCHOR")
ANCHOR_UNDERFIT_STATUS = "ANCHOR_UNDERFIT_DISCLOSED"
ANCHOR_UNDERFIT_TASK_ID = "MHC-ACT-L12-07"
BASELINE_FIELDS = (
    "active_v1_baseline_delta_i",
    "active_v1_baseline_se_delta_i",
    "active_v1_baseline_infit_mnsq",
    "active_v1_baseline_outfit_mnsq",
    "active_v1_baseline_discrimination_r",
)
UNSIGNED_NOTE = (
    "COMMUNITY / UNSIGNED. This Phase 2 Active MHC CAT pack is an exploratory "
    "instrument shipped beside the 20-task active pack. It is not a credential."
)

_PATH_OVERRIDE = None
_CACHE = None


class ActiveCatPackError(ValueError):
    """The active CAT pack is present but not a usable v1 document."""


def set_active_cat_path_override(path):
    """Test hook. Pass a path or None to restore the default lookup."""
    global _PATH_OVERRIDE, _CACHE
    _PATH_OVERRIDE = None if path is None else Path(path)
    _CACHE = None


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_active_cat_path(root: Optional[Path] = None) -> Path:
    if _PATH_OVERRIDE is not None:
        return Path(_PATH_OVERRIDE)
    base = repo_root() if root is None else Path(root)
    return base / DEFAULT_RELATIVE


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _as_float(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ActiveCatPackError("%s must be a finite number." % field)
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ActiveCatPackError("%s must be a finite number." % field)
    return number


def _as_int(value, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ActiveCatPackError("%s must be an integer." % field)
    return int(value)


def _require_text(value, field):
    if not isinstance(value, str) or not value:
        raise ActiveCatPackError("%s is missing." % field)
    return value


def _copy_mapping(value, field):
    if not isinstance(value, Mapping):
        raise ActiveCatPackError("%s is not an object." % field)
    return dict(value)


def validate_active_cat(doc) -> dict:
    if not isinstance(doc, Mapping):
        raise ActiveCatPackError("The active CAT pack is not a JSON object.")
    if doc.get("schema") != SCHEMA:
        raise ActiveCatPackError("The active CAT schema is not aim.deploy.mhc_active_cat.v1.")
    if doc.get("version") != VERSION:
        raise ActiveCatPackError("version must be 1.0.")
    if doc.get("scale_id") != SCALE_ID:
        raise ActiveCatPackError("scale_id must be mhc-l8l13-active-cat-phase2-lean.")
    if doc.get("license") != LICENSE:
        raise ActiveCatPackError("license must be Apache-2.0.")
    if doc.get("calibration_status") != CALIBRATION_STATUS:
        raise ActiveCatPackError("calibration_status must be calibrated_r5_phase2_lean.")
    scope = _require_text(doc.get("scope_boundary"), "scope_boundary")
    if scope != SCOPE_BOUNDARY:
        raise ActiveCatPackError(
            "scope_boundary must state that Active CAT probes candidate LLMs only."
        )
    candidate_count = _as_int(doc.get("candidate_count"), "candidate_count")
    admitted_count = _as_int(doc.get("admitted_count"), "admitted_count")
    admitted_new_count = _as_int(doc.get("admitted_new_count"), "admitted_new_count")
    admitted_anchor_count = _as_int(doc.get("admitted_anchor_count"), "admitted_anchor_count")
    q3_pruned_count = _as_int(doc.get("q3_pruned_count"), "q3_pruned_count")
    if candidate_count != EXPECTED_CANDIDATE_COUNT:
        raise ActiveCatPackError("candidate_count must be 30.")
    if admitted_count != EXPECTED_ADMITTED_COUNT:
        raise ActiveCatPackError("admitted_count must be 13.")
    if admitted_new_count != EXPECTED_ADMITTED_NEW:
        raise ActiveCatPackError("admitted_new_count must be 8.")
    if admitted_anchor_count != EXPECTED_ADMITTED_ANCHOR:
        raise ActiveCatPackError("admitted_anchor_count must be 5.")
    if q3_pruned_count != EXPECTED_Q3_PRUNED:
        raise ActiveCatPackError("q3_pruned_count must be 12.")
    k_eff = _as_float(doc.get("k_eff"), "k_eff")
    if k_eff != EXPECTED_K_EFF:
        raise ActiveCatPackError("k_eff must be 12.0.")
    routing = _copy_mapping(doc.get("cat_routing_spec"), "cat_routing_spec")
    for field in ("start_rule", "selection_rule", "stopping_rule"):
        _require_text(routing.get(field), "cat_routing_spec.%s" % field)
    _copy_mapping(routing.get("taguchi_formulas"), "cat_routing_spec.taguchi_formulas")
    invariance = _copy_mapping(
        doc.get("isomorphic_invariance_summary"), "isomorphic_invariance_summary"
    )
    tasks_in = doc.get("tasks")
    if not isinstance(tasks_in, list) or len(tasks_in) != EXPECTED_CANDIDATE_COUNT:
        raise ActiveCatPackError("tasks must contain 30 entries.")
    tasks = []
    seen = set()
    admitted = 0
    admitted_new = 0
    admitted_anchor = 0
    underfit_anchor = None
    for index, raw in enumerate(tasks_in):
        if not isinstance(raw, Mapping):
            raise ActiveCatPackError("tasks[%d] is not an object." % index)
        task = dict(raw)
        task_id = _require_text(task.get("task_id"), "tasks[%d].task_id" % index)
        if task_id in seen:
            raise ActiveCatPackError("tasks[%d].task_id is duplicated." % index)
        seen.add(task_id)
        status = _require_text(task.get("admission_status"), "tasks[%d].admission_status" % index)
        if status in ADMITTED_STATUSES:
            admitted += 1
        if status == "ADMITTED_NEW":
            admitted_new += 1
        if status == "ADMITTED_ANCHOR":
            admitted_anchor += 1
            if not task.get("is_anchor"):
                raise ActiveCatPackError("%s must be marked as a linking anchor." % task_id)
            for field in BASELINE_FIELDS:
                if field not in task:
                    raise ActiveCatPackError("%s.%s is missing." % (task_id, field))
                _as_float(task.get(field), "%s.%s" % (task_id, field))
        if status == ANCHOR_UNDERFIT_STATUS:
            underfit_anchor = task
            if task_id != ANCHOR_UNDERFIT_TASK_ID:
                raise ActiveCatPackError(
                    "ANCHOR_UNDERFIT_DISCLOSED must stay on MHC-ACT-L12-07."
                )
            if task.get("fit_flag") != "UNDERFIT_DISCLOSED":
                raise ActiveCatPackError("MHC-ACT-L12-07.fit_flag must be UNDERFIT_DISCLOSED.")
            for field in BASELINE_FIELDS:
                if field not in task:
                    raise ActiveCatPackError("%s.%s is missing." % (task_id, field))
                _as_float(task.get(field), "%s.%s" % (task_id, field))
        tasks.append(task)
    if admitted != EXPECTED_ADMITTED_COUNT:
        raise ActiveCatPackError("admitted task count must be 13.")
    if admitted_new != EXPECTED_ADMITTED_NEW:
        raise ActiveCatPackError("admitted new task count must be 8.")
    if admitted_anchor != EXPECTED_ADMITTED_ANCHOR:
        raise ActiveCatPackError("admitted linking-anchor count must be 5.")
    if underfit_anchor is None:
        raise ActiveCatPackError("ANCHOR_UNDERFIT_DISCLOSED is missing.")
    return {
        "schema": SCHEMA,
        "version": VERSION,
        "scale": doc.get("scale") if isinstance(doc.get("scale"), str) else "mhc",
        "scale_id": SCALE_ID,
        "modality": doc.get("modality"),
        "license": LICENSE,
        "calibration_status": CALIBRATION_STATUS,
        "linked_frame_sha256": doc.get("linked_frame_sha256"),
        "judge_pack_id": doc.get("judge_pack_id"),
        "phase1_passive_ruler_sha256": doc.get("phase1_passive_ruler_sha256"),
        "active_v1_pack_sha256": doc.get("active_v1_pack_sha256"),
        "boundary_se_r5_sha256": doc.get("boundary_se_r5_sha256"),
        "contains_bank_text": bool(doc.get("contains_bank_text")),
        "contains_per_text_values": bool(doc.get("contains_per_text_values")),
        "scope_boundary": SCOPE_BOUNDARY,
        "candidate_count": candidate_count,
        "admitted_count": admitted_count,
        "admitted_new_count": admitted_new_count,
        "admitted_anchor_count": admitted_anchor_count,
        "q3_pruned_count": q3_pruned_count,
        "rho_item_within_judge": _as_float(doc.get("rho_item_within_judge"), "rho_item_within_judge"),
        "rho_item_cross_judge": _as_float(doc.get("rho_item_cross_judge"), "rho_item_cross_judge"),
        "k_eff": k_eff,
        "cat_routing_spec": routing,
        "isomorphic_invariance_summary": invariance,
        "tasks": tasks,
        "sha256": None,
    }


def load_active_cat(path=None, *, root=None, required=True, check_sha256=True):
    """Load and validate the v1 CAT pack. SHA256 is checked on the shipped file."""
    global _CACHE
    use_cache = path is None and root is None and _PATH_OVERRIDE is None and check_sha256
    if use_cache and _CACHE is not None:
        return _CACHE
    target = Path(path) if path is not None else default_active_cat_path(root)
    if not target.is_file():
        if required:
            raise ActiveCatPackError("The active CAT pack file is missing.")
        return None
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if check_sha256 and digest != SHIPPED_SHA256:
        raise ActiveCatPackError("The active CAT pack sha256 does not match.")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ActiveCatPackError("The active CAT pack file could not be read.") from exc
    pack = validate_active_cat(doc)
    pack["sha256"] = digest
    pack["path"] = str(target)
    if use_cache:
        _CACHE = pack
    return pack


def tasks(pack=None) -> list:
    loaded = pack if pack is not None else load_active_cat()
    return list(loaded["tasks"])


def admitted_tasks(pack=None) -> list:
    loaded = pack if pack is not None else load_active_cat()
    return [task for task in loaded["tasks"] if task.get("admission_status") in ADMITTED_STATUSES]


def cat_routing_spec(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_cat()
    return dict(loaded["cat_routing_spec"])


def isomorphic_invariance_summary(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_cat()
    return dict(loaded["isomorphic_invariance_summary"])


def routing_summary(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_cat()
    routing = loaded["cat_routing_spec"]
    return {
        "start_rule": routing.get("start_rule"),
        "selection_rule": routing.get("selection_rule"),
        "stopping_rule": routing.get("stopping_rule"),
        "taguchi_formulas": dict(routing.get("taguchi_formulas") or {}),
    }


def qa_disclosure(pack=None) -> str:
    loaded = pack if pack is not None else load_active_cat()
    return (
        "Phase 2 Active MHC CAT pack v1 holds 30 candidate probes, admits 13 "
        "(8 new probes and 5 linking anchors), and keeps 12 Q3-pruned candidates "
        "out of the admitted set. Linking anchor MHC-ACT-L12-07 is disclosed as "
        "ANCHOR_UNDERFIT_DISCLOSED and is not admitted. "
        + loaded["scope_boundary"]
        + " Active Scales scoring still uses the existing 20-task pack."
    )


def public_config_view(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_cat()
    return {
        "present": True,
        "schema": loaded["schema"],
        "version": loaded["version"],
        "scale_id": loaded["scale_id"],
        "license": loaded["license"],
        "calibration_status": loaded["calibration_status"],
        "sha256": loaded.get("sha256") or SHIPPED_SHA256,
        "scope_boundary": loaded["scope_boundary"],
        "candidate_count": loaded["candidate_count"],
        "admitted_count": loaded["admitted_count"],
        "admitted_new_count": loaded["admitted_new_count"],
        "admitted_anchor_count": loaded["admitted_anchor_count"],
        "q3_pruned_count": loaded["q3_pruned_count"],
        "k_eff": loaded["k_eff"],
        "routing_summary": routing_summary(loaded),
        "isomorphic_invariance_summary": dict(loaded["isomorphic_invariance_summary"]),
        "qa_disclosure": qa_disclosure(loaded),
        "unsigned_note": UNSIGNED_NOTE,
        "scoring_note": (
            "This pack is shipped beside the existing 20-task Active MHC pack. "
            "Active Scales scoring stays on the 20-task pack."
        ),
    }
