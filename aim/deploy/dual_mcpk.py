# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Additive Dual MCpk (Judge MCpk + Item MCpk) engine and .aimpack schema support.

Implements:
1. Hard Admissibility Gate under the standing Rasch fit ruling (high MnSq > 1.50
   rejected; low MnSq < 0.50 acceptable and unpenalized).
2. Closed-form Item MCpk (MCpk_item) capability calculator with partial-component
   tagging (MCPK_PARTIAL).
3. Minimal additive .aimpack Dual MCpk item metadata schema loader & validator,
   backward-compatible with existing MHC packs.
4. Dual routing selector (Hypothesis Testing at theta_cut and Maximum Information
   at theta_hat) with the 95% effective Fisher information tie-break band,
   stateful pairwise Q3 exclusion and information discount, F1-F6 facet balance,
   disjoint-judge pairing with canonical Judge MCpk, and Active CAT top-K plus
   isomorphic-twin exposure control.
5. Psychometric stopping rules (combined CI clearing theta_cut, SE target, SPRT)
   plus optional per-measurement USD cost and latency ceilings with HELD /
   UNDETERMINED disclosure.

Pure offline module: zero network calls, zero telemetry, zero hardcoded vendor
prices. MCpk_item and Judge MCpk are ranking indices, never credentials.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from aim.deploy.multi_item_adaptive import (
    fisher_information as pcm_fisher_information,
    item_judge_thresholds,
    pcm_category_probs,
)

# ---------------------------------------------------------------------------
# Constants (Dual MCpk specification v1)
# ---------------------------------------------------------------------------
SCHEMA_ID = "xlnc.aimpack.dual_mcpk_item.v1"
SCHEMA_RELATIVE_PATH = Path("data") / "schemas" / "aimpack_dual_mcpk_item_schema.json"
SHIPPED_SCHEMA_SHA256 = "3080479824ad97e73e0f310eebc589ec1d247b922d84628ef610184a6fb5c858"
LICENSE = "Apache-2.0"

T_DELTA_LOGIT = 0.50
LIMIT_HIGH_MNSQ = 1.50
LN_1_5 = math.log(LIMIT_HIGH_MNSQ)
LOW_MNSQ_REFERENCE = 0.50
LIMIT_DIF_LOGIT = 0.30
LIMIT_CIV_LOGIT = 0.25
LIMIT_Q3 = 0.25
FLOOR_MCPK_ITEM = 0.0
DIF_P_SIG = 0.01
PTMEA_OPERATIONAL_FLOOR = 0.30

Z_95 = 1.959963984540054
Z_99 = 2.5758293035489004

PROXIMITY_INFO_FRACTION = 0.95
PROXIMITY_DELTA_LOGIT = 0.29103515176597694
DEFAULT_ACTIVE_TOP_K = 3

COMPONENT_ORDER = (
    "c_loc",
    "c_fit_infit",
    "c_fit_outfit",
    "c_dif",
    "c_civ",
    "c_q3",
)

FACET_IDS = ("F1", "F2", "F3", "F4", "F5", "F6", "ANCHOR", "UNMAPPED")
CORE_FACETS = ("F1", "F2", "F3", "F4", "F5", "F6")
FACET_BASES = ("authored", "inferred")
ADMISSIBILITY_STATUSES = ("ADMISSIBLE", "NOT_ADMISSIBLE", "HELD")
#: Pack-level status used by the sealed Passive Narrow-Band MHC pack v3.0 for an
#: item whose Item MCpk margin is negative and disclosed. It is not part of the
#: sealed schema enum; the loader accepts it only as a domain route-around item.
STATUS_DISCLOSED_NON_ZERO_MARGIN = "DISCLOSED_NON_ZERO_MARGIN"
PACK_DISCLOSED_STATUSES = (STATUS_DISCLOSED_NON_ZERO_MARGIN,)
DOMAIN_ROUTE_AROUND = "route_around_domain"

STATUS_ADMISSIBLE = "ADMISSIBLE"
STATUS_NOT_ADMISSIBLE = "NOT_ADMISSIBLE"
STATUS_HELD = "HELD"

MODE_HYPOTHESIS_TESTING = "hypothesis_testing"
MODE_CLASSIFICATION = "classification"
MODE_MAXIMUM_INFORMATION = "maximum_information"
MODE_ESTIMATION = "estimation"

STOP_STATUS_DECIDED = "DECIDED"
STOP_STATUS_CONTINUE = "CONTINUE"
STOP_STATUS_HELD = "HELD"
STOP_STATUS_UNDETERMINED = "UNDETERMINED"

FLAG_MCPK_PARTIAL = "MCPK_PARTIAL"
FLAG_MCPK_NOT_ESTIMABLE = "MCPK_NOT_ESTIMABLE"
FLAG_FIT_SD_FALLBACK = "FIT_SD_FALLBACK"
FLAG_Q3_NA = "Q3_NA"
FLAG_LOW_PTMEA_DISCLOSED = "LOW_PTMEA_DISCLOSED"
FLAG_DIF_P_NOT_STORED = "DIF_P_NOT_STORED"
FLAG_DIF_MAG_NOT_SIG = "DIF_MAGNITUDE_GT_0_30_NOT_SIG_DISCLOSE"
FLAG_DIF_MAG_P_NOT_STORED = "DIF_MAGNITUDE_GT_0_30_P_NOT_STORED"

FAIL_HIGH_MNSQ = "HIGH_MNSQ_GT_1_50"
FAIL_Q3 = "Q3_GT_0_25"
FAIL_PCA = "PCA_MULTIDIMENSIONAL_CONTRAST"
FAIL_DIF_SIG = "DIF_GT_0_30_AND_SIG"
FAIL_DIF_P_NOT_STORED = "DIF_MAGNITUDE_GT_0_30_P_NOT_STORED"
FAIL_CIV = "CIV_GT_0_25"
FAIL_PTMEA = "PTMEA_LE_0"
FAIL_MCPK_LT_ZERO = "MCPK_ITEM_LT_0"


class DualMcpkError(ValueError):
    """Base error for Dual MCpk validation and routing."""


class DualMcpkSchemaError(DualMcpkError):
    """Raised when a .aimpack Dual MCpk item record violates the schema."""


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _opt_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    if not _is_finite_number(value):
        return None
    return float(value)


def _opt_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


# ---------------------------------------------------------------------------
# Section 1 & 2: Closed-form MCpk_item Calculator & Hard Admissibility Gate
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ItemMetrics:
    """Calibrated item or probe metrics used to evaluate MCpk_item and admissibility."""

    item_id: str
    se_delta_i: Optional[float] = None
    infit_mnsq: Optional[float] = None
    outfit_mnsq: Optional[float] = None
    sd_ln_infit: Optional[float] = None
    sd_ln_outfit: Optional[float] = None
    n_obs_fit: Optional[int] = None
    dif_worst_abs_delta: Optional[float] = None
    dif_worst_se: Optional[float] = None
    dif_worst_p: Optional[float] = None
    civ_worst_abs_delta: Optional[float] = None
    civ_worst_se: Optional[float] = None
    q3_ref: Optional[float] = None
    q3_n_units: Optional[int] = None
    r_ptmea: Optional[float] = None
    pca_multidimensional_flag: bool = False


@dataclass(frozen=True)
class McpkItemResult:
    """Closed-form MCpk_item components, composite index, and admissibility decision."""

    item_id: str
    mcpk_item: Optional[float]
    components: Mapping[str, Optional[float]]
    binding_part: Optional[str]
    missing_parts: tuple[str, ...]
    hard_gate_fails: tuple[str, ...]
    admissibility_status: str
    admissibility_flags: tuple[str, ...]
    dif_flag: Optional[str] = None
    low_mnsq_below_0_50: bool = False

    def to_metadata_components(self, *, decimals: Optional[int] = 4) -> dict[str, Any]:
        """Return a dict matching the .aimpack mcpk_item_components schema."""
        def _fmt(val: Optional[float]) -> Optional[float]:
            if val is None:
                return None
            return round(val, decimals) if decimals is not None else val

        out: dict[str, Any] = {k: _fmt(self.components.get(k)) for k in COMPONENT_ORDER}
        out["binding_part"] = self.binding_part
        out["missing_parts"] = list(self.missing_parts)
        return out


def compute_c_loc(
    se_delta_i: Optional[float],
    *,
    t_delta: float = T_DELTA_LOGIT,
) -> Optional[float]:
    """Location precision component: T_delta / (3 * se_delta_i)."""
    se = _opt_float(se_delta_i)
    if se is None or se <= 0.0:
        return None
    return float(t_delta) / (3.0 * se)


def compute_c_fit_one_sided(
    mnsq: Optional[float],
    sd_ln: Optional[float],
    *,
    n_obs: Optional[int] = None,
) -> tuple[Optional[float], bool]:
    """One-sided high-MnSq fit component: (ln 1.5 - max(ln MnSq, 0)) / (3 * sd).

    Low MnSq (<= 1.0, including < 0.50) has max(ln MnSq, 0) == 0 and is never
    penalized. When sd_ln is absent, falls back to sqrt(2 / n_obs) if n_obs > 0.
    Returns (component_value, used_fallback_sd).
    """
    m = _opt_float(mnsq)
    if m is None or m <= 0.0:
        return None, False
    sd = _opt_float(sd_ln)
    used_fallback = False
    if sd is None or sd <= 0.0:
        n = _opt_int(n_obs)
        if n is None or n <= 0:
            return None, False
        sd = math.sqrt(2.0 / float(n))
        used_fallback = True
    excess = max(math.log(m), 0.0)
    return (LN_1_5 - excess) / (3.0 * sd), used_fallback


