# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Select one Passive MHC item bank for a live run and adapt Passive v3.0 to the adaptive engine."""
from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Optional

from aim.deploy import mhc_items
from aim.deploy import mhc_passive_narrowband_v3 as v3

V1_ID = "mhc_canonical_items_v1"
V3_ID = "mhc_passive_narrowband_v3"
V1_ALIASES = (V1_ID, "v1", "mhc_canonical_items_v1.json")
V3_ALIASES = (V3_ID, "v3", "v3.0", "mhc_passive_narrowband_v3.json")
ANCHOR_ROLE = "universal_equating_anchor"


class BankSelectionError(ValueError):
    """The requested item bank or domain cannot be used."""


def normalize_bank_id(bank_id) -> Optional[str]:
    if bank_id in (None, ""):
        return None
    if isinstance(bank_id, str):
        if bank_id in V1_ALIASES:
            return V1_ID
        if bank_id in V3_ALIASES:
            return V3_ID
    raise BankSelectionError("Unknown item bank.")


def _routes_around(item, domain: str) -> bool:
    flags = item.get("dif_route_around_facets") or []
    if domain in flags:
        return True
    domain_dif = item.get("domain_dif") or {}
    row = domain_dif.get(domain) if isinstance(domain_dif, dict) else None
    return isinstance(row, dict) and row.get("status") == "route_around_domain"


def eligible_items(pack, domain: Optional[str] = None) -> list:
    items = list(pack["items"])
    if domain in (None, ""):
        return [it for it in items if it.get("admissibility_status") == v3.STATUS_ADMISSIBLE]
    domains = list((pack.get("domain_dif_summary") or {}).get("domains") or [])
    if not isinstance(domain, str) or domain not in domains:
        raise BankSelectionError("Unknown domain.")
    return [
        it for it in items
        if not (
            it.get("admissibility_status") == v3.STATUS_DISCLOSED_NON_ZERO_MARGIN
            and _routes_around(it, domain)
        )
    ]


_ADAPTED = {}


def adapt_v3(pack, domain: Optional[str] = None) -> dict:
    selected = eligible_items(pack, domain)
    q3 = pack["q3_summary"]
    overall_within = float(q3["v3_admitted_plus_anchors_within"]["mean_q3"])
    narrow_within = float(q3["v3_narrowband_only_within"]["mean_q3"])
    overall_cross = float(q3["v3_admitted_plus_anchors_cross"]["mean_q3"])
    narrow_cross = float(q3["v3_narrowband_only_cross"]["mean_q3"])
    items = []
    for raw in selected:
        item = {
            key: copy.deepcopy(raw.get(key))
            for key in (
                "item_id", "item_role", "target_level", "target_boundary", "dimension",
                "delta_i", "se_delta_i", "infit_mnsq", "outfit_mnsq", "discrimination_r",
                "public_rubric_prompt", "user_template", "provenance", "admissibility_status",
                "mcpk_item", "q3_neighbors",
            )
        }
        if item["delta_i"] is None or item["se_delta_i"] is None:
            raise BankSelectionError("Passive v3.0 item is missing calibrated parameters.")
        if not item["public_rubric_prompt"] or not item["user_template"]:
            raise BankSelectionError("Passive v3.0 item is missing its rating prompt.")
        items.append(item)

    by_id = {it["item_id"]: it for it in pack["items"]}

    def narrow(item_id):
        return by_id[item_id].get("item_role") != ANCHOR_ROLE

    within = {}
    cross = {}
    dependent = {}
    ids = [it["item_id"] for it in items]
    recorded = {}
    for a in ids:
        for n in by_id[a].get("q3_neighbors") or []:
            b = n.get("item_id")
            if b in by_id and b != a:
                recorded[(a, b)] = float(n["q3_within"])
    for a in ids:
        dependent[a] = []
        for b in ids:
            if a == b:
                cross[a + "|" + b] = overall_cross if not narrow(a) else narrow_cross
                continue
            both_narrow = narrow(a) and narrow(b)
            value = recorded.get((a, b), recorded.get((b, a)))
            if value is None:
                value = narrow_within if both_narrow else overall_within
            within[a + "|" + b] = value
            cross[a + "|" + b] = narrow_cross if both_narrow else overall_cross
            recorded_ab = [recorded[k] for k in ((a, b), (b, a)) if k in recorded]
            if any(x > 0.25 for x in recorded_ab):
                dependent[a].append(b)

    return {
        "schema": v3.SCHEMA,
        "bank_id": V3_ID,
        "version": v3.VERSION,
        "scale_id": "MHC",
        "license": pack.get("license"),
        "calibration_status": "calibrated_venice_r5",
        "judge_pack_id": pack["calibration_pack_id"],
        "categories": list(mhc_items.CATEGORIES),
        "rho_item_within_text": overall_within,
        "rho_item_cross_judge": overall_cross,
        "rho_item_matrix": within,
        "pair_correlations_v3": {"within": within, "cross": cross},
        "dependent_items": dependent,
        "contains_bank_text": False,
        "contains_per_text_values": False,
        "items": items,
        "item_count": len(items),
        "uncalibrated": False,
        "domain": domain or None,
        "sha256": pack.get("sha256"),
    }


