# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Loader for the sealed Passive Narrow-Band MHC pack v3.0.

The shipped file is data/mhc_passive_narrowband_v3.json. This module reads
local files only. It makes no network call and writes nothing. The existing
8-item passive bank stays in data/mhc_canonical_items_v1.json and the Phase 1
Passive Narrow-Band pack v1.1 stays in data/mhc_passive_narrowband_v1.1.json;
neither is replaced by this file. The deployed Active pack stays
data/mhc_active_cat_v1.json.

The pack carries Dual MCpk item metadata (xlnc.aimpack.dual_mcpk_item.v1).
Items marked DISCLOSED_NON_ZERO_MARGIN carry a negative Item MCpk margin that
is disclosed; they are domain route-around items and are eligible only for a
caller-specified domain that the item does not flag route_around_domain.
MCpk values are ranking indices, never a credential.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Mapping, Optional

SCHEMA = "xlnc.mhc.passive_narrowband_bank.v3"
VERSION = "3.0"
SCALE_ID = "MHC"
DEFAULT_RELATIVE = Path("data") / "mhc_passive_narrowband_v3.json"
SHIPPED_SHA256 = "8d4bfdfd74e3bd9b4a8ed016f7ebba50d71d5554d8174cef80b6d3c94e546aab"
LICENSE = "Apache-2.0"
PATENT_NOTICE = "Patent pending"
CALIBRATION_PACK_ID = "cal_2027_01_b9offset_only_r5"
DUAL_MCPK_SPEC_ID = "xlnc.aimpack.dual_mcpk_item.v1"
EXPECTED_ITEM_COUNT = 24
EXPECTED_NARROW_BAND = 21
EXPECTED_ANCHORS = 3
EXPECTED_ADMISSIBLE = 19
EXPECTED_DISCLOSED_MARGIN = 5
STATUS_ADMISSIBLE = "ADMISSIBLE"
STATUS_DISCLOSED_NON_ZERO_MARGIN = "DISCLOSED_NON_ZERO_MARGIN"
ANCHOR_IDS = ("MHC-L08-D3", "MHC-L10-D2", "MHC-L12-D1")
DISCLOSURE_FIELDS = (
    "dual_mcpk_summary",
    "domain_dif_summary",
    "format_dif_summary",
    "civ_audit_summary",
)
ITEM_DISCLOSURE_FIELDS = (
    "dif_route_around_facets",
    "dif_disclose_facets",
    "fit_disclosure",
    "admissibility_status",
    "admissibility_flags",
)
UNSIGNED_NOTE = (
    "COMMUNITY / UNSIGNED. This Passive Narrow-Band MHC pack v3.0 is an "
    "exploratory instrument shipped beside the 8-item bank and the v1.1 pack. "
    "It is not a credential."
)

_PATH_OVERRIDE = None
_CACHE = None


class PassiveNarrowbandV3Error(ValueError):
    """The passive narrow-band v3.0 pack is present but not a usable v3 document."""


def set_passive_narrowband_v3_path_override(path):
    """Test hook. Pass a path or None to restore the default lookup."""
    global _PATH_OVERRIDE, _CACHE
    _PATH_OVERRIDE = None if path is None else Path(path)
    _CACHE = None


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_passive_narrowband_v3_path(root: Optional[Path] = None) -> Path:
    if _PATH_OVERRIDE is not None:
        return Path(_PATH_OVERRIDE)
    base = repo_root() if root is None else Path(root)
    return base / DEFAULT_RELATIVE


def file_sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _as_int(value, field):
    if isinstance(value, bool) or not isinstance(value, int):
        raise PassiveNarrowbandV3Error("%s must be an integer." % field)
    return int(value)


def _copy_mapping(value, field):
    if not isinstance(value, Mapping):
        raise PassiveNarrowbandV3Error("%s is not an object." % field)
    return dict(value)


def _string_list(value, field):
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise PassiveNarrowbandV3Error("%s must be an array of strings." % field)
    return list(value)