def compute_c_dif(
    dif_worst_abs_delta: Optional[float],
    dif_worst_se: Optional[float],
    *,
    limit: float = LIMIT_DIF_LOGIT,
) -> Optional[float]:
    """DIF invariance component: (0.30 - |delta_DIF_worst|) / (3 * se_DIF_worst)."""
    delta = _opt_float(dif_worst_abs_delta)
    se = _opt_float(dif_worst_se)
    if delta is None or se is None or se <= 0.0:
        return None
    return (float(limit) - abs(delta)) / (3.0 * se)


def compute_c_civ(
    civ_worst_abs_delta: Optional[float],
    civ_worst_se: Optional[float],
    *,
    limit: float = LIMIT_CIV_LOGIT,
) -> Optional[float]:
    """CIV invariance component: (0.25 - |delta_CIV_worst|) / (3 * se_CIV_worst)."""
    delta = _opt_float(civ_worst_abs_delta)
    se = _opt_float(civ_worst_se)
    if delta is None or se is None or se <= 0.0:
        return None
    return (float(limit) - abs(delta)) / (3.0 * se)


def compute_c_q3(
    q3_ref: Optional[float],
    q3_n_units: Optional[int],
    *,
    limit: float = LIMIT_Q3,
) -> Optional[float]:
    """Local-independence component: (0.25 - q3_pos) / (3 * se_q3)."""
    q3 = _opt_float(q3_ref)
    n_units = _opt_int(q3_n_units)
    if q3 is None or n_units is None or n_units <= 1:
        return None
    q3_pos = max(q3, 0.0)
    if q3_pos >= 1.0:
        return None
    se_q3 = (1.0 - q3_pos * q3_pos) / math.sqrt(float(n_units - 1))
    if se_q3 <= 0.0:
        return None
    return (float(limit) - q3_pos) / (3.0 * se_q3)


def _metrics_from_mapping(data: Mapping[str, Any]) -> ItemMetrics:
    dif_abs = data.get("dif_worst_abs_delta")
    if dif_abs is None:
        dif_abs = data.get("iso_worst_abs_delta")
    dif_se = data.get("dif_worst_se")
    if dif_se is None:
        dif_se = data.get("iso_worst_se")
    civ_obj = data.get("civ")
    civ_abs = data.get("civ_worst_abs_delta")
    civ_se = data.get("civ_worst_se")
    if isinstance(civ_obj, Mapping):
        if civ_abs is None:
            civ_abs = civ_obj.get("worst_abs_delta") or civ_obj.get("abs_delta")
        if civ_se is None:
            civ_se = civ_obj.get("worst_se") or civ_obj.get("se")
    r_ptmea = data.get("r_ptmea")
    if r_ptmea is None:
        r_ptmea = data.get("discrimination_r")
    return ItemMetrics(
        item_id=str(data.get("item_id", "")),
        se_delta_i=_opt_float(data.get("se_delta_i")),
        infit_mnsq=_opt_float(data.get("infit_mnsq")),
        outfit_mnsq=_opt_float(data.get("outfit_mnsq")),
        sd_ln_infit=_opt_float(data.get("sd_ln_infit")),
        sd_ln_outfit=_opt_float(data.get("sd_ln_outfit")),
        n_obs_fit=_opt_int(data.get("n_obs_fit")),
        dif_worst_abs_delta=_opt_float(dif_abs),
        dif_worst_se=_opt_float(dif_se),
        dif_worst_p=_opt_float(data.get("dif_worst_p")),
        civ_worst_abs_delta=_opt_float(civ_abs),
        civ_worst_se=_opt_float(civ_se),
        q3_ref=_opt_float(data.get("q3_ref")),
        q3_n_units=_opt_int(data.get("q3_n_units")),
        r_ptmea=_opt_float(r_ptmea),
        pca_multidimensional_flag=bool(data.get("pca_multidimensional_flag", False)),
    )


def evaluate_item_mcpk(metrics: ItemMetrics | Mapping[str, Any]) -> McpkItemResult:
    """Compute exact closed-form MCpk_item and apply the Hard Admissibility Gate."""
    m = metrics if isinstance(metrics, ItemMetrics) else _metrics_from_mapping(metrics)

    c_loc = compute_c_loc(m.se_delta_i)
    c_fit_infit, infit_fb = compute_c_fit_one_sided(
        m.infit_mnsq, m.sd_ln_infit, n_obs=m.n_obs_fit
    )
    c_fit_outfit, outfit_fb = compute_c_fit_one_sided(
        m.outfit_mnsq, m.sd_ln_outfit, n_obs=m.n_obs_fit
    )
    c_dif = compute_c_dif(m.dif_worst_abs_delta, m.dif_worst_se)
    c_civ = compute_c_civ(m.civ_worst_abs_delta, m.civ_worst_se)
    c_q3 = compute_c_q3(m.q3_ref, m.q3_n_units)

    components: dict[str, Optional[float]] = {
        "c_loc": c_loc,
        "c_fit_infit": c_fit_infit,
        "c_fit_outfit": c_fit_outfit,
        "c_dif": c_dif,
        "c_civ": c_civ,
        "c_q3": c_q3,
    }

    finite_parts = [(k, v) for k, v in components.items() if v is not None]
    missing_parts = tuple(k for k in COMPONENT_ORDER if components[k] is None)

    flags: list[str] = []
    if infit_fb or outfit_fb:
        flags.append(FLAG_FIT_SD_FALLBACK)
    if m.q3_ref is None:
        flags.append(FLAG_Q3_NA)

    if finite_parts:
        binding_part, mcpk_item = min(finite_parts, key=lambda kv: kv[1])
        if missing_parts:
            flags.append(FLAG_MCPK_PARTIAL)
    else:
        binding_part = None
        mcpk_item = None
        flags.append(FLAG_MCPK_NOT_ESTIMABLE)

    # Hard Admissibility Gate (Section 1)
    hard_fails: list[str] = []
    dif_flag: Optional[str] = None
    hold_reasons: list[str] = []

    infit = _opt_float(m.infit_mnsq)
    outfit = _opt_float(m.outfit_mnsq)
    low_mnsq = bool(
        (infit is not None and infit < LOW_MNSQ_REFERENCE)
        or (outfit is not None and outfit < LOW_MNSQ_REFERENCE)
    )
    if (infit is not None and infit > LIMIT_HIGH_MNSQ) or (
        outfit is not None and outfit > LIMIT_HIGH_MNSQ
    ):
        hard_fails.append(FAIL_HIGH_MNSQ)

    q3_val = _opt_float(m.q3_ref)
    if q3_val is not None and q3_val > LIMIT_Q3:
        hard_fails.append(FAIL_Q3)

    if m.pca_multidimensional_flag:
        hard_fails.append(FAIL_PCA)

    dif_abs = _opt_float(m.dif_worst_abs_delta)
    if dif_abs is not None and abs(dif_abs) > LIMIT_DIF_LOGIT:
        dif_p = _opt_float(m.dif_worst_p)
        if dif_p is not None:
            if dif_p < DIF_P_SIG:
                hard_fails.append(FAIL_DIF_SIG)
            else:
                dif_flag = FLAG_DIF_MAG_NOT_SIG
                flags.append(FLAG_DIF_MAG_NOT_SIG)
        else:
            dif_flag = FLAG_DIF_MAG_P_NOT_STORED
            flags.append(FLAG_DIF_P_NOT_STORED)
            flags.append(FLAG_DIF_MAG_P_NOT_STORED)
            if c_dif is not None and c_dif < FLOOR_MCPK_ITEM:
                hard_fails.append(FAIL_DIF_P_NOT_STORED)
            else:
                hold_reasons.append(FLAG_DIF_P_NOT_STORED)

    civ_abs = _opt_float(m.civ_worst_abs_delta)
    if civ_abs is not None and abs(civ_abs) > LIMIT_CIV_LOGIT:
        hard_fails.append(FAIL_CIV)

    r_ptmea = _opt_float(m.r_ptmea)
    if r_ptmea is not None:
        if r_ptmea <= 0.0:
            hard_fails.append(FAIL_PTMEA)
        elif r_ptmea < PTMEA_OPERATIONAL_FLOOR:
            flags.append(FLAG_LOW_PTMEA_DISCLOSED)

    if mcpk_item is None:
        hold_reasons.append(FLAG_MCPK_NOT_ESTIMABLE)
    elif mcpk_item < FLOOR_MCPK_ITEM:
        if not hard_fails:
            hard_fails.append(FAIL_MCPK_LT_ZERO)

    if hard_fails:
        status = STATUS_NOT_ADMISSIBLE
    elif hold_reasons:
        status = STATUS_HELD
    else:
        status = STATUS_ADMISSIBLE

    return McpkItemResult(
        item_id=m.item_id,
        mcpk_item=mcpk_item,
        components=components,
        binding_part=binding_part,
        missing_parts=missing_parts,
        hard_gate_fails=tuple(hard_fails),
        admissibility_status=status,
        admissibility_flags=tuple(dict.fromkeys(flags)),
        dif_flag=dif_flag,
        low_mnsq_below_0_50=low_mnsq,
    )


