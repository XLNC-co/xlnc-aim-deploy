# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Loader for the sealed Active MHC task pack aim.deploy.mhc_active_tasks.v1.

The shipped file is data/mhc_active_tasks_v1.json. This module reads local
files only. It makes no network call and writes nothing.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping, Optional

SCHEMA = "aim.deploy.mhc_active_tasks.v1"
SCALE_ID = "mhc-l8l12-active-canonical"
DEFAULT_RELATIVE = Path("data") / "mhc_active_tasks_v1.json"
SHIPPED_SHA256 = "028187ee2ac702f78beb5187c23cdfeca774350c53de406da3177c0c60fbe3d8"
EXPECTED_TASK_COUNT = 20
EXPECTED_LEVEL_COUNTS = {8: 2, 9: 2, 10: 3, 11: 1, 12: 12}
EXPECTED_K_EFF = 19.482
EXPECTED_RHO_WITHIN = 0.0014
EXPECTED_RHO_CROSS = -0.0266
CATEGORIES = (0, 1, 2, 3, 4, 5, 6, 7, 8)
TASK_FIELDS = (
    "task_id",
    "target_level",
    "level_name",
    "family",
    "title",
    "prompt_text",
    "delta_i",
    "se_delta_i",
    "infit_mnsq",
    "outfit_mnsq",
    "discrimination_r",
    "n_obs",
)

_PATH_OVERRIDE = None


class ActiveTaskPackError(ValueError):
    """The active task pack is present but not a usable v1 document."""