def load_v3_runtime(domain: Optional[str] = None) -> dict:
    pack = v3.load_passive_narrowband_v3()
    key = (pack.get("sha256"), domain or None)
    cached = _ADAPTED.get(key)
    if cached is None:
        cached = adapt_v3(pack, domain)
        _ADAPTED[key] = cached
    return cached


def _legacy(fallback_reason=None):
    bank = mhc_items.load_item_bank()
    if bank is None:
        return None
    out = dict(bank)
    out.setdefault("bank_id", V1_ID)
    if fallback_reason:
        out["fallback_reason"] = fallback_reason
    return out


def _resolved_pack(pack_id):
    if pack_id:
        return pack_id
    from aim.deploy.pack_select import PackSelectError, resolve
    try:
        return resolve(None)[1]
    except PackSelectError:
        raise BankSelectionError("The selected calibration pack could not be resolved.")
    except Exception:
        raise BankSelectionError("The selected calibration pack could not be resolved.")


def _declared_item_bank(pack_id, scale_id):
    """Return (kind, bank_id) for a local pack declaration, or None to keep shipped rules.

    kind is "declared" when SCALE.json names a bank, "legacy" when a local pack has no declaration.
    """
    from aim.deploy.pack_select import PackSelectError, is_shipped_root, resolve
    from aim.deploy.seat_data import repo_root as shipped_root
    try:
        root, resolved = resolve(pack_id)
    except PackSelectError:
        raise BankSelectionError("The selected calibration pack could not be resolved.")
    except Exception:
        raise BankSelectionError("The selected calibration pack could not be resolved.")
    if is_shipped_root(root):
        return None
    scale_path = Path(root) / "packs" / resolved / "SCALE.json"
    try:
        scale = json.loads(scale_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise BankSelectionError("The selected pack scale could not be read.")
    declared = scale.get("item_bank") if isinstance(scale, dict) else None
    if declared is None:
        return ("legacy", None)
    if not isinstance(declared, dict):
        raise BankSelectionError("Unknown item bank.")
    bank_id = declared.get("passive_bank_id")
    digest = declared.get("sha256")
    if bank_id not in (V1_ID, V3_ID) or not isinstance(digest, str):
        raise BankSelectionError("Unknown item bank.")
    if bank_id == V3_ID:
        bank_file = shipped_root() / "data" / "mhc_passive_narrowband_v3.json"
        expected = v3.SHIPPED_SHA256
    else:
        bank_file = shipped_root() / "data" / "mhc_canonical_items_v1.json"
        expected = None
    try:
        got = hashlib.sha256(bank_file.read_bytes()).hexdigest()
    except OSError:
        raise BankSelectionError("The declared item bank is not available.")
    if digest != got or (expected is not None and digest != expected):
        raise BankSelectionError("The declared item bank hash does not match.")
    if scale_id != "mhc":
        raise BankSelectionError("The declared item bank requires the MHC scale.")
    return ("declared", bank_id)


def select_runtime_bank(bank_id=None, *, pack_id=None, domain=None, scale_id="mhc"):
    requested = normalize_bank_id(bank_id)
    if requested == V1_ID:
        bank = _legacy()
        if bank is None:
            raise BankSelectionError("The legacy item bank is not available.")
        return bank
    if requested is None and mhc_items._PATH_OVERRIDE is not None:
        return mhc_items.load_item_bank()

    declared = _declared_item_bank(pack_id, scale_id)
    if declared is not None:
        kind, declared_id = declared
        if kind == "legacy":
            if requested == V3_ID:
                raise BankSelectionError("Passive v3.0 requires the Cal-2027.01 r5 MHC calibration pack.")
            return _legacy("The selected calibration pack uses the legacy 8-item bank.")
        if declared_id == V1_ID:
            if requested == V3_ID:
                raise BankSelectionError("Unknown item bank.")
            bank = _legacy()
            if bank is None:
                raise BankSelectionError("The legacy item bank is not available.")
            return bank
        # declared v3
        if requested == V1_ID:
            bank = _legacy()
            if bank is None:
                raise BankSelectionError("The legacy item bank is not available.")
            return bank
        if domain not in (None, ""):
            domains = ("banking_model_risk", "clinical_protocols", "multi_agent_rfcs", "robotics_control")
            if not isinstance(domain, str) or domain not in domains:
                raise BankSelectionError("Unknown domain.")
        try:
            return load_v3_runtime(domain)
        except BankSelectionError:
            raise
        except (OSError, ValueError, KeyError, TypeError):
            raise BankSelectionError("Passive v3.0 is not available.")

    resolved = _resolved_pack(pack_id)
    compatible = resolved == v3.CALIBRATION_PACK_ID and scale_id == "mhc"
    if not compatible:
        if requested == V3_ID:
            raise BankSelectionError("Passive v3.0 requires the Cal-2027.01 r5 MHC calibration pack.")
        return _legacy("The selected calibration pack uses the legacy 8-item bank.")

    if domain not in (None, ""):
        domains = ("banking_model_risk", "clinical_protocols", "multi_agent_rfcs", "robotics_control")
        if not isinstance(domain, str) or domain not in domains:
            raise BankSelectionError("Unknown domain.")
    try:
        return load_v3_runtime(domain)
    except BankSelectionError:
        raise
    except (OSError, ValueError, KeyError, TypeError):
        if requested == V3_ID:
            raise BankSelectionError("Passive v3.0 is not available.")
        return _legacy("Passive v3.0 is not available, so the legacy 8-item bank is in use.")


def nearest_seat(data, judge, level):
    """The judge's r5 seat at this level, or the nearest calibrated level."""
    level = int(level)
    seat = data.seats.get((judge, level))
    if seat is not None:
        return seat
    candidates = [
        (abs(int(lv) - level), -int(lv), candidate)
        for (name, lv), candidate in data.seats.items()
        if name == judge
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda row: (row[0], row[1]))[2]


DOMAIN_LABELS = {
    "general": "General / undetected",
    "banking_model_risk": "Banking Model Risk",
    "clinical_protocols": "Clinical Protocols",
    "multi_agent_rfcs": "Multi-Agent RFCs",
    "robotics_control": "Robotics Control",
}

# Distinct vocabulary signals. A domain needs at least two different signals,
# and a tie between domains remains general.
DOMAIN_VOCABULARY = {
    "banking_model_risk": [
        "bank", "banks", "banking", "credit risk", "market risk", "liquidity risk",
        "model risk", "basel", "capital adequacy", "stress test", "stress testing",
        "loan", "loans", "mortgage", "mortgages", "default probability",
        "probability of default", "loss given default", "counterparty",
        "counterparties", "aml", "anti money laundering", "financial institution",
        "financial institutions", "sr 11 7", "credit portfolio", "underwriting",
    ],
    "clinical_protocols": [
        "patient", "patients", "clinical", "diagnosis", "diagnoses", "diagnostic",
        "treatment", "treatments", "symptoms", "symptom", "medication", "medications",
        "dosage", "dose", "physician", "physicians", "nurse", "nurses", "hospital",
        "sepsis", "triage", "blood pressure", "heart rate", "contraindication",
        "contraindications", "antibiotic", "antibiotics", "surgery", "prescription",
    ],
    "multi_agent_rfcs": [
        "multi agent", "multi agents", "agent to agent", "agents", "rfc", "rfcs",
        "orchestrator", "orchestration", "tool calling", "tool calls", "subagent",
        "subagents", "message passing", "consensus protocol", "agent protocol",
        "agent communication", "agent handoff", "agent handoffs", "mcp",
        "shared memory", "agent loop", "planner agent", "worker agents",
    ],
    "robotics_control": [
        "robot", "robots", "robotic", "robotics", "actuator", "actuators",
        "end effector", "gripper", "kinematics", "inverse kinematics", "servo",
        "servos", "lidar", "motor torque", "torque", "trajectory", "trajectories",
        "pid", "control loop", "joint angles", "manipulator", "odometry",
        "collision avoidance", "ros", "waypoint", "waypoints",
    ],
}
DOMAIN_MIN_SIGNALS = 2
AUDIT_FIELDS = (
    "domain_mode", "domain_detected", "domain_active", "items_active", "items_routed_around",
)


def detect_domain(text) -> str:
    """Deterministic offline domain detection from distinct vocabulary signals."""
    if isinstance(text, (list, tuple)):
        text = "\n".join(str(part) for part in text if part is not None)
    if not isinstance(text, str) or not text:
        return "general"
    normalized = " " + " ".join(re.findall(r"[a-z0-9]+", text.lower())) + " "
    scores = {}
    for domain, words in DOMAIN_VOCABULARY.items():
        scores[domain] = sum(1 for word in words if (" " + word + " ") in normalized)
    best = max(scores.values())
    if best < DOMAIN_MIN_SIGNALS:
        return "general"
    winners = [domain for domain, score in scores.items() if score == best]
    return winners[0] if len(winners) == 1 else "general"


def resolve_domain(mode, domain, text) -> dict:
    detected = detect_domain(text)
    if mode == "auto":
        active = detected
    elif mode == "manual":
        if domain in (None, ""):
            active = "general"
        elif isinstance(domain, str) and domain in DOMAIN_LABELS:
            active = domain
        else:
            raise BankSelectionError("Unknown domain.")
    else:
        raise BankSelectionError("Unknown domain mode.")
    return {"domain_mode": mode, "domain_detected": detected, "domain_active": active}


def domain_breakdown(domain=None, pack=None) -> dict:
    """Active and routed-around v3.0 items for one domain, from the sealed metadata."""
    pack = v3.load_passive_narrowband_v3() if pack is None else pack
    active_domain = "general" if domain in (None, "", "general") else domain
    selected = eligible_items(pack, None if active_domain == "general" else active_domain)
    selected_ids = {item["item_id"] for item in selected}
    active, routed = [], []
    for item in pack["items"]:
        tier = "core" if item.get("admissibility_status") == v3.STATUS_ADMISSIBLE else "conditional"
        if item["item_id"] in selected_ids:
            active.append({"id": item["item_id"], "tier": tier})
        elif active_domain == "general":
            routed.append({
                "id": item["item_id"], "tier": tier, "route_around_domain": None,
                "reason": "Conditional item held back (domain undetected)",
            })
        else:
            routed.append({
                "id": item["item_id"], "tier": tier, "route_around_domain": active_domain,
                "reason": "Domain DIF in " + DOMAIN_LABELS.get(active_domain, active_domain),
            })
    return {"items_active": active, "items_routed_around": routed}


def domain_filter_config() -> dict:
    pack = v3.load_passive_narrowband_v3()
    return {
        "total_items": len(pack["items"]),
        "domains": [
            {"key": key, "label": label} for key, label in DOMAIN_LABELS.items()
        ],
        "breakdowns": {key: domain_breakdown(key, pack) for key in DOMAIN_LABELS},
        "detector": {
            "vocabulary": {key: list(words) for key, words in DOMAIN_VOCABULARY.items()},
            "min_signals": DOMAIN_MIN_SIGNALS,
        },
    }


def domain_audit(mode, detected, bank) -> dict:
    """Audit record for the bank actually used by a run."""
    if bank and bank.get("pair_correlations_v3") is not None:
        active_domain = bank.get("domain") or "general"
        breakdown = domain_breakdown(active_domain)
        used = {item["item_id"] for item in bank.get("items") or []}
        if used != {row["id"] for row in breakdown["items_active"]}:
            raise BankSelectionError("Domain audit does not match the active item bank.")
        return {
            "domain_mode": mode,
            "domain_detected": detected,
            "domain_active": active_domain,
            **breakdown,
        }
    active_domain = "general"
    return {
        "domain_mode": mode,
        "domain_detected": detected,
        "domain_active": active_domain,
        "items_active": [
            {"id": item["item_id"], "tier": "legacy"} for item in (bank or {}).get("items") or []
        ],
        "items_routed_around": [],
    }
