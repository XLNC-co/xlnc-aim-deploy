# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Loader for the sealed Active MHC v3.0 Hybrid pack and additive v2 schema.

The shipped pack is data/mhc_active_hybrid_v3.json and the additive schema is
data/schemas/aimpack_active_v3_hybrid_v2_schema.json. This module reads local
files only. It makes no network call and writes nothing. The deployed Active
MHC v1 pack (data/mhc_active_cat_v1.json) and Passive packs stay untouched.

MCpk values and hybrid calibration summaries are instrument-level ranking and
routing metadata, never a credential.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Mapping, Optional

SCHEMA = "xlnc.aimpack.active_v3_hybrid_bank.v2"
ITEM_SCHEMA = "xlnc.aimpack.active_v3_hybrid.v2"
EXTENDS_SCHEMA = "xlnc.aimpack.dual_mcpk_item.v1"
RUBRIC_KEY_SCHEMA = "xlnc.aimpack.active_v3_rubric_key.v2"
ARTIFACT_ID = "mhc-active-hybrid-v3"
SCALE_ID = "mhc"
LICENSE = "Apache-2.0"
PATENT_NOTICE = "Patent pending"

DEFAULT_RELATIVE = Path("data") / "mhc_active_hybrid_v3.json"
SHIPPED_SHA256 = "cf843e776686c89482925b39d06ea6b8962b6715b3192c87b015a5920ff83300"

SCHEMA_RELATIVE = Path("data") / "schemas" / "aimpack_active_v3_hybrid_v2_schema.json"
SHIPPED_SCHEMA_SHA256 = "125d853aea36ef4da35fca5bf72cbf8b615893b15a0ba7fc5785f60909f83545"
SCHEMA_ID = "https://xlnc.co/schemas/aimpack_active_v3_hybrid_v2_schema.json"

EXPECTED_TIER1_COUNT = 5
EXPECTED_TIER2_COUNT = 60
EXPECTED_CERTIFIED_STRICT_COUNT = 15

ITEM_FAMILIES = ("bars_full_range", "path_a_stage_pcm")
FACETS = ("BARS", "F1", "F2", "F3", "F4", "F5", "F6")
SCORING_MODES = ("0_8_bars_canonical", "0_1_2_pcm", "0_1_collapsed")
ADMISSIBILITY_STATUSES = (
    "ADMITTED_STRICT_AUDITED",
    "ADMITTED_STAGE1_UNAUDITED",
    "ADMISSIBLE",
    "NOT_ADMISSIBLE",
    "REJECTED",
    "HELD",
)

SCOPE_BOUNDARY = "Active hybrid probes candidate LLMs only; probing people is out of scope."
UNSIGNED_NOTE = (
    "COMMUNITY / UNSIGNED. This Active MHC v3.0 Hybrid pack is an exploratory "
    "instrument shipped beside Active MHC v1. It is not a credential."
)

_HEX64 = re.compile(r"^[a-f0-9]{64}$")
_PATH_OVERRIDE = None
_CACHE = None


class ActiveHybridV3Error(ValueError):
    """The Active MHC v3.0 Hybrid pack or v2 schema is not a usable document."""


def set_active_hybrid_v3_path_override(path) -> None:
    """Test hook. Pass a path or None to restore the default lookup."""
    global _PATH_OVERRIDE, _CACHE
    _PATH_OVERRIDE = None if path is None else Path(path)
    _CACHE = None


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_active_hybrid_v3_path(root: Optional[Path] = None) -> Path:
    if _PATH_OVERRIDE is not None:
        return Path(_PATH_OVERRIDE)
    base = repo_root() if root is None else Path(root)
    return base / DEFAULT_RELATIVE