# ---------------------------------------------------------------------------
# Section 5: Additive .aimpack JSON Schema Loader & Validator
# ---------------------------------------------------------------------------
def default_schema_path(root: Optional[Path] = None) -> Path:
    base = _repo_root() if root is None else Path(root)
    return base / SCHEMA_RELATIVE_PATH


def load_dual_mcpk_item_schema(
    path: Optional[Path] = None,
    *,
    verify_sha256: bool = True,
) -> dict[str, Any]:
    """Load and optionally SHA-256 verify the additive Dual MCpk item JSON schema."""
    target = default_schema_path() if path is None else Path(path)
    raw = target.read_bytes()
    if verify_sha256:
        digest = hashlib.sha256(raw).hexdigest()
        if digest != SHIPPED_SCHEMA_SHA256:
            raise DualMcpkSchemaError(
                f"Schema SHA-256 mismatch: expected {SHIPPED_SCHEMA_SHA256}, got {digest}."
            )
    doc = json.loads(raw.decode("utf-8"))
    if not isinstance(doc, dict) or doc.get("$id") != SCHEMA_ID:
        raise DualMcpkSchemaError(f"Schema $id must equal {SCHEMA_ID!r}.")
    return doc


def validate_dual_mcpk_item_metadata(
    record: Mapping[str, Any],
    *,
    allow_pack_disclosed_status: bool = False,
) -> dict[str, Any]:
    """Validate one item metadata record against xlnc.aimpack.dual_mcpk_item.v1.

    With allow_pack_disclosed_status=True, the pack-level status
    DISCLOSED_NON_ZERO_MARGIN is also accepted; every other schema rule is
    unchanged. The sealed schema file itself is not modified.
    """
    if not isinstance(record, Mapping):
        raise DualMcpkSchemaError("Item metadata record must be a JSON object.")

    for req in ("item_id", "facet", "mcpk_item", "admissibility_status", "q3_neighbors"):
        if req not in record:
            raise DualMcpkSchemaError(f"Missing required field: {req!r}.")

    item_id = record["item_id"]
    if not isinstance(item_id, str) or not item_id.strip():
        raise DualMcpkSchemaError("item_id must be a non-empty string.")

    # facet
    facet = record["facet"]
    if not isinstance(facet, Mapping):
        raise DualMcpkSchemaError("facet must be an object.")
    facet_id = facet.get("facet_id")
    if facet_id not in FACET_IDS:
        raise DualMcpkSchemaError(f"facet.facet_id must be one of {FACET_IDS}, got {facet_id!r}.")
    if "facet_name" in facet and not isinstance(facet["facet_name"], str):
        raise DualMcpkSchemaError("facet.facet_name must be a string.")
    if "facet_basis" in facet and facet["facet_basis"] not in FACET_BASES:
        raise DualMcpkSchemaError(f"facet.facet_basis must be one of {FACET_BASES}.")
    if "taxonomy_tags" in facet:
        tags = facet["taxonomy_tags"]
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise DualMcpkSchemaError("facet.taxonomy_tags must be an array of strings.")

    # mcpk_item
    mcpk_item = record["mcpk_item"]
    if mcpk_item is not None and not _is_finite_number(mcpk_item):
        raise DualMcpkSchemaError("mcpk_item must be a finite number or null.")

    # mcpk_item_components (optional)
    if "mcpk_item_components" in record and record["mcpk_item_components"] is not None:
        comps = record["mcpk_item_components"]
        if not isinstance(comps, Mapping):
            raise DualMcpkSchemaError("mcpk_item_components must be an object.")
        for key in COMPONENT_ORDER:
            if key in comps and comps[key] is not None and not _is_finite_number(comps[key]):
                raise DualMcpkSchemaError(f"mcpk_item_components.{key} must be a finite number or null.")
        if "binding_part" in comps and comps["binding_part"] is not None:
            if not isinstance(comps["binding_part"], str):
                raise DualMcpkSchemaError("mcpk_item_components.binding_part must be a string or null.")
        if "missing_parts" in comps:
            mp = comps["missing_parts"]
            if not isinstance(mp, list) or not all(isinstance(x, str) for x in mp):
                raise DualMcpkSchemaError("mcpk_item_components.missing_parts must be an array of strings.")

    # q3_neighbors
    neighbors = record["q3_neighbors"]
    if not isinstance(neighbors, list):
        raise DualMcpkSchemaError("q3_neighbors must be an array.")
    for idx, nb in enumerate(neighbors):
        if not isinstance(nb, Mapping):
            raise DualMcpkSchemaError(f"q3_neighbors[{idx}] must be an object.")
        if not isinstance(nb.get("item_id"), str) or not nb["item_id"].strip():
            raise DualMcpkSchemaError(f"q3_neighbors[{idx}].item_id must be a non-empty string.")
        if not _is_finite_number(nb.get("q3_within")):
            raise DualMcpkSchemaError(f"q3_neighbors[{idx}].q3_within must be a finite number.")
        if "same_boundary" in nb and not isinstance(nb["same_boundary"], bool):
            raise DualMcpkSchemaError(f"q3_neighbors[{idx}].same_boundary must be a boolean.")

    # isomorphic_group_id (optional)
    if "isomorphic_group_id" in record and record["isomorphic_group_id"] is not None:
        if not isinstance(record["isomorphic_group_id"], str):
            raise DualMcpkSchemaError("isomorphic_group_id must be a string or null.")

    # admissibility_status
    status = record["admissibility_status"]
    allowed_statuses = ADMISSIBILITY_STATUSES + (
        PACK_DISCLOSED_STATUSES if allow_pack_disclosed_status else ()
    )
    if status not in allowed_statuses:
        raise DualMcpkSchemaError(
            f"admissibility_status must be one of {allowed_statuses}, got {status!r}."
        )

    # admissibility_flags (optional)
    if "admissibility_flags" in record:
        aflags = record["admissibility_flags"]
        if not isinstance(aflags, list) or not all(isinstance(f, str) for f in aflags):
            raise DualMcpkSchemaError("admissibility_flags must be an array of strings.")

    return dict(record)


def _has_dual_mcpk_fields(entry: Mapping[str, Any]) -> bool:
    return any(
        k in entry
        for k in (
            "mcpk_item",
            "mcpk_item_components",
            "admissibility_status",
            "q3_neighbors",
            "facet",
        )
    )