def set_active_tasks_path_override(path):
    """Test hook. Pass a path or None to restore the default lookup."""
    global _PATH_OVERRIDE
    _PATH_OVERRIDE = None if path is None else Path(path)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_active_tasks_path(root: Optional[Path] = None) -> Path:
    if _PATH_OVERRIDE is not None:
        return Path(_PATH_OVERRIDE)
    base = repo_root() if root is None else Path(root)
    return base / DEFAULT_RELATIVE


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _as_float(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ActiveTaskPackError("%s must be a finite number." % field)
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ActiveTaskPackError("%s must be a finite number." % field)
    return number


def _as_int(value, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ActiveTaskPackError("%s must be an integer." % field)
    return int(value)


def _require_text(value, field):
    if not isinstance(value, str) or not value:
        raise ActiveTaskPackError("%s is missing." % field)
    return value


def matrix_sha256(matrix: Mapping) -> str:
    blob = json.dumps(dict(matrix), sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def validate_active_task_pack(doc) -> dict:
    if not isinstance(doc, Mapping):
        raise ActiveTaskPackError("The active task pack is not a JSON object.")
    if doc.get("schema") != SCHEMA:
        raise ActiveTaskPackError("The active task pack schema is not aim.deploy.mhc_active_tasks.v1.")
    scale_id = doc.get("scale_id")
    if scale_id != SCALE_ID:
        raise ActiveTaskPackError("scale_id must be mhc-l8l12-active-canonical.")
    if doc.get("license") != "Apache-2.0":
        raise ActiveTaskPackError("license must be Apache-2.0.")
    categories = doc.get("categories")
    if list(categories or []) != list(CATEGORIES):
        raise ActiveTaskPackError("categories must be the integers 0 through 8.")
    k_eff = _as_float(doc.get("k_eff"), "k_eff")
    if k_eff != EXPECTED_K_EFF:
        raise ActiveTaskPackError("k_eff must be 19.482.")
    rho_within = _as_float(doc.get("rho_item_within_judge"), "rho_item_within_judge")
    if rho_within != EXPECTED_RHO_WITHIN:
        raise ActiveTaskPackError("rho_item_within_judge must be 0.0014.")
    rho_cross = _as_float(doc.get("rho_item_cross_judge"), "rho_item_cross_judge")
    if rho_cross != EXPECTED_RHO_CROSS:
        raise ActiveTaskPackError("rho_item_cross_judge must be -0.0266.")
    matrix_in = doc.get("rho_item_matrix")
    if not isinstance(matrix_in, Mapping) or not matrix_in:
        raise ActiveTaskPackError("rho_item_matrix is missing.")
    rho_matrix = {}
    for key, value in matrix_in.items():
        if not isinstance(key, str) or "|" not in key:
            raise ActiveTaskPackError("rho_item_matrix keys must be task_id|task_id.")
        rho_matrix[key] = _as_float(value, "rho_item_matrix")
    declared_matrix_sha = doc.get("rho_item_matrix_sha256")
    if declared_matrix_sha != matrix_sha256(rho_matrix):
        raise ActiveTaskPackError("rho_item_matrix_sha256 does not match rho_item_matrix.")
    tasks_in = doc.get("tasks")
    if not isinstance(tasks_in, list) or len(tasks_in) != EXPECTED_TASK_COUNT:
        raise ActiveTaskPackError("tasks must contain exactly 20 active tasks.")
    tasks = []
    seen = set()
    level_counts = {8: 0, 9: 0, 10: 0, 11: 0, 12: 0}
    for index, raw in enumerate(tasks_in):
        if not isinstance(raw, Mapping):
            raise ActiveTaskPackError("tasks[%d] is not an object." % index)
        for field in TASK_FIELDS:
            if field not in raw:
                raise ActiveTaskPackError("tasks[%d].%s is missing." % (index, field))
        task_id = _require_text(raw.get("task_id"), "tasks[%d].task_id" % index)
        if task_id in seen:
            raise ActiveTaskPackError("tasks[%d].task_id is repeated." % index)
        seen.add(task_id)
        level = raw.get("target_level")
        if type(level) is not int or level not in EXPECTED_LEVEL_COUNTS:
            raise ActiveTaskPackError("tasks[%d].target_level must be 8, 9, 10, 11, or 12." % index)
        level_counts[level] += 1
        n_obs = raw.get("n_obs")
        if type(n_obs) is not int or n_obs < 1:
            raise ActiveTaskPackError("tasks[%d].n_obs must be a positive integer." % index)
        tasks.append({
            "task_id": task_id,
            "source": raw.get("source") if isinstance(raw.get("source"), str) else None,
            "target_level": level,
            "level_name": _require_text(raw.get("level_name"), "tasks[%d].level_name" % index),
            "family": _require_text(raw.get("family"), "tasks[%d].family" % index),
            "title": _require_text(raw.get("title"), "tasks[%d].title" % index),
            "prompt_text": _require_text(raw.get("prompt_text"), "tasks[%d].prompt_text" % index),
            "delta_i": _as_float(raw.get("delta_i"), "tasks[%d].delta_i" % index),
            "se_delta_i": _as_float(raw.get("se_delta_i"), "tasks[%d].se_delta_i" % index),
            "infit_mnsq": _as_float(raw.get("infit_mnsq"), "tasks[%d].infit_mnsq" % index),
            "outfit_mnsq": _as_float(raw.get("outfit_mnsq"), "tasks[%d].outfit_mnsq" % index),
            "discrimination_r": _as_float(raw.get("discrimination_r"), "tasks[%d].discrimination_r" % index),
            "n_obs": n_obs,
        })
    if level_counts != EXPECTED_LEVEL_COUNTS:
        raise ActiveTaskPackError("tasks must cover L8: 2, L9: 2, L10: 3, L11: 1, L12: 12.")
    return {
        "schema": SCHEMA,
        "scale": doc.get("scale") if isinstance(doc.get("scale"), str) else "mhc",
        "scale_id": SCALE_ID,
        "modality": doc.get("modality") if isinstance(doc.get("modality"), str) else "active_elicitation",
        "license": "Apache-2.0",
        "calibration_status": doc.get("calibration_status"),
        "linked_frame_sha256": doc.get("linked_frame_sha256"),
        "judge_pack_id": doc.get("judge_pack_id"),
        "scoring_rubric_ref": doc.get("scoring_rubric_ref"),
        "contains_bank_text": bool(doc.get("contains_bank_text")),
        "contains_per_text_values": bool(doc.get("contains_per_text_values")),
        "calibration_judges": list(doc.get("calibration_judges") or []),
        "categories": list(CATEGORIES),
        "candidate_count": doc.get("candidate_count"),
        "fit_pass_count": doc.get("fit_pass_count"),
        "q3_pruned_count": doc.get("q3_pruned_count"),
        "admitted_count": EXPECTED_TASK_COUNT,
        "rho_item_within_judge": rho_within,
        "rho_item_cross_judge": rho_cross,
        "k_eff": k_eff,
        "rho_item_matrix_sha256": declared_matrix_sha,
        "rho_item_matrix": rho_matrix,
        "tasks": tasks,
        "task_count": EXPECTED_TASK_COUNT,
        "level_counts": dict(EXPECTED_LEVEL_COUNTS),
        "sha256": None,
    }


def load_active_task_pack(path=None, *, root=None, required=True, check_sha256=True):
    """Load and validate the active task pack. Missing file raises unless required is False."""
    target = Path(path) if path is not None else default_active_tasks_path(root)
    if not target.is_file():
        if required:
            raise ActiveTaskPackError("The active task pack file is missing.")
        return None
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if check_sha256 and path is None and _PATH_OVERRIDE is None and digest != SHIPPED_SHA256:
        raise ActiveTaskPackError("The shipped active task pack sha256 does not match.")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ActiveTaskPackError("The active task pack file could not be read.") from exc
    pack = validate_active_task_pack(doc)
    pack["sha256"] = digest
    pack["path"] = str(target)
    return pack


def public_pack_view(pack, *, include_prompts=True) -> dict:
    """UI-safe pack summary. Prompt text is included only when requested."""
    tasks = []
    for task in pack.get("tasks") or []:
        row = {
            "task_id": task["task_id"],
            "target_level": task["target_level"],
            "level_name": task["level_name"],
            "family": task["family"],
            "title": task["title"],
            "delta_i": task["delta_i"],
            "se_delta_i": task["se_delta_i"],
            "infit_mnsq": task["infit_mnsq"],
            "outfit_mnsq": task["outfit_mnsq"],
            "discrimination_r": task["discrimination_r"],
            "n_obs": task["n_obs"],
        }
        if include_prompts:
            row["prompt_text"] = task["prompt_text"]
        tasks.append(row)
    return {
        "schema": pack["schema"],
        "scale_id": pack["scale_id"],
        "license": pack["license"],
        "modality": pack.get("modality"),
        "calibration_status": pack.get("calibration_status"),
        "judge_pack_id": pack.get("judge_pack_id"),
        "task_count": pack["task_count"],
        "level_counts": pack.get("level_counts"),
        "k_eff": pack["k_eff"],
        "rho_item_within_judge": pack["rho_item_within_judge"],
        "rho_item_cross_judge": pack["rho_item_cross_judge"],
        "sha256": pack.get("sha256"),
        "tasks": tasks,
    }


def export_prompts(pack, fmt="json") -> str:
    """Export the calibrated prompts as JSON, Markdown, or plain text."""
    kind = (fmt or "json").strip().lower()
    tasks = pack.get("tasks") or []
    if kind == "json":
        payload = {
            "schema": pack["schema"],
            "scale_id": pack["scale_id"],
            "license": pack["license"],
            "sha256": pack.get("sha256"),
            "tasks": [
                {
                    "task_id": task["task_id"],
                    "target_level": task["target_level"],
                    "level_name": task["level_name"],
                    "family": task["family"],
                    "title": task["title"],
                    "prompt_text": task["prompt_text"],
                }
                for task in tasks
            ],
        }
        return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if kind in ("md", "markdown"):
        lines = [
            "# Active MHC task pack",
            "",
            "Scale: %s" % pack["scale_id"],
            "License: %s" % pack["license"],
            "",
        ]
        for task in tasks:
            lines.extend([
                "## %s — %s" % (task["task_id"], task["title"]),
                "",
                "Level: L%s %s · Family: %s" % (task["target_level"], task["level_name"], task["family"]),
                "",
                task["prompt_text"],
                "",
            ])
        return "\n".join(lines)
    if kind in ("txt", "text", "plain"):
        blocks = []
        for task in tasks:
            blocks.append(
                "%s | L%s %s | %s\n%s"
                % (task["task_id"], task["target_level"], task["level_name"], task["title"], task["prompt_text"])
            )
        return "\n\n".join(blocks) + "\n"
    raise ActiveTaskPackError("Export format must be json, markdown, or text.")


def task_map(pack) -> dict:
    return {task["task_id"]: task for task in pack.get("tasks") or []}
