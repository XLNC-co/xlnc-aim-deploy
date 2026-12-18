"""Read the judge pool, the tie groups, the pairs whose dependence is unknown and the seat rules from a calibration pack.

This file only reads data. The pack already holds the order (best MCpk first), so nothing is ranked here and nothing is
chosen here: pool_picker.py seats and fails over exactly as it does for any pool document.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from aim.deploy import pool_picker as JP

PACK_SCHEMA = "aim.deploy.rc_frozen_pack.v1"
UNKNOWN_LABEL = "dependence unknown, not independent"


class PackError(ValueError):
    pass


def load_pack(path: str | Path) -> dict:
    """The pack as a dict; it must carry the judge pool and the picker data (``pool_seating``)."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("schema") != PACK_SCHEMA:
        raise PackError(f"{path}: schema must be {PACK_SCHEMA!r}")
    if not isinstance(doc.get("judge_pool"), dict) or not isinstance(doc.get("pool_seating"), dict):
        raise PackError(f"{path}: the pack carries no judge_pool or pool_seating")
    return doc


def rules_from_pack(pack: Mapping[str, Any]) -> dict:
    """The seat rules, in the shape ``pool_wiring.order_status`` and ``deploy_availability`` read."""
    r = pack["pool_seating"].get("seat_rules")
    if not isinstance(r, Mapping):
        raise PackError("pool_seating.seat_rules is missing")
    m = r.get("min_seated_per_order")
    if isinstance(m, bool) or not isinstance(m, int) or m < 1:
        raise PackError("min_seated_per_order must be an int >= 1")
    for key in ("pcm_frame_judges", "certified_levels", "offered_levels"):
        if not isinstance(r.get(key), list):
            raise PackError(f"seat_rules.{key} must be a list")
    if not r["offered_levels"] or not r.get("pcm_frame"):
        raise PackError("seat_rules needs offered_levels and pcm_frame")
    return {"min_seated_per_order": m, "pcm_frame": str(r["pcm_frame"]),
            "offered_levels": sorted(int(k) for k in r["offered_levels"]),
            "pcm_frame_judges": sorted(map(str, r["pcm_frame_judges"])),
            "certified_levels": sorted(int(k) for k in r["certified_levels"]), "source": ""}


def pool_from_pack(pack: Mapping[str, Any], orders: Mapping[Any, Mapping[str, str]],
                   meta: Mapping[str, Mapping[str, str]], *, seats: int) -> dict:
    """The ``judge_pool.v1`` document for ``orders`` ({order: {item_block, situation_block}}), read from the pack.
    ``meta`` gives each judge's ``provider`` and ``model_id`` (every pool member must have one: the pool is never
    silently narrowed). The pairs whose dependence is unknown are recorded ``never_together``."""
    if isinstance(seats, bool) or not isinstance(seats, int) or seats < 1:
        raise JP.PoolError(JP.POOL_INVALID, f"seats must be an integer >= 1, got {seats!r}")
    ties = {}
    for row in pack["judges"]:
        for lv, cell in row["levels"].items():
            ties[(lv, row["id"])] = cell["tie_group"]
    out_orders: dict = {}
    for order in sorted(orders, key=lambda o: int(o)):
        k = int(order)
        ids = pack["judge_pool"].get(str(k))
        if not ids:
            raise JP.PoolError(JP.POOL_INVALID, f"the pack has no judge pool at L{k}")
        members = []
        for r, j in enumerate(ids, start=1):
            info = meta.get(j)
            if not info or not info.get("provider") or not info.get("model_id"):
                raise JP.PoolError(JP.POOL_INVALID, f"{j} is eligible at L{k} and has no provider or model id")
            members.append({"judge_id": j, "rank": r, "tie_group": ties[(str(k), j)],
                            "provider": str(info["provider"]), "model_id": str(info["model_id"])})
        never = [{"judges": sorted(p["judges"]), "reason": p["reason"]}
                 for p in pack["pool_seating"]["dependence_unknown_pairs"].get(str(k), [])]
        out_orders[str(k)] = {"order": orders[order].get("order", order), "item_block": orders[order]["item_block"],
                              "situation_block": orders[order]["situation_block"], "members": members,
                              "never_together": never, "not_in_pool": []}
    return {"schema": JP.POOL_SCHEMA, "rule_id": JP.POOL_RULE_ID, "seats_per_order": seats, "orders": out_orders}