def _extract_raw_entries(pack_doc: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Extract item/task/probe lists from known .aimpack / MHC pack shapes."""
    for key in ("items", "tasks", "probes", "candidates", "anchors"):
        val = pack_doc.get(key)
        if isinstance(val, list) and all(isinstance(x, Mapping) for x in val):
            if key == "items" or key == "tasks" or key == "probes":
                return list(val)
    # Combined items + anchors if present
    collected: list[Mapping[str, Any]] = []
    for key in ("items", "anchors", "tasks", "probes", "candidates"):
        val = pack_doc.get(key)
        if isinstance(val, list):
            collected.extend(x for x in val if isinstance(x, Mapping))
    return collected


# ---------------------------------------------------------------------------
# Section 3 & 4: Dual Routing Selector, Stateful Runtime Filter, Exposure
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class IsomorphicTwin:
    """Isomorphic surface variant for Active CAT exposure control."""

    surface_id: str
    drift_abs_delta: Optional[float] = None
    passed_drift_gate: Optional[bool] = None

    def is_eligible(self, *, drift_limit: float = LIMIT_DIF_LOGIT) -> bool:
        if self.passed_drift_gate is not None:
            return bool(self.passed_drift_gate)
        if self.drift_abs_delta is None:
            return False
        return abs(float(self.drift_abs_delta)) <= float(drift_limit)


@dataclass(frozen=True)
class JudgeCandidate:
    """Canonical Judge MCpk candidate for disjoint-judge pairing."""

    judge_id: str
    mcpk_judge: float
    available: bool = True
    severity: float = 0.0
    steps: Optional[tuple[float, ...]] = None


@dataclass(frozen=True)
class RoutingItem:
    """Normalized item/probe record for Dual MCpk routing and backward-compatible packs."""

    item_id: str
    delta_i: float
    se_delta_i: float
    mcpk_item: Optional[float]
    admissibility_status: str
    facet_id: str = "UNMAPPED"
    boundary: Optional[str] = None
    q3_neighbors: Mapping[str, float] = field(default_factory=dict)
    isomorphic_group_id: Optional[str] = None
    isomorphic_twins: tuple[IsomorphicTwin, ...] = ()
    admissibility_flags: tuple[str, ...] = ()
    thresholds: Optional[tuple[float, ...]] = None
    has_dual_mcpk_metadata: bool = True
    route_around_domains: tuple[str, ...] = ()
    dif_route_around_facets: tuple[str, ...] = ()
    dif_disclose_facets: tuple[str, ...] = ()

    def q3_with(self, other_item_id: str) -> float:
        val = self.q3_neighbors.get(other_item_id)
        return float(val) if val is not None else 0.0


@dataclass
class SessionState:
    """Stateful measurement session for Q3 filtering, facet balance, and caps."""

    administered_items: list[str] = field(default_factory=list)
    facet_counts: dict[str, int] = field(default_factory=dict)
    judge_facets_scored: dict[str, set[str]] = field(default_factory=dict)
    judge_boundaries_scored: dict[str, set[str]] = field(default_factory=dict)
    administered_isomorphic_groups: set[str] = field(default_factory=set)
    cumulative_cost_usd: float = 0.0
    elapsed_latency_ms: float = 0.0
    valid_calls: int = 0
    failed_calls: int = 0

    def record_administration(
        self,
        item: RoutingItem,
        *,
        judge_id: Optional[str] = None,
        cost_usd: float = 0.0,
        latency_ms: float = 0.0,
        succeeded: bool = True,
    ) -> None:
        """Record an item read. Failed/unavailable reads do not count toward max_calls."""
        self.cumulative_cost_usd += max(float(cost_usd), 0.0)
        self.elapsed_latency_ms += max(float(latency_ms), 0.0)
        if not succeeded:
            self.failed_calls += 1
            return
        self.valid_calls += 1
        if item.item_id not in self.administered_items:
            self.administered_items.append(item.item_id)
        self.facet_counts[item.facet_id] = self.facet_counts.get(item.facet_id, 0) + 1
        if item.isomorphic_group_id:
            self.administered_isomorphic_groups.add(item.isomorphic_group_id)
        if judge_id:
            self.judge_facets_scored.setdefault(judge_id, set()).add(item.facet_id)
            if item.boundary:
                self.judge_boundaries_scored.setdefault(judge_id, set()).add(item.boundary)


@dataclass(frozen=True)
class SelectionResult:
    """Result of one Dual MCpk routing step."""

    item: RoutingItem
    administered_surface_id: str
    judge: Optional[JudgeCandidate]
    raw_information: float
    effective_information: float
    tie_band_item_ids: tuple[str, ...]
    candidate_pool_size: int
    facet_balance_applied: bool
    disjoint_judge_achieved: bool


def route_around_domains_of(entry: Mapping[str, Any]) -> tuple[str, ...]:
    """Domains whose stored domain DIF status is route_around_domain."""
    domain_dif = entry.get("domain_dif")
    if not isinstance(domain_dif, Mapping):
        return ()
    out = []
    for domain, row in domain_dif.items():
        if isinstance(row, Mapping) and row.get("status") == DOMAIN_ROUTE_AROUND:
            out.append(str(domain))
    return tuple(out)


def _string_tuple(value: Any) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        return tuple(str(v) for v in value if isinstance(v, str))
    return ()


def _domain_matches(domain: str, token: str) -> bool:
    if domain == token:
        return True
    # dif_route_around_facets entries may carry a "kind:" prefix.
    return ":" in token and token.split(":", 1)[1] == domain


def routes_around_domain(item: "RoutingItem", domain: Optional[str]) -> bool:
    """True when the item flags the caller's domain for route-around."""
    if domain is None:
        return False
    dom = str(domain)
    tokens = tuple(item.route_around_domains) + tuple(item.dif_route_around_facets)
    return any(_domain_matches(dom, tok) for tok in tokens)


def is_eligible_for_domain(item: "RoutingItem", domain: Optional[str]) -> bool:
    """Routing eligibility.

    No domain: only ADMISSIBLE items. With a domain: ADMISSIBLE items and
    DISCLOSED_NON_ZERO_MARGIN items, minus any item that flags that domain in
    its route_around_domain statuses or dif_route_around_facets.
    """
    if routes_around_domain(item, domain):
        return False
    if item.admissibility_status == STATUS_ADMISSIBLE:
        return True
    return (
        domain is not None
        and item.admissibility_status == STATUS_DISCLOSED_NON_ZERO_MARGIN
    )


def extract_dual_mcpk_pack_items(
    pack_doc: Mapping[str, Any],
    *,
    strict: bool = False,
    allow_pack_disclosed_status: bool = False,
) -> list[RoutingItem]:
    """Load items from a .aimpack / MHC pack with additive Dual MCpk support.

    Backward-compatible: existing MHC packs without Dual MCpk fields load cleanly
    with has_dual_mcpk_metadata=False unless strict=True.
    """
    entries = _extract_raw_entries(pack_doc)
    items: list[RoutingItem] = []
    for entry in entries:
        item_id = str(entry.get("item_id") or entry.get("task_id") or entry.get("id") or "")
        delta_i = _opt_float(entry.get("delta_i"))
        if delta_i is None:
            delta_i = _opt_float(entry.get("difficulty_logit"))
        if delta_i is None:
            delta_i = 0.0
        se_delta_i = _opt_float(entry.get("se_delta_i"))
        if se_delta_i is None:
            se_delta_i = 0.0
        boundary = entry.get("target_boundary") or entry.get("boundary") or entry.get("target_level")
        boundary_str = str(boundary) if boundary is not None else None

        if _has_dual_mcpk_fields(entry):
            validated = validate_dual_mcpk_item_metadata(
                entry, allow_pack_disclosed_status=allow_pack_disclosed_status
            )
            q3_map = {
                str(nb["item_id"]): float(nb["q3_within"])
                for nb in validated["q3_neighbors"]
            }
            facet_id = str(validated["facet"]["facet_id"])
            mcpk_val = _opt_float(validated["mcpk_item"])
            status = str(validated["admissibility_status"])
            iso_group = validated.get("isomorphic_group_id")
            aflags = tuple(validated.get("admissibility_flags", ()))
            items.append(
                RoutingItem(
                    item_id=str(validated["item_id"]),
                    delta_i=delta_i,
                    se_delta_i=se_delta_i,
                    mcpk_item=mcpk_val,
                    admissibility_status=status,
                    facet_id=facet_id,
                    boundary=boundary_str,
                    q3_neighbors=q3_map,
                    isomorphic_group_id=iso_group,
                    admissibility_flags=aflags,
                    has_dual_mcpk_metadata=True,
                    route_around_domains=route_around_domains_of(entry),
                    dif_route_around_facets=_string_tuple(entry.get("dif_route_around_facets")),
                    dif_disclose_facets=_string_tuple(entry.get("dif_disclose_facets")),
                )
            )
        else:
            if strict:
                raise DualMcpkSchemaError(
                    f"Item {item_id!r} lacks required Dual MCpk metadata fields."
                )
            if not item_id:
                continue
            legacy_status = str(entry.get("status") or entry.get("admission_status") or "")
            if legacy_status in ("Q3_PRUNED", "REJECTED", "ANCHOR_UNDERFIT_DISCLOSED"):
                status = STATUS_NOT_ADMISSIBLE
            else:
                status = STATUS_ADMISSIBLE
            items.append(
                RoutingItem(
                    item_id=item_id,
                    delta_i=delta_i,
                    se_delta_i=se_delta_i,
                    mcpk_item=None,
                    admissibility_status=status,
                    facet_id="UNMAPPED",
                    boundary=boundary_str,
                    q3_neighbors={},
                    isomorphic_group_id=None,
                    admissibility_flags=(),
                    has_dual_mcpk_metadata=False,
                )
            )
    return items


def load_aimpack_with_dual_mcpk(
    path_or_doc: Path | str | Mapping[str, Any],
    *,
    strict: bool = False,
    allow_pack_disclosed_status: bool = False,
) -> list[RoutingItem]:
    """Load and normalize Dual MCpk items from a JSON file path or parsed dict."""
    if isinstance(path_or_doc, Mapping):
        doc = path_or_doc
    else:
        doc = json.loads(Path(path_or_doc).read_text(encoding="utf-8"))
    if not isinstance(doc, Mapping):
        raise DualMcpkSchemaError("Pack document must be a JSON object.")
    return extract_dual_mcpk_pack_items(
        doc, strict=strict, allow_pack_disclosed_status=allow_pack_disclosed_status
    )


def item_fisher_information(
    item: RoutingItem,
    theta: float,
    *,
    thresholds: Optional[Sequence[float]] = None,
    judge_steps: Optional[Sequence[float]] = None,
    judge_severity: float = 0.0,
) -> float:
    """Fisher information I_i(theta) under PCM (if thresholds/steps given) or Rasch."""
    if thresholds is not None:
        return pcm_fisher_information(theta, thresholds)
    if item.thresholds is not None:
        return pcm_fisher_information(theta, item.thresholds)
    if judge_steps is not None:
        th = item_judge_thresholds(judge_steps, judge_severity, item.delta_i)
        return pcm_fisher_information(theta, th)
    # Dichotomous Rasch fallback: p * (1 - p)
    diff = float(theta) - float(item.delta_i)
    if diff >= 0.0:
        z = math.exp(-diff)
        p = 1.0 / (1.0 + z)
    else:
        z = math.exp(diff)
        p = z / (1.0 + z)
    return max(p * (1.0 - p), 0.0)


def _pairwise_q3(
    item: RoutingItem,
    administered_id: str,
    item_index: Mapping[str, RoutingItem],
) -> float:
    if administered_id in item.q3_neighbors:
        return float(item.q3_neighbors[administered_id])
    other = item_index.get(administered_id)
    if other is not None and item.item_id in other.q3_neighbors:
        return float(other.q3_neighbors[item.item_id])
    return 0.0


def effective_fisher_information(
    raw_info: float,
    item: RoutingItem,
    administered_items: Sequence[str],
    *,
    item_index: Optional[Mapping[str, RoutingItem]] = None,
) -> float:
    """Discount Fisher information for within-judge residual dependence:

        I_eff_i(theta) = I_i(theta) / (1 + sum_{j in S_t} max(Q3_within(i, j), 0))
    """
    idx = item_index or {}
    q3_sum = math.fsum(
        max(_pairwise_q3(item, prev_id, idx), 0.0)
        for prev_id in administered_items
    )
    return float(raw_info) / (1.0 + q3_sum)


def select_disjoint_judge(
    item: RoutingItem,
    judges: Sequence[JudgeCandidate],
    session: SessionState,
) -> tuple[Optional[JudgeCandidate], bool]:
    """Pair item with highest-MCpk available judge not yet paired with same facet/boundary.

    Unavailable judges are skipped and never counted toward call caps.
    Returns (selected_judge, disjoint_achieved).
    """
    available = [j for j in judges if j.available and _is_finite_number(j.mcpk_judge)]
    if not available:
        return None, False
    ranked = sorted(available, key=lambda j: (-float(j.mcpk_judge), j.judge_id))

    for judge in ranked:
        facets_used = session.judge_facets_scored.get(judge.judge_id, set())
        boundaries_used = session.judge_boundaries_scored.get(judge.judge_id, set())
        same_facet = item.facet_id in facets_used
        same_boundary = item.boundary is not None and item.boundary in boundaries_used
        if not same_facet and not same_boundary:
            return judge, True

    return ranked[0], False


def _choose_surface_id(
    item: RoutingItem,
    *,
    active_cat: bool,
    rng: Optional[random.Random],
) -> str:
    """Draw uniformly from parent and passing isomorphic twins in Active CAT mode."""
    if not active_cat or not item.isomorphic_twins:
        return item.item_id
    passing = [tw.surface_id for tw in item.isomorphic_twins if tw.is_eligible()]
    if not passing:
        return item.item_id
    surfaces = [item.item_id, *passing]
    chooser = rng if rng is not None else random.Random(0)
    return chooser.choice(surfaces)


def select_next_item(
    pool: Sequence[RoutingItem],
    session: SessionState,
    *,
    mode: str = MODE_HYPOTHESIS_TESTING,
    theta_hat: Optional[float] = None,
    theta_cut: Optional[float] = None,
    judges: Optional[Sequence[JudgeCandidate]] = None,
    judge_steps: Optional[Sequence[float]] = None,
    judge_severity: float = 0.0,
    info_band_fraction: float = PROXIMITY_INFO_FRACTION,
    q3_exclusion_limit: float = LIMIT_Q3,
    enforce_facet_balance: bool = True,
    active_cat: bool = False,
    top_k: int = DEFAULT_ACTIVE_TOP_K,
    rng: Optional[random.Random] = None,
    domain: Optional[str] = None,
) -> Optional[SelectionResult]:
    """Select the next (item, surface, judge) using Dual MCpk routing rules.

    domain: optional caller domain. Items flagging that domain in
    route_around_domain or dif_route_around_facets are routed around for it;
    DISCLOSED_NON_ZERO_MARGIN items become eligible for domains they do not flag.

    Modes:
    - hypothesis_testing / classification: targets theta_cut
    - maximum_information / estimation: targets theta_hat
    """
    mode_norm = mode.strip().lower()
    if mode_norm in (MODE_HYPOTHESIS_TESTING, MODE_CLASSIFICATION):
        if theta_cut is None or not _is_finite_number(theta_cut):
            raise DualMcpkError("theta_cut is required for hypothesis_testing mode.")
        target_theta = float(theta_cut)
    elif mode_norm in (MODE_MAXIMUM_INFORMATION, MODE_ESTIMATION):
        if theta_hat is None or not _is_finite_number(theta_hat):
            raise DualMcpkError("theta_hat is required for maximum_information mode.")
        target_theta = float(theta_hat)
    else:
        raise DualMcpkError(f"Unsupported routing mode: {mode!r}.")

    administered = set(session.administered_items)
    item_index = {it.item_id: it for it in pool}

    # Step 1: Hard admissible pool + unadministered
    admissible = [
        it
        for it in pool
        if is_eligible_for_domain(it, domain)
        and it.item_id not in administered
    ]
    if not admissible:
        return None

    # Step 2a: Stateful pairwise Q3 hard exclusion (> 0.25)
    filtered: list[RoutingItem] = []
    for it in admissible:
        excluded = any(
            _pairwise_q3(it, prev_id, item_index) > float(q3_exclusion_limit)
            for prev_id in session.administered_items
        )
        if excluded:
            continue
        if (
            active_cat
            and it.isomorphic_group_id
            and it.isomorphic_group_id in session.administered_isomorphic_groups
        ):
            continue
        filtered.append(it)

    if not filtered:
        return None

    # Step 2b: F1-F6 facet balance
    facet_balance_applied = False
    working_pool = filtered
    if enforce_facet_balance:
        core_unseen_facets = [
            f
            for f in CORE_FACETS
            if session.facet_counts.get(f, 0) == 0
            and any(it.facet_id == f for it in filtered)
        ]
        if core_unseen_facets:
            restricted = [it for it in filtered if it.facet_id in core_unseen_facets]
            if restricted:
                working_pool = restricted
                facet_balance_applied = True
        else:
            core_items = [it for it in filtered if it.facet_id in CORE_FACETS]
            if core_items:
                min_count = min(session.facet_counts.get(it.facet_id, 0) for it in core_items)
                max_count = max(session.facet_counts.get(it.facet_id, 0) for it in core_items)
                if min_count < max_count:
                    working_pool = [
                        it
                        for it in core_items
                        if session.facet_counts.get(it.facet_id, 0) == min_count
                    ]
                    facet_balance_applied = True

    # Step 3: Effective Fisher information + 95% tie-break band
    scored: list[tuple[RoutingItem, float, float]] = []
    for it in working_pool:
        raw_i = item_fisher_information(
            it,
            target_theta,
            judge_steps=judge_steps,
            judge_severity=judge_severity,
        )
        eff_i = effective_fisher_information(
            raw_i,
            it,
            session.administered_items,
            item_index=item_index,
        )
        scored.append((it, raw_i, eff_i))

    max_eff = max(row[2] for row in scored)
    threshold_info = float(info_band_fraction) * max_eff
    band = [row for row in scored if row[2] >= threshold_info - 1e-12]

    # Rank tie-break band by MCpk_item desc, se_delta_i asc, item_id byte order asc
    def _band_key(row: tuple[RoutingItem, float, float]) -> tuple[float, float, str]:
        it = row[0]
        mcpk_sort = -float(it.mcpk_item) if it.mcpk_item is not None else float("inf")
        return (mcpk_sort, float(it.se_delta_i), it.item_id)

    band_ranked = sorted(band, key=_band_key)

    # Step 4: Active CAT top-K randomesque exposure control
    if active_cat and top_k > 1 and len(band_ranked) > 1:
        k_eff = min(int(top_k), len(band_ranked))
        chooser = rng if rng is not None else random.Random(0)
        chosen_item, chosen_raw, chosen_eff = chooser.choice(band_ranked[:k_eff])
    else:
        chosen_item, chosen_raw, chosen_eff = band_ranked[0]

    surface_id = _choose_surface_id(chosen_item, active_cat=active_cat, rng=rng)

    # Step 5: Disjoint-judge pairing
    selected_judge: Optional[JudgeCandidate] = None
    disjoint_ok = False
    if judges:
        selected_judge, disjoint_ok = select_disjoint_judge(chosen_item, judges, session)

    return SelectionResult(
        item=chosen_item,
        administered_surface_id=surface_id,
        judge=selected_judge,
        raw_information=chosen_raw,
        effective_information=chosen_eff,
        tie_band_item_ids=tuple(row[0].item_id for row in band_ranked),
        candidate_pool_size=len(working_pool),
        facet_balance_applied=facet_balance_applied,
        disjoint_judge_achieved=disjoint_ok,
    )


# ---------------------------------------------------------------------------
# Section 3.2: SPRT Helpers
# ---------------------------------------------------------------------------
def sprt_llr_increment(
    category: int,
    theta_cut: float,
    delta_indiff: float,
    thresholds: Sequence[float],
) -> float:
    """Log-likelihood ratio increment for response category x under PCM."""
    if delta_indiff <= 0.0:
        raise DualMcpkError("delta_indiff must be positive.")
    probs_above = pcm_category_probs(float(theta_cut) + float(delta_indiff), thresholds)
    probs_below = pcm_category_probs(float(theta_cut) - float(delta_indiff), thresholds)
    if category < 0 or category >= len(probs_above):
        raise DualMcpkError(f"category {category} out of range 0..{len(probs_above) - 1}.")
    p_a = max(probs_above[category], 1e-300)
    p_b = max(probs_below[category], 1e-300)
    return math.log(p_a) - math.log(p_b)


def sprt_expected_information(
    theta_cut: float,
    delta_indiff: float,
    thresholds: Sequence[float],
) -> float:
    """Expected squared LLR increment E[llr(x)^2 | theta_cut]."""
    probs_cut = pcm_category_probs(float(theta_cut), thresholds)
    total = 0.0
    for cat, p in enumerate(probs_cut):
        inc = sprt_llr_increment(cat, theta_cut, delta_indiff, thresholds)
        total += p * (inc * inc)
    return total


def sprt_bounds(alpha: float, beta: float) -> tuple[float, float]:
    """Return (lower_bound, upper_bound) for SPRT cumulative LLR."""
    if not (0.0 < alpha < 0.5 and 0.0 < beta < 0.5):
        raise DualMcpkError("alpha and beta must lie in (0, 0.5).")
    lower = math.log(beta / (1.0 - alpha))
    upper = math.log((1.0 - beta) / alpha)
    return lower, upper


# ---------------------------------------------------------------------------
# Section 3.3: Stopping Rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class StoppingDecision:
    """Outcome of the Dual MCpk stopping-rule evaluation."""

    should_stop: bool
    status: str
    stop_reason: Optional[str]
    achieved_combined_se: float
    decision: Optional[str] = None
    ci_low: Optional[float] = None
    ci_high: Optional[float] = None


def evaluate_stopping_rule(
    *,
    mode: str = MODE_HYPOTHESIS_TESTING,
    theta_hat: float,
    se_theta: float,
    theta_cut: Optional[float] = None,
    se_cut: float = 0.0,
    se_target: Optional[float] = None,
    confidence: float = 0.99,
    cumulative_llr: Optional[float] = None,
    sprt_alpha: Optional[float] = None,
    sprt_beta: Optional[float] = None,
    cumulative_cost_usd: float = 0.0,
    max_usd: Optional[float] = None,
    elapsed_latency_ms: float = 0.0,
    max_latency_ms: Optional[float] = None,
    valid_calls: int = 0,
    max_calls: Optional[int] = None,
    withhold_decision: bool = False,
) -> StoppingDecision:
    """Evaluate primary psychometric and optional cost/latency stopping rules.

    If a cost, latency, or call cap fires before the primary psychometric stop,
    returns status UNDETERMINED (when CI overlaps theta_cut) or HELD (when a
    decision is withheld), reporting the achieved combined SE and stop reason.
    Never reports an uncertain classification as certain.
    """
    mode_norm = mode.strip().lower()
    se_t = float(se_theta)
    se_c = float(se_cut) if se_cut is not None else 0.0
    combined_se = math.hypot(se_t, se_c) if mode_norm in (MODE_HYPOTHESIS_TESTING, MODE_CLASSIFICATION) else se_t

    if abs(float(confidence) - 0.99) < 1e-9:
        z = Z_99
    elif abs(float(confidence) - 0.95) < 1e-9:
        z = Z_95
    else:
        raise DualMcpkError("confidence must be 0.95 or 0.99.")

    ci_low = float(theta_hat) - z * combined_se
    ci_high = float(theta_hat) + z * combined_se

    # 1. Primary psychometric stop
    if mode_norm in (MODE_HYPOTHESIS_TESTING, MODE_CLASSIFICATION):
        if theta_cut is None or not _is_finite_number(theta_cut):
            raise DualMcpkError("theta_cut is required for classification stopping rule.")
        cut = float(theta_cut)
        if abs(float(theta_hat) - cut) > z * combined_se:
            verdict = "ABOVE_CUT" if float(theta_hat) > cut else "BELOW_CUT"
            return StoppingDecision(
                should_stop=True,
                status=STOP_STATUS_DECIDED,
                stop_reason="CI_CLEARS_CUT",
                achieved_combined_se=combined_se,
                decision=verdict,
                ci_low=ci_low,
                ci_high=ci_high,
            )
        if (
            cumulative_llr is not None
            and sprt_alpha is not None
            and sprt_beta is not None
        ):
            lower, upper = sprt_bounds(sprt_alpha, sprt_beta)
            if float(cumulative_llr) >= upper:
                return StoppingDecision(
                    should_stop=True,
                    status=STOP_STATUS_DECIDED,
                    stop_reason="SPRT_UPPER_BOUND",
                    achieved_combined_se=combined_se,
                    decision="ABOVE_CUT",
                    ci_low=ci_low,
                    ci_high=ci_high,
                )
            if float(cumulative_llr) <= lower:
                return StoppingDecision(
                    should_stop=True,
                    status=STOP_STATUS_DECIDED,
                    stop_reason="SPRT_LOWER_BOUND",
                    achieved_combined_se=combined_se,
                    decision="BELOW_CUT",
                    ci_low=ci_low,
                    ci_high=ci_high,
                )
    elif mode_norm in (MODE_MAXIMUM_INFORMATION, MODE_ESTIMATION):
        if se_target is not None and se_t <= float(se_target):
            return StoppingDecision(
                should_stop=True,
                status=STOP_STATUS_DECIDED,
                stop_reason="SE_TARGET_MET",
                achieved_combined_se=combined_se,
                decision="ESTIMATED",
                ci_low=ci_low,
                ci_high=ci_high,
            )
    else:
        raise DualMcpkError(f"Unsupported stopping mode: {mode!r}.")

    # 2. Optional operational ceilings (cost, latency, valid-call cap)
    early_reason: Optional[str] = None
    if max_usd is not None and float(cumulative_cost_usd) >= float(max_usd):
        early_reason = "MAX_USD_REACHED"
    elif max_latency_ms is not None and float(elapsed_latency_ms) >= float(max_latency_ms):
        early_reason = "MAX_LATENCY_MS_REACHED"
    elif max_calls is not None and int(valid_calls) >= int(max_calls):
        early_reason = "MAX_CALLS_REACHED"

    if early_reason is not None:
        if withhold_decision or mode_norm in (MODE_MAXIMUM_INFORMATION, MODE_ESTIMATION):
            early_status = STOP_STATUS_HELD
        else:
            early_status = STOP_STATUS_UNDETERMINED
        return StoppingDecision(
            should_stop=True,
            status=early_status,
            stop_reason=early_reason,
            achieved_combined_se=combined_se,
            decision=None,
            ci_low=ci_low,
            ci_high=ci_high,
        )

    return StoppingDecision(
        should_stop=False,
        status=STOP_STATUS_CONTINUE,
        stop_reason=None,
        achieved_combined_se=combined_se,
        decision=None,
        ci_low=ci_low,
        ci_high=ci_high,
    )


# ---------------------------------------------------------------------------
# Section 6: Two-Tier / Family-Scaled Hybrid Active MHC Support (v2 Schema)
# ---------------------------------------------------------------------------
HYBRID_FAMILY_BARS = "bars_full_range"
HYBRID_FAMILY_PATH_A = "path_a_stage_pcm"
HYBRID_STATUS_STRICT = "ADMITTED_STRICT_AUDITED"
HYBRID_STATUS_STAGE1 = "ADMITTED_STAGE1_UNAUDITED"
HYBRID_ADMITTED_STATUSES = (HYBRID_STATUS_STRICT, HYBRID_STATUS_STAGE1, STATUS_ADMISSIBLE)


@dataclass(frozen=True)
class FamilyScaleLinking:
    """Calibrated family-scale linking parameters mapping Tier 2 onto the canonical ruler."""

    a_B: float
    se_a_B: float
    c_B: float
    se_c_B: float
    cov_a_c: float

    def __post_init__(self) -> None:
        if not _is_finite_number(self.a_B) or float(self.a_B) <= 0.0:
            raise DualMcpkError("FamilyScaleLinking.a_B must be a finite number > 0.")
        if not _is_finite_number(self.se_a_B) or float(self.se_a_B) < 0.0:
            raise DualMcpkError("FamilyScaleLinking.se_a_B must be >= 0.")
        if not _is_finite_number(self.c_B):
            raise DualMcpkError("FamilyScaleLinking.c_B must be finite.")
        if not _is_finite_number(self.se_c_B) or float(self.se_c_B) < 0.0:
            raise DualMcpkError("FamilyScaleLinking.se_c_B must be >= 0.")
        if not _is_finite_number(self.cov_a_c):
            raise DualMcpkError("FamilyScaleLinking.cov_a_c must be finite.")


@dataclass(frozen=True)
class HybridItem:
    """Normalized Tier 1 BARS anchor or Tier 2 Path A 0/1/2 probe on the canonical ruler."""

    item_id: str
    item_family: str
    tier: int
    target_level: int
    facet_id: str
    family_scale: float
    family_scale_se: float
    family_shift: float
    family_shift_se: float
    family_link_cov: float
    collapse_01: bool
    scoring_mode: str
    delta_canon_logit: float
    se_delta_stat_logit: float
    se_delta_total_logit: float
    tau_canon_logits: Optional[tuple[float, ...]]
    mcpk_item: Optional[float]
    admissibility_status: str
    admissibility_flags: tuple[str, ...] = ()
    q3_neighbors: Mapping[str, float] = field(default_factory=dict)

    def q3_with(self, other_item_id: str) -> float:
        val = self.q3_neighbors.get(other_item_id)
        return float(val) if val is not None else 0.0


@dataclass(frozen=True)
class HybridGumUncertainty:
    """Full GUM Type A + Type B canonical-ruler uncertainty breakdown."""

    theta_hat: float
    info_tier1: float
    info_tier2: float
    w_tier2: float
    u_type_a: float
    u_link_b: float
    u_item_judge: float
    se_total: float
    se_diff: float
    ci_half_width: float
    ci_clears_cut: Optional[bool] = None


@dataclass(frozen=True)
class HybridSelectionResult:
    """Result of one Two-Tier Hybrid routing step."""

    item: HybridItem
    tier: int
    judge: Optional[JudgeCandidate]
    raw_information: float
    effective_information: float
    tie_band_item_ids: tuple[str, ...]
    candidate_pool_size: int
    facet_balance_applied: bool
    disjoint_judge_achieved: bool


def link_native_to_canonical(native_logit: float, linking: FamilyScaleLinking) -> float:
    """Map a Tier 2 Path A native logit onto the canonical MHC ruler: c_B + x / a_B."""
    return float(linking.c_B) + float(native_logit) / float(linking.a_B)


def canonical_to_native(canon_logit: float, linking: FamilyScaleLinking) -> float:
    """Inverse map from canonical MHC ruler to Tier 2 native scale: a_B * (theta - c_B)."""
    return float(linking.a_B) * (float(canon_logit) - float(linking.c_B))


def family_linking_variance(theta_or_delta_canon: float, linking: FamilyScaleLinking) -> float:
    """Type B family-scale linking variance at a canonical logit location:

        Var(c_B) + ((x - c_B) / a_B)^2 * Var(a_B) - 2 * ((x - c_B) / a_B) * Cov(a_B, c_B)
    """
    dz = (float(theta_or_delta_canon) - float(linking.c_B)) / float(linking.a_B)
    var = (
        float(linking.se_c_B) ** 2
        + (dz ** 2) * (float(linking.se_a_B) ** 2)
        - 2.0 * dz * float(linking.cov_a_c)
    )
    return max(var, 0.0)


def link_item_se_total(
    se_delta_stat_logit: float,
    delta_canon_logit: float,
    linking: FamilyScaleLinking,
) -> float:
    """Combined GUM Type A stat SE + Type B family-scale linking SE on delta_canon_logit."""
    var_link = family_linking_variance(delta_canon_logit, linking)
    return math.sqrt(float(se_delta_stat_logit) ** 2 + var_link)


def path_a_category_probs(
    theta_canon: float,
    delta_canon: float,
    *,
    a_b: float,
    tau_canon_logits: Optional[Sequence[float]] = None,
    sev_canon: float = 0.0,
    collapse_01: bool = False,
) -> list[float]:
    """Category probabilities for a Tier 2 Path A probe on the canonical MHC ruler.

    0/1/2 PCM mode: log[P(Y=k)/P(Y=k-1)] = a_B * (theta - delta - tau_k - sev).
    0/1 collapsed mode: log[P(Y=1)/P(Y=0)] = a_B * (theta - delta - sev).
    """
    if not _is_finite_number(a_b) or float(a_b) <= 0.0:
        raise DualMcpkError("a_b must be a finite number > 0.")
    a = float(a_b)
    base = float(theta_canon) - float(delta_canon) - float(sev_canon)
    if collapse_01 or tau_canon_logits is None:
        z = a * base
        if z >= 0.0:
            ez = math.exp(-z)
            p1 = 1.0 / (1.0 + ez)
        else:
            ez = math.exp(z)
            p1 = ez / (1.0 + ez)
        return [1.0 - p1, p1]
    etas = [0.0]
    running = 0.0
    for tau in tau_canon_logits:
        running += a * (base - float(tau))
        etas.append(running)
    peak = max(etas)
    exps = [math.exp(e - peak) for e in etas]
    total = math.fsum(exps)
    return [v / total for v in exps]


def path_a_fisher_information(
    theta_canon: float,
    delta_canon: float,
    *,
    a_b: float,
    tau_canon_logits: Optional[Sequence[float]] = None,
    sev_canon: float = 0.0,
    collapse_01: bool = False,
) -> float:
    """Canonical-ruler Fisher information I_B(theta) = a_B^2 * Var(Y | theta_canon)."""
    probs = path_a_category_probs(
        theta_canon,
        delta_canon,
        a_b=a_b,
        tau_canon_logits=tau_canon_logits,
        sev_canon=sev_canon,
        collapse_01=collapse_01,
    )
    ey = math.fsum(k * p for k, p in enumerate(probs))
    ey2 = math.fsum((k * k) * p for k, p in enumerate(probs))
    var_y = max(ey2 - ey * ey, 0.0)
    return (float(a_b) ** 2) * var_y


def hybrid_item_fisher_information(
    item: HybridItem,
    theta_canon: float,
    *,
    judge_steps: Optional[Sequence[float]] = None,
    judge_severity: float = 0.0,
) -> float:
    """Canonical-ruler Fisher information for a Tier 1 BARS anchor or Tier 2 Path A probe."""
    if item.item_family == HYBRID_FAMILY_BARS or item.tier == 1:
        if judge_steps is not None:
            th = item_judge_thresholds(judge_steps, judge_severity, item.delta_canon_logit)
            return pcm_fisher_information(theta_canon, th)
        diff = float(theta_canon) - float(item.delta_canon_logit) - float(judge_severity)
        if diff >= 0.0:
            ez = math.exp(-diff)
            p = 1.0 / (1.0 + ez)
        else:
            ez = math.exp(diff)
            p = ez / (1.0 + ez)
        return max(p * (1.0 - p), 0.0)
    return path_a_fisher_information(
        theta_canon,
        item.delta_canon_logit,
        a_b=item.family_scale,
        tau_canon_logits=item.tau_canon_logits,
        sev_canon=judge_severity,
        collapse_01=item.collapse_01,
    )


def compute_hybrid_gum_uncertainty(
    *,
    theta_hat: float,
    info_tier1: float,
    info_tier2: float,
    linking: FamilyScaleLinking,
    prior_sd: Optional[float] = 2.0,
    item_judge_var_terms: Sequence[tuple[float, float, float]] = (),
    boundary_cut: Optional[float] = None,
    se_cut: float = 0.0,
    confidence: float = 0.95,
) -> HybridGumUncertainty:
    """Full GUM Type A + Type B uncertainty propagation for Two-Tier Hybrid estimates.

    Equations:
      1. u_A^2 = 1 / (I_A + I_B + 1/sigma_prior^2)
      2. w_B   = I_B / (I_A + I_B)
      3. u_link_B^2 = w_B^2 * [Var(c_B) + ((theta - c_B)/a_B)^2 Var(a_B) - 2 ((theta - c_B)/a_B) Cov(a_B, c_B)]
      4. u_item_judge^2 = (1 / (I_A + I_B)^2) * sum [I_pij^2 * (SE(delta_i)^2 + SE(sev_j)^2)]
      5. SE_total = sqrt(u_A^2 + u_link_B^2 + u_item_judge^2)
      6. SE_diff  = sqrt(SE_total^2 + SE(b_L)^2)
    """
    i_a = max(float(info_tier1), 0.0)
    i_b = max(float(info_tier2), 0.0)
    i_tot = i_a + i_b
    prior_prec = 0.0 if prior_sd is None else (1.0 / (float(prior_sd) ** 2))
    denom = i_tot + prior_prec
    if denom <= 0.0:
        raise DualMcpkError("Total information plus prior precision must be positive.")

    u_a_sq = 1.0 / denom
    w_b = (i_b / i_tot) if i_tot > 0.0 else 0.0
    u_link_b_sq = (w_b ** 2) * family_linking_variance(theta_hat, linking)

    if i_tot > 0.0 and item_judge_var_terms:
        weighted = math.fsum(
            (float(i_pij) ** 2) * (float(se_d) ** 2 + float(se_s) ** 2)
            for i_pij, se_d, se_s in item_judge_var_terms
        )
        u_ij_sq = weighted / (i_tot ** 2)
    else:
        u_ij_sq = 0.0

    se_total = math.sqrt(u_a_sq + u_link_b_sq + u_ij_sq)
    se_diff = math.hypot(se_total, float(se_cut))

    if abs(float(confidence) - 0.99) < 1e-9:
        z = Z_99
    elif abs(float(confidence) - 0.95) < 1e-9:
        z = Z_95
    else:
        raise DualMcpkError("confidence must be 0.95 or 0.99.")

    half_width = z * se_diff
    clears: Optional[bool] = None
    if boundary_cut is not None:
        clears = abs(float(theta_hat) - float(boundary_cut)) > half_width

    return HybridGumUncertainty(
        theta_hat=float(theta_hat),
        info_tier1=i_a,
        info_tier2=i_b,
        w_tier2=w_b,
        u_type_a=math.sqrt(u_a_sq),
        u_link_b=math.sqrt(u_link_b_sq),
        u_item_judge=math.sqrt(u_ij_sq),
        se_total=se_total,
        se_diff=se_diff,
        ci_half_width=half_width,
        ci_clears_cut=clears,
    )


def hybrid_item_from_v2_record(record: Mapping[str, Any]) -> HybridItem:
    """Convert one aimpack_active_v3_hybrid_v2 item dict into a HybridItem."""
    q3_map: dict[str, float] = {}
    for nb in record.get("q3_neighbors") or ():
        if isinstance(nb, Mapping) and isinstance(nb.get("item_id"), str):
            val = nb.get("q3") if "q3" in nb else nb.get("q3_within")
            if _is_finite_number(val):
                q3_map[str(nb["item_id"])] = float(val)
    taus_raw = record.get("tau_canon_logits")
    taus = tuple(float(t) for t in taus_raw) if isinstance(taus_raw, list) else None
    return HybridItem(
        item_id=str(record["item_id"]),
        item_family=str(record["item_family"]),
        tier=int(record.get("tier", 1 if record["item_family"] == HYBRID_FAMILY_BARS else 2)),
        target_level=int(record.get("target_level", 8)),
        facet_id=str(record.get("facet", "UNMAPPED")),
        family_scale=float(record["family_scale"]),
        family_scale_se=float(record["family_scale_se"]),
        family_shift=float(record["family_shift"]),
        family_shift_se=float(record["family_shift_se"]),
        family_link_cov=float(record["family_link_cov"]),
        collapse_01=bool(record["collapse_01"]),
        scoring_mode=str(record.get("scoring_mode", "0_1_2_pcm")),
        delta_canon_logit=float(record["delta_canon_logit"]),
        se_delta_stat_logit=float(record.get("se_delta_stat_logit", 0.0)),
        se_delta_total_logit=float(record["se_delta_total_logit"]),
        tau_canon_logits=taus,
        mcpk_item=_opt_float(record.get("mcpk_item")),
        admissibility_status=str(record["admissibility_status"]),
        admissibility_flags=_string_tuple(record.get("admissibility_flags")),
        q3_neighbors=q3_map,
    )


def load_active_hybrid_v3_items(
    pack_or_path: Path | str | Mapping[str, Any],
    *,
    strict_only: bool = True,
    include_unaudited: bool = False,
) -> tuple[FamilyScaleLinking, list[HybridItem], list[HybridItem]]:
    """Load (linking, tier1_bars_anchors, tier2_pathA_probes) from a v3 Hybrid bank."""
    if isinstance(pack_or_path, Mapping):
        doc = pack_or_path
    else:
        doc = json.loads(Path(pack_or_path).read_text(encoding="utf-8"))
    lk_raw = doc["family_scale_linking"]
    linking = FamilyScaleLinking(
        a_B=float(lk_raw["a_B"]),
        se_a_B=float(lk_raw["se_a_B"]),
        c_B=float(lk_raw["c_B"]),
        se_c_B=float(lk_raw["se_c_B"]),
        cov_a_c=float(lk_raw["cov_a_c"]),
    )
    allowed_t2 = {HYBRID_STATUS_STRICT, STATUS_ADMISSIBLE}
    if include_unaudited or not strict_only:
        allowed_t2.add(HYBRID_STATUS_STAGE1)

    t1 = [hybrid_item_from_v2_record(r) for r in doc.get("tier1_bars_anchors") or ()]
    t2_all = [hybrid_item_from_v2_record(r) for r in doc.get("tier2_pathA_probes") or ()]
    t2 = [it for it in t2_all if it.admissibility_status in allowed_t2]
    return linking, t1, t2


def _hybrid_pairwise_q3(
    item: HybridItem,
    administered_id: str,
    item_index: Mapping[str, HybridItem],
) -> float:
    if administered_id in item.q3_neighbors:
        return float(item.q3_neighbors[administered_id])
    other = item_index.get(administered_id)
    if other is not None and item.item_id in other.q3_neighbors:
        return float(other.q3_neighbors[item.item_id])
    return 0.0


def select_next_hybrid_item(
    tier1_anchors: Sequence[HybridItem],
    tier2_probes: Sequence[HybridItem],
    session: SessionState,
    *,
    mode: str = MODE_MAXIMUM_INFORMATION,
    theta_hat: Optional[float] = None,
    theta_cut: Optional[float] = None,
    tier1_route_count: int = 1,
    strict_only: bool = True,
    judges: Optional[Sequence[JudgeCandidate]] = None,
    bars_judge_steps: Optional[Sequence[float]] = None,
    judge_severity: float = 0.0,
    info_band_fraction: float = PROXIMITY_INFO_FRACTION,
    q3_exclusion_limit: float = LIMIT_Q3,
    enforce_facet_balance: bool = True,
    top_k: int = 1,
    rng: Optional[random.Random] = None,
) -> Optional[HybridSelectionResult]:
    """Two-Tier Hybrid CAT selector: Tier 1 BARS routing -> Tier 2 Path A 0/1/2 probes."""
    mode_norm = mode.strip().lower()
    if mode_norm in (MODE_HYPOTHESIS_TESTING, MODE_CLASSIFICATION):
        if theta_cut is None or not _is_finite_number(theta_cut):
            raise DualMcpkError("theta_cut is required for hypothesis_testing mode.")
        target_theta = float(theta_cut)
    elif mode_norm in (MODE_MAXIMUM_INFORMATION, MODE_ESTIMATION):
        if theta_hat is None or not _is_finite_number(theta_hat):
            raise DualMcpkError("theta_hat is required for maximum_information mode.")
        target_theta = float(theta_hat)
    else:
        raise DualMcpkError(f"Unsupported routing mode: {mode!r}.")

    administered = set(session.administered_items)
    t1_ids = {it.item_id for it in tier1_anchors}
    t1_done = sum(1 for aid in session.administered_items if aid in t1_ids)
    all_index = {it.item_id: it for it in (*tier1_anchors, *tier2_probes)}

    if t1_done < int(tier1_route_count):
        active_tier = 1
        candidates = [
            it for it in tier1_anchors
            if it.item_id not in administered
            and it.admissibility_status in HYBRID_ADMITTED_STATUSES
        ]
    else:
        active_tier = 2
        allowed = {HYBRID_STATUS_STRICT, STATUS_ADMISSIBLE}
        if not strict_only:
            allowed.add(HYBRID_STATUS_STAGE1)
        candidates = [
            it for it in tier2_probes
            if it.item_id not in administered
            and it.admissibility_status in allowed
        ]

    if not candidates:
        return None

    filtered = [
        it for it in candidates
        if not any(
            _hybrid_pairwise_q3(it, prev_id, all_index) > float(q3_exclusion_limit)
            for prev_id in session.administered_items
        )
    ]
    if not filtered:
        return None

    facet_balance_applied = False
    working_pool = filtered
    if active_tier == 2 and enforce_facet_balance:
        unseen = [
            f for f in CORE_FACETS
            if session.facet_counts.get(f, 0) == 0
            and any(it.facet_id == f for it in filtered)
        ]
        if unseen:
            working_pool = [it for it in filtered if it.facet_id in unseen]
            facet_balance_applied = True
        else:
            core_items = [it for it in filtered if it.facet_id in CORE_FACETS]
            if core_items:
                min_c = min(session.facet_counts.get(it.facet_id, 0) for it in core_items)
                max_c = max(session.facet_counts.get(it.facet_id, 0) for it in core_items)
                if min_c < max_c:
                    working_pool = [
                        it for it in core_items
                        if session.facet_counts.get(it.facet_id, 0) == min_c
                    ]
                    facet_balance_applied = True

    scored: list[tuple[HybridItem, float, float]] = []
    for it in working_pool:
        raw_i = hybrid_item_fisher_information(
            it,
            target_theta,
            judge_steps=bars_judge_steps if active_tier == 1 else None,
            judge_severity=judge_severity,
        )
        q3_sum = math.fsum(
            max(_hybrid_pairwise_q3(it, prev_id, all_index), 0.0)
            for prev_id in session.administered_items
        )
        eff_i = raw_i / (1.0 + q3_sum)
        scored.append((it, raw_i, eff_i))

    max_eff = max(row[2] for row in scored)
    threshold_info = float(info_band_fraction) * max_eff
    band = [row for row in scored if row[2] >= threshold_info - 1e-12]

    def _band_key(row: tuple[HybridItem, float, float]) -> tuple[float, float, str]:
        it = row[0]
        mcpk_sort = -float(it.mcpk_item) if it.mcpk_item is not None else float("inf")
        return (mcpk_sort, float(it.se_delta_total_logit), it.item_id)

    band_ranked = sorted(band, key=_band_key)
    if top_k > 1 and len(band_ranked) > 1:
        k_eff = min(int(top_k), len(band_ranked))
        chooser = rng if rng is not None else random.Random(0)
        chosen, chosen_raw, chosen_eff = chooser.choice(band_ranked[:k_eff])
    else:
        chosen, chosen_raw, chosen_eff = band_ranked[0]

    selected_judge: Optional[JudgeCandidate] = None
    disjoint_ok = False
    if judges:
        proxy = RoutingItem(
            item_id=chosen.item_id,
            delta_i=chosen.delta_canon_logit,
            se_delta_i=chosen.se_delta_total_logit,
            mcpk_item=chosen.mcpk_item,
            admissibility_status=chosen.admissibility_status,
            facet_id=chosen.facet_id,
            boundary=f"L{chosen.target_level}",
        )
        selected_judge, disjoint_ok = select_disjoint_judge(proxy, judges, session)

    return HybridSelectionResult(
        item=chosen,
        tier=active_tier,
        judge=selected_judge,
        raw_information=chosen_raw,
        effective_information=chosen_eff,
        tie_band_item_ids=tuple(r[0].item_id for r in band_ranked),
        candidate_pool_size=len(working_pool),
        facet_balance_applied=facet_balance_applied,
        disjoint_judge_achieved=disjoint_ok,
    )