def validate_passive_narrowband_v3(doc) -> dict:
    if not isinstance(doc, Mapping):
        raise PassiveNarrowbandV3Error("The passive narrow-band v3.0 pack is not a JSON object.")
    if doc.get("schema") != SCHEMA:
        raise PassiveNarrowbandV3Error("The passive narrow-band schema is not %s." % SCHEMA)
    if doc.get("version") != VERSION:
        raise PassiveNarrowbandV3Error("version must be 3.0.")
    if doc.get("scale_id") != SCALE_ID:
        raise PassiveNarrowbandV3Error("scale_id must be MHC.")
    if doc.get("license") != LICENSE:
        raise PassiveNarrowbandV3Error("license must be Apache-2.0.")
    if doc.get("patent_notice") != PATENT_NOTICE:
        raise PassiveNarrowbandV3Error("patent_notice must be Patent pending.")
    if doc.get("calibration_pack_id") != CALIBRATION_PACK_ID:
        raise PassiveNarrowbandV3Error("calibration_pack_id must be %s." % CALIBRATION_PACK_ID)
    if doc.get("contains_bank_text") is not False:
        raise PassiveNarrowbandV3Error("contains_bank_text must be false.")
    if doc.get("contains_per_text_values") is not False:
        raise PassiveNarrowbandV3Error("contains_per_text_values must be false.")
    if _as_int(doc.get("total_items"), "total_items") != EXPECTED_ITEM_COUNT:
        raise PassiveNarrowbandV3Error("total_items must be 24.")
    if _as_int(doc.get("narrow_band_items"), "narrow_band_items") != EXPECTED_NARROW_BAND:
        raise PassiveNarrowbandV3Error("narrow_band_items must be 21.")
    if _as_int(doc.get("universal_equating_anchors"), "universal_equating_anchors") != EXPECTED_ANCHORS:
        raise PassiveNarrowbandV3Error("universal_equating_anchors must be 3.")

    disclosures = {}
    for field in DISCLOSURE_FIELDS:
        disclosures[field] = _copy_mapping(doc.get(field), field)
    dual = disclosures["dual_mcpk_summary"]
    if dual.get("spec_id") != DUAL_MCPK_SPEC_ID:
        raise PassiveNarrowbandV3Error("dual_mcpk_summary.spec_id must be %s." % DUAL_MCPK_SPEC_ID)
    if _as_int(dual.get("n_items"), "dual_mcpk_summary.n_items") != EXPECTED_ITEM_COUNT:
        raise PassiveNarrowbandV3Error("dual_mcpk_summary.n_items must be 24.")
    if _as_int(dual.get("n_admissible_mcpk_ge_0"), "dual_mcpk_summary.n_admissible_mcpk_ge_0") != EXPECTED_ADMISSIBLE:
        raise PassiveNarrowbandV3Error("dual_mcpk_summary.n_admissible_mcpk_ge_0 must be 19.")
    if _as_int(dual.get("n_disclosed_margin_lt_0"), "dual_mcpk_summary.n_disclosed_margin_lt_0") != EXPECTED_DISCLOSED_MARGIN:
        raise PassiveNarrowbandV3Error("dual_mcpk_summary.n_disclosed_margin_lt_0 must be 5.")

    items_in = doc.get("items")
    if not isinstance(items_in, list) or len(items_in) != EXPECTED_ITEM_COUNT:
        raise PassiveNarrowbandV3Error("items must contain 24 entries.")
    items = []
    seen = set()
    n_admissible = 0
    n_disclosed = 0
    for index, raw in enumerate(items_in):
        if not isinstance(raw, Mapping):
            raise PassiveNarrowbandV3Error("items[%d] is not an object." % index)
        item = dict(raw)
        item_id = item.get("item_id")
        if not isinstance(item_id, str) or not item_id:
            raise PassiveNarrowbandV3Error("items[%d].item_id is missing." % index)
        if item_id in seen:
            raise PassiveNarrowbandV3Error("items[%d].item_id is duplicated." % index)
        seen.add(item_id)
        status = item.get("admissibility_status")
        if status == STATUS_ADMISSIBLE:
            n_admissible += 1
        elif status == STATUS_DISCLOSED_NON_ZERO_MARGIN:
            n_disclosed += 1
            mcpk = item.get("mcpk_item")
            if isinstance(mcpk, bool) or not isinstance(mcpk, (int, float)) or mcpk >= 0.0:
                raise PassiveNarrowbandV3Error(
                    "%s is DISCLOSED_NON_ZERO_MARGIN but mcpk_item is not negative." % item_id
                )
            if "DIF_ROUTE_AROUND_DISCLOSED" not in (item.get("admissibility_flags") or []):
                raise PassiveNarrowbandV3Error(
                    "%s must keep the DIF_ROUTE_AROUND_DISCLOSED flag." % item_id
                )
        else:
            raise PassiveNarrowbandV3Error(
                "%s.admissibility_status is not a v3.0 status." % item_id
            )
        _string_list(item.get("admissibility_flags"), "%s.admissibility_flags" % item_id)
        if "dif_route_around_facets" in item:
            _string_list(item.get("dif_route_around_facets"), "%s.dif_route_around_facets" % item_id)
        if "dif_disclose_facets" in item:
            _string_list(item.get("dif_disclose_facets"), "%s.dif_disclose_facets" % item_id)
        items.append(item)
    if n_admissible != EXPECTED_ADMISSIBLE or n_disclosed != EXPECTED_DISCLOSED_MARGIN:
        raise PassiveNarrowbandV3Error("items must hold 19 ADMISSIBLE and 5 DISCLOSED_NON_ZERO_MARGIN entries.")
    for anchor_id in ANCHOR_IDS:
        if anchor_id not in seen:
            raise PassiveNarrowbandV3Error("%s is missing from items." % anchor_id)

    out = {
        "schema": SCHEMA,
        "version": VERSION,
        "scale_id": SCALE_ID,
        "license": LICENSE,
        "patent_notice": PATENT_NOTICE,
        "calibration_pack_id": CALIBRATION_PACK_ID,
        "admission_rule": doc.get("admission_rule"),
        "contains_bank_text": False,
        "contains_per_text_values": False,
        "total_items": EXPECTED_ITEM_COUNT,
        "narrow_band_items": EXPECTED_NARROW_BAND,
        "universal_equating_anchors": EXPECTED_ANCHORS,
        "admitted_by_boundary": _copy_mapping(doc.get("admitted_by_boundary"), "admitted_by_boundary"),
        "cells_filled_of_36": doc.get("cells_filled_of_36"),
        "q3_summary": _copy_mapping(doc.get("q3_summary"), "q3_summary"),
        "items": items,
        "item_count": EXPECTED_ITEM_COUNT,
        "n_admissible": n_admissible,
        "n_disclosed_non_zero_margin": n_disclosed,
        "sha256": None,
    }
    out.update(disclosures)
    return out