def default_active_hybrid_v2_schema_path(root: Optional[Path] = None) -> Path:
    base = repo_root() if root is None else Path(root)
    return base / SCHEMA_RELATIVE


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _as_float(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ActiveHybridV3Error("%s must be a finite number." % field)
    num = float(value)
    if not math.isfinite(num):
        raise ActiveHybridV3Error("%s must be a finite number." % field)
    return num


def _as_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ActiveHybridV3Error("%s must be an integer." % field)
    return int(value)


def _as_bool(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise ActiveHybridV3Error("%s must be a boolean." % field)
    return value


def _require_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ActiveHybridV3Error("%s must be a non-empty string." % field)
    return value


def _copy_mapping(value: Any, field: str) -> dict:
    if not isinstance(value, Mapping):
        raise ActiveHybridV3Error("%s must be a JSON object." % field)
    return dict(value)


def load_active_hybrid_v2_schema(
    path=None,
    *,
    root: Optional[Path] = None,
    check_sha256: bool = True,
) -> dict:
    """Load and SHA-256 verify aimpack_active_v3_hybrid_v2_schema.json."""
    target = Path(path) if path is not None else default_active_hybrid_v2_schema_path(root)
    if not target.is_file():
        raise ActiveHybridV3Error("The Active v3.0 Hybrid v2 schema file is missing.")
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if check_sha256 and digest != SHIPPED_SCHEMA_SHA256:
        raise ActiveHybridV3Error("The Active v3.0 Hybrid v2 schema sha256 does not match.")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ActiveHybridV3Error("The Active v3.0 Hybrid v2 schema could not be read.") from exc
    if not isinstance(doc, Mapping) or doc.get("$id") != SCHEMA_ID:
        raise ActiveHybridV3Error("The Active v3.0 Hybrid v2 schema $id does not match.")
    return dict(doc)


def validate_active_hybrid_v2_item(record: Mapping[str, Any]) -> dict:
    """Validate one Tier 1 or Tier 2 item against aimpack_active_v3_hybrid_v2_schema.json."""
    if not isinstance(record, Mapping):
        raise ActiveHybridV3Error("Hybrid item record must be a JSON object.")

    required = (
        "schema",
        "item_id",
        "item_family",
        "family_scale",
        "family_scale_se",
        "family_shift",
        "family_shift_se",
        "family_link_cov",
        "collapse_01",
        "delta_canon_logit",
        "se_delta_total_logit",
        "mcpk_item",
        "mcpk_item_components",
        "admissibility_status",
    )
    for key in required:
        if key not in record:
            raise ActiveHybridV3Error("Hybrid item is missing required field %r." % key)

    if record.get("schema") != ITEM_SCHEMA:
        raise ActiveHybridV3Error("Hybrid item schema must be %s." % ITEM_SCHEMA)
    if "extends_schema" in record and record["extends_schema"] != EXTENDS_SCHEMA:
        raise ActiveHybridV3Error("Hybrid item extends_schema must be %s." % EXTENDS_SCHEMA)

    item_id = _require_text(record.get("item_id"), "item_id")
    family = record.get("item_family")
    if family not in ITEM_FAMILIES:
        raise ActiveHybridV3Error("%s.item_family must be one of %s." % (item_id, ITEM_FAMILIES))
    if "tier" in record:
        tier = _as_int(record["tier"], "%s.tier" % item_id)
        if tier not in (1, 2):
            raise ActiveHybridV3Error("%s.tier must be 1 or 2." % item_id)
    if "target_level" in record:
        lvl = _as_int(record["target_level"], "%s.target_level" % item_id)
        if lvl < 8 or lvl > 13:
            raise ActiveHybridV3Error("%s.target_level must be in 8..13." % item_id)
    if "facet" in record and record["facet"] not in FACETS:
        raise ActiveHybridV3Error("%s.facet must be one of %s." % (item_id, FACETS))

    scale = _as_float(record.get("family_scale"), "%s.family_scale" % item_id)
    if scale <= 0.0:
        raise ActiveHybridV3Error("%s.family_scale must be > 0." % item_id)
    scale_se = _as_float(record.get("family_scale_se"), "%s.family_scale_se" % item_id)
    if scale_se < 0.0:
        raise ActiveHybridV3Error("%s.family_scale_se must be >= 0." % item_id)
    _as_float(record.get("family_shift"), "%s.family_shift" % item_id)
    shift_se = _as_float(record.get("family_shift_se"), "%s.family_shift_se" % item_id)
    if shift_se < 0.0:
        raise ActiveHybridV3Error("%s.family_shift_se must be >= 0." % item_id)
    _as_float(record.get("family_link_cov"), "%s.family_link_cov" % item_id)
    _as_bool(record.get("collapse_01"), "%s.collapse_01" % item_id)

    if "scoring_mode" in record and record["scoring_mode"] not in SCORING_MODES:
        raise ActiveHybridV3Error("%s.scoring_mode must be one of %s." % (item_id, SCORING_MODES))

    _as_float(record.get("delta_canon_logit"), "%s.delta_canon_logit" % item_id)
    if "se_delta_stat_logit" in record:
        se_stat = _as_float(record["se_delta_stat_logit"], "%s.se_delta_stat_logit" % item_id)
        if se_stat < 0.0:
            raise ActiveHybridV3Error("%s.se_delta_stat_logit must be >= 0." % item_id)
    se_total = _as_float(record.get("se_delta_total_logit"), "%s.se_delta_total_logit" % item_id)
    if se_total < 0.0:
        raise ActiveHybridV3Error("%s.se_delta_total_logit must be >= 0." % item_id)

    if "tau_canon_logits" in record and record["tau_canon_logits"] is not None:
        taus = record["tau_canon_logits"]
        if not isinstance(taus, list) or not all(
            not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(float(v))
            for v in taus
        ):
            raise ActiveHybridV3Error("%s.tau_canon_logits must be an array of finite numbers or null." % item_id)

    if "rubric_key_ref" in record and record["rubric_key_ref"] is not None:
        rk = _copy_mapping(record["rubric_key_ref"], "%s.rubric_key_ref" % item_id)
        if rk.get("schema") != RUBRIC_KEY_SCHEMA:
            raise ActiveHybridV3Error("%s.rubric_key_ref.schema must be %s." % (item_id, RUBRIC_KEY_SCHEMA))
        for field in ("probe_id", "variant_id", "surface_domain", "sha256"):
            _require_text(rk.get(field), "%s.rubric_key_ref.%s" % (item_id, field))
        if not _HEX64.match(str(rk["sha256"])):
            raise ActiveHybridV3Error("%s.rubric_key_ref.sha256 must be 64 lowercase hex chars." % item_id)

    if "infit_mnsq" in record:
        if _as_float(record["infit_mnsq"], "%s.infit_mnsq" % item_id) < 0.0:
            raise ActiveHybridV3Error("%s.infit_mnsq must be >= 0." % item_id)
    if "outfit_mnsq" in record:
        if _as_float(record["outfit_mnsq"], "%s.outfit_mnsq" % item_id) < 0.0:
            raise ActiveHybridV3Error("%s.outfit_mnsq must be >= 0." % item_id)
    if "r_ptmea" in record:
        _as_float(record["r_ptmea"], "%s.r_ptmea" % item_id)
    if "fit_pass_t2600u" in record:
        _as_bool(record["fit_pass_t2600u"], "%s.fit_pass_t2600u" % item_id)

    if record.get("mcpk_item") is not None:
        _as_float(record["mcpk_item"], "%s.mcpk_item" % item_id)
    _copy_mapping(record.get("mcpk_item_components"), "%s.mcpk_item_components" % item_id)

    if "q3_neighbors" in record and not isinstance(record["q3_neighbors"], list):
        raise ActiveHybridV3Error("%s.q3_neighbors must be an array." % item_id)

    status = record.get("admissibility_status")
    if status not in ADMISSIBILITY_STATUSES:
        raise ActiveHybridV3Error(
            "%s.admissibility_status must be one of %s, got %r."
            % (item_id, ADMISSIBILITY_STATUSES, status)
        )
    if "admissibility_flags" in record:
        flags = record["admissibility_flags"]
        if not isinstance(flags, list) or not all(isinstance(f, str) for f in flags):
            raise ActiveHybridV3Error("%s.admissibility_flags must be an array of strings." % item_id)

    return dict(record)


def validate_active_hybrid_v3(doc: Mapping[str, Any]) -> dict:
    """Validate the full Active MHC v3.0 Hybrid bank document."""
    if not isinstance(doc, Mapping):
        raise ActiveHybridV3Error("The Active v3.0 Hybrid pack is not a JSON object.")
    if doc.get("schema") != SCHEMA:
        raise ActiveHybridV3Error("schema must be %s." % SCHEMA)
    if doc.get("item_schema") != ITEM_SCHEMA:
        raise ActiveHybridV3Error("item_schema must be %s." % ITEM_SCHEMA)
    if doc.get("artifact_id") != ARTIFACT_ID:
        raise ActiveHybridV3Error("artifact_id must be %s." % ARTIFACT_ID)
    if doc.get("license") != LICENSE:
        raise ActiveHybridV3Error("license must be Apache-2.0.")
    if doc.get("patent_notice") != PATENT_NOTICE:
        raise ActiveHybridV3Error("patent_notice must be Patent pending.")
    if doc.get("scale") != SCALE_ID:
        raise ActiveHybridV3Error("scale must be mhc.")

    ruler = _copy_mapping(doc.get("canonical_ruler"), "canonical_ruler")
    boundaries = _copy_mapping(ruler.get("boundaries"), "canonical_ruler.boundaries")
    if not boundaries:
        raise ActiveHybridV3Error("canonical_ruler.boundaries must be non-empty.")

    linking_raw = _copy_mapping(doc.get("family_scale_linking"), "family_scale_linking")
    linking = {
        "a_B": _as_float(linking_raw.get("a_B"), "family_scale_linking.a_B"),
        "se_a_B": _as_float(linking_raw.get("se_a_B"), "family_scale_linking.se_a_B"),
        "c_B": _as_float(linking_raw.get("c_B"), "family_scale_linking.c_B"),
        "se_c_B": _as_float(linking_raw.get("se_c_B"), "family_scale_linking.se_c_B"),
        "cov_a_c": _as_float(linking_raw.get("cov_a_c"), "family_scale_linking.cov_a_c"),
    }
    if linking["a_B"] <= 0.0:
        raise ActiveHybridV3Error("family_scale_linking.a_B must be > 0.")

    unidim = _copy_mapping(doc.get("unidimensionality"), "unidimensionality")
    gates = _copy_mapping(doc.get("gates_summary"), "gates_summary")
    replay = _copy_mapping(doc.get("cat_efficiency_replay"), "cat_efficiency_replay")

    cert_ids = doc.get("certified_strict_hybrid_item_ids")
    if (
        not isinstance(cert_ids, list)
        or len(cert_ids) != EXPECTED_CERTIFIED_STRICT_COUNT
        or not all(isinstance(x, str) and x for x in cert_ids)
    ):
        raise ActiveHybridV3Error(
            "certified_strict_hybrid_item_ids must contain %d item IDs."
            % EXPECTED_CERTIFIED_STRICT_COUNT
        )

    t1_raw = doc.get("tier1_bars_anchors")
    if not isinstance(t1_raw, list) or len(t1_raw) != EXPECTED_TIER1_COUNT:
        raise ActiveHybridV3Error(
            "tier1_bars_anchors must contain %d entries." % EXPECTED_TIER1_COUNT
        )
    t2_raw = doc.get("tier2_pathA_probes")
    if not isinstance(t2_raw, list) or len(t2_raw) != EXPECTED_TIER2_COUNT:
        raise ActiveHybridV3Error(
            "tier2_pathA_probes must contain %d entries." % EXPECTED_TIER2_COUNT
        )

    seen: set[str] = set()
    tier1 = []
    for raw in t1_raw:
        item = validate_active_hybrid_v2_item(raw)
        if item["item_family"] != "bars_full_range" or item.get("tier") != 1:
            raise ActiveHybridV3Error("%s must be a Tier 1 bars_full_range anchor." % item["item_id"])
        if item["item_id"] in seen:
            raise ActiveHybridV3Error("Duplicate item_id %s." % item["item_id"])
        seen.add(item["item_id"])
        tier1.append(item)

    tier2 = []
    for raw in t2_raw:
        item = validate_active_hybrid_v2_item(raw)
        if item["item_family"] != "path_a_stage_pcm" or item.get("tier") != 2:
            raise ActiveHybridV3Error("%s must be a Tier 2 path_a_stage_pcm probe." % item["item_id"])
        if item["item_id"] in seen:
            raise ActiveHybridV3Error("Duplicate item_id %s." % item["item_id"])
        seen.add(item["item_id"])
        tier2.append(item)

    for cid in cert_ids:
        if cid not in seen:
            raise ActiveHybridV3Error("certified_strict_hybrid_item_ids entry %s is missing." % cid)

    return {
        "schema": SCHEMA,
        "item_schema": ITEM_SCHEMA,
        "artifact_id": ARTIFACT_ID,
        "license": LICENSE,
        "patent_notice": PATENT_NOTICE,
        "scale": SCALE_ID,
        "created_at": doc.get("created_at"),
        "canonical_ruler": ruler,
        "family_scale_linking": linking,
        "unidimensionality": unidim,
        "gates_summary": gates,
        "cat_efficiency_replay": replay,
        "certified_strict_hybrid_item_ids": list(cert_ids),
        "tier1_bars_anchors": tier1,
        "tier2_pathA_probes": tier2,
        "tier1_count": EXPECTED_TIER1_COUNT,
        "tier2_count": EXPECTED_TIER2_COUNT,
        "certified_strict_count": EXPECTED_CERTIFIED_STRICT_COUNT,
        "sha256": None,
    }


def load_active_hybrid_v3(path=None, *, root=None, required: bool = True, check_sha256: bool = True):
    """Load and validate the sealed Active MHC v3.0 Hybrid pack."""
    global _CACHE
    use_cache = path is None and root is None and _PATH_OVERRIDE is None and check_sha256
    if use_cache and _CACHE is not None:
        return _CACHE
    target = Path(path) if path is not None else default_active_hybrid_v3_path(root)
    if not target.is_file():
        if required:
            raise ActiveHybridV3Error("The Active MHC v3.0 Hybrid pack file is missing.")
        return None
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if check_sha256 and digest != SHIPPED_SHA256:
        raise ActiveHybridV3Error("The Active MHC v3.0 Hybrid pack sha256 does not match.")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ActiveHybridV3Error("The Active MHC v3.0 Hybrid pack file could not be read.") from exc
    pack = validate_active_hybrid_v3(doc)
    pack["sha256"] = digest
    pack["path"] = str(target)
    if use_cache:
        _CACHE = pack
    return pack


def canonical_ruler(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    return dict(loaded["canonical_ruler"])


def family_scale_linking(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    return dict(loaded["family_scale_linking"])


def unidimensionality(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    return dict(loaded["unidimensionality"])


def gates_summary(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    return dict(loaded["gates_summary"])


def cat_efficiency_replay(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    return dict(loaded["cat_efficiency_replay"])


def certified_strict_hybrid_item_ids(pack=None) -> list:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    return list(loaded["certified_strict_hybrid_item_ids"])


def tier1_bars_anchors(pack=None) -> list:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    return list(loaded["tier1_bars_anchors"])


def tier2_pathA_probes(pack=None) -> list:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    return list(loaded["tier2_pathA_probes"])


def qa_disclosure(pack=None) -> str:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    link = loaded["family_scale_linking"]
    return (
        "Active MHC v3.0 Hybrid bank pairs %d Tier 1 BARS anchors with %d Tier 2 "
        "Path A 0/1/2 probes (%d strict audited hybrid items) linked on the "
        "canonical MHC ruler via family scale a_B=%.4f (SE %.4f) and shift "
        "c_B=%+.4f (SE %.4f). Active MHC v1 stays the deployed active pack. "
        "MCpk values are ranking indices, not a credential."
        % (
            loaded["tier1_count"],
            loaded["tier2_count"],
            loaded["certified_strict_count"],
            link["a_B"],
            link["se_a_B"],
            link["c_B"],
            link["se_c_B"],
        )
    )


def public_config_view(pack=None) -> dict:
    loaded = pack if pack is not None else load_active_hybrid_v3()
    return {
        "present": True,
        "schema": loaded["schema"],
        "item_schema": loaded["item_schema"],
        "artifact_id": loaded["artifact_id"],
        "license": loaded["license"],
        "patent_notice": loaded["patent_notice"],
        "scale": loaded["scale"],
        "sha256": loaded.get("sha256") or SHIPPED_SHA256,
        "schema_sha256": SHIPPED_SCHEMA_SHA256,
        "tier1_count": loaded["tier1_count"],
        "tier2_count": loaded["tier2_count"],
        "certified_strict_count": loaded["certified_strict_count"],
        "family_scale_linking": dict(loaded["family_scale_linking"]),
        "gates_summary": dict(loaded["gates_summary"]),
        "scope_boundary": SCOPE_BOUNDARY,
        "qa_disclosure": qa_disclosure(loaded),
        "unsigned_note": UNSIGNED_NOTE,
        "scoring_note": (
            "Shipped beside Active MHC v1 as an additive exploratory hybrid bank. "
            "Oct 25 scoring and Active MHC v1 stay unchanged."
        ),
    }