def load_passive_narrowband_v3(path=None, *, root=None, required=True, check_sha256=True):
    """Load and validate the v3.0 pack. SHA256 is checked on the shipped file."""
    global _CACHE
    use_cache = path is None and root is None and _PATH_OVERRIDE is None and check_sha256
    if use_cache and _CACHE is not None:
        return _CACHE
    target = Path(path) if path is not None else default_passive_narrowband_v3_path(root)
    if not target.is_file():
        if required:
            raise PassiveNarrowbandV3Error("The passive narrow-band v3.0 pack file is missing.")
        return None
    raw = target.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if check_sha256 and digest != SHIPPED_SHA256:
        raise PassiveNarrowbandV3Error("The passive narrow-band v3.0 pack sha256 does not match.")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PassiveNarrowbandV3Error("The passive narrow-band v3.0 pack file could not be read.") from exc
    pack = validate_passive_narrowband_v3(doc)
    pack["sha256"] = digest
    pack["path"] = str(target)
    if use_cache:
        _CACHE = pack
    return pack


def items(pack=None) -> list:
    loaded = pack if pack is not None else load_passive_narrowband_v3()
    return list(loaded["items"])


def disclosed_margin_item_ids(pack=None) -> list:
    loaded = pack if pack is not None else load_passive_narrowband_v3()
    return [
        item["item_id"]
        for item in loaded["items"]
        if item.get("admissibility_status") == STATUS_DISCLOSED_NON_ZERO_MARGIN
    ]


def qa_disclosure(pack=None) -> str:
    loaded = pack if pack is not None else load_passive_narrowband_v3()
    dual = loaded["dual_mcpk_summary"]
    domain = loaded["domain_dif_summary"]
    return (
        "Passive Narrow-Band MHC pack v3.0 holds %d items (%d narrow-band and %d "
        "universal equating anchors). Dual MCpk item metadata: %d items ADMISSIBLE "
        "with Item MCpk at or above 0.00 and %d items DISCLOSED_NON_ZERO_MARGIN with "
        "a negative Item MCpk margin disclosed and routed around per domain. "
        "Domain DIF summary covers %d domains. Item MCpk is a ranking index, "
        "not a credential."
        % (
            loaded["item_count"],
            loaded["narrow_band_items"],
            loaded["universal_equating_anchors"],
            int(dual.get("n_admissible_mcpk_ge_0")),
            int(dual.get("n_disclosed_margin_lt_0")),
            len(domain.get("domains") or []),
        )
    )


def public_config_view(pack=None) -> dict:
    loaded = pack if pack is not None else load_passive_narrowband_v3()
    return {
        "present": True,
        "schema": loaded["schema"],
        "version": loaded["version"],
        "scale_id": loaded["scale_id"],
        "license": loaded["license"],
        "patent_notice": loaded["patent_notice"],
        "calibration_pack_id": loaded["calibration_pack_id"],
        "sha256": loaded.get("sha256") or SHIPPED_SHA256,
        "item_count": loaded["item_count"],
        "narrow_band_items": loaded["narrow_band_items"],
        "universal_equating_anchors": loaded["universal_equating_anchors"],
        "n_admissible": loaded["n_admissible"],
        "n_disclosed_non_zero_margin": loaded["n_disclosed_non_zero_margin"],
        "disclosed_margin_item_ids": disclosed_margin_item_ids(loaded),
        "cells_filled_of_36": loaded["cells_filled_of_36"],
        "dual_mcpk_summary": dict(loaded["dual_mcpk_summary"]),
        "domain_dif_summary": dict(loaded["domain_dif_summary"]),
        "format_dif_summary": dict(loaded["format_dif_summary"]),
        "qa_disclosure": qa_disclosure(loaded),
        "unsigned_note": UNSIGNED_NOTE,
        "scoring_note": (
            "This pack is shipped beside the existing 8-item passive bank and the "
            "v1.1 pack. Oct 25 scoring, the 8-item bank, and the deployed Active "
            "pack stay unchanged."
        ),
    }
