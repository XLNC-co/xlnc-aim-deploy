"""The public wiring of the judge pool: routes, the provider listing, availability, the launch seating and the order
status. The pool comes from the calibration pack (pool_pack.py); the rule is pool_picker.py.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from aim.deploy import pool_pack as PP
from aim.deploy import pool_picker as JP

STATUS = "UNCERTIFIED: routes, dependent pairs and seats per order are inputs that are not yet certified"
#: Deploy has one situation block (the person being measured) and one item block per MHC order
SITUATION_BLOCK = "SB_PERSON"


class PortInputError(ValueError):
    pass


def _load(path: str | Path, schema: str) -> dict:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or doc.get("schema") != schema:
        raise PortInputError(f"{path}: schema must be {schema!r}")
    return doc


def load_routes(path: str | Path) -> dict:
    """{judge_id: {provider, model_id}} from an ``aim.deploy.pool_failover_judge_routes.v1`` file."""
    doc = _load(path, "aim.deploy.pool_failover_judge_routes.v1")
    out = {}
    for j, r in (doc.get("routes") or {}).items():
        if not isinstance(r, Mapping) or not r.get("provider") or not r.get("model_id"):
            raise PortInputError(f"{path}: route of {j!r} needs provider and model_id")
        ra = r.get("removes_at")
        if ra is not None:
            _utc(ra)    # validates
        out[str(j)] = {"provider": str(r["provider"]), "model_id": str(r["model_id"]), "removes_at": ra}
    return out


def _utc(s: str):
    """An ISO-8601 instant with an explicit zone (``Z`` or an offset), as a timezone-aware datetime."""
    from datetime import datetime
    if not isinstance(s, str):
        raise PortInputError(f"not an ISO instant: {s!r}")
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise PortInputError(f"instant without a zone: {s!r}")
    return d


RUN_END_NOT_ZONED = "RUN_END_NOT_ZONED"
READ_TIME_NOT_ZONED = "READ_TIME_NOT_ZONED"


def instant_problem(s: Any) -> str:
    """"" for an ISO-8601 instant with an explicit zone; else the reason it is not one. A naive or unreadable run_end / read_at is a PAUSE with a code, never an exception."""
    from datetime import datetime
    if not isinstance(s, str):
        return f"not an ISO instant: {s!r}"
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return f"not an ISO instant: {s!r}"
    return "" if d.tzinfo is not None else f"instant without a zone: {s!r}"


class RunEndNotZoned(JP.PoolError):
    """launch(): the run_end is not a zoned instant, so no order can be seated (a pause, like POOL_EXHAUSTED)."""

    def __init__(self, detail: str) -> None:
        super().__init__(RUN_END_NOT_ZONED, detail)


PAIR_TOO_THIN = "PAIR_TOO_THIN"


def deploy_base(levels: Sequence[int]) -> dict:
    """The planned-design frame the engine's seating and B1/B2 check read: one item block per order, one person."""
    return {"judge_family": {}, "items_by_block": {f"IB_L{k}": [f"item_L{k}"] for k in levels},
            "situations_by_block": {SITUATION_BLOCK: ["person"]}}


def build_design(pack: Any, levels: Sequence[int], routes: Mapping[str, Mapping[str, str]], *, seats: int,
                 rules: Mapping[str, Any]) -> dict:
    """A design carrying ``judge_pool`` (judge_pool.v1) for ``levels`` with planned rows = its nominal seating, checked
    with ``pool_picker.check_pool`` exactly as the engine checks a declared design."""
    levels = sorted(int(k) for k in levels)
    orders = {k: {"order": k, "item_block": f"IB_L{k}", "situation_block": SITUATION_BLOCK} for k in levels}
    pool = PP.pool_from_pack(pack, orders, routes, seats=seats)
    base = deploy_base(levels)
    base["judge_family"] = {j: j for j in JP.all_members(pool)}
    try:
        planned = JP.nominal_planned(pool, base["items_by_block"], base["situations_by_block"], base["judge_family"])
    except JP.PoolExhausted as exc:     # check_pool's own wording for a pool that cannot seat its design at all
        raise JP.PoolError(JP.POOL_INVALID, "even with every member reachable the pool cannot seat the design: "
                                            f"{exc.detail}") from None
    JP.check_pool(pool, planned, base["judge_family"], base["items_by_block"], base["situations_by_block"])
    return dict(base, planned=planned, judge_pool=pool)


def listing_from_file(path: str | Path, *, drop: Iterable[str] = ()) -> Callable[[str], Optional[str]]:
    """``listed(model_id)`` from a saved provider listing ({"data": [{"id": ...}]}): None when the model is listed
    exactly once (the engine's provider_listing rule), else the reason. ``drop`` removes ids (a dated retirement)."""
    data = json.loads(Path(path).read_text(encoding="utf-8")).get("data") or []
    ids = [str(m.get("id")) for m in data]
    gone = set(drop)

    def listed(model: str) -> Optional[str]:
        if model in gone:
            return f"{model} retired (dated retirement applied to the saved listing)"
        n = ids.count(model)
        return None if n == 1 else f"{model} is listed {n} times by the provider"
    return listed


def performers(routes: Mapping[str, Mapping[str, str]]) -> dict:
    return {j: {"model_id": r["model_id"]} for j, r in routes.items()}


SKIP_NO_PCM_ROW = "NO_PCM_ROW"
SKIP_REMOVES_BEFORE_RUN_END = "REMOVES_BEFORE_RUN_END"


def deploy_availability(design: Mapping[str, Any], routes: Mapping[str, Mapping[str, Any]],
                        listed: Callable[[str], Optional[str]], rules: Mapping[str, Any], *, run_end: str
                        ) -> Callable[[str], Optional[str]]:
    """``available(judge)`` for launch and failover: NO_PCM_ROW for a judge with no scoring row in the
    production frame; REMOVES_BEFORE_RUN_END for a route whose removes_at is at or before ``run_end`` (the
    latest instant the run could still be reading, ISO with a zone); then the code's own ``pool_picker.availability``."""
    end = _utc(run_end)
    frame = set(rules["pcm_frame_judges"])
    code = JP.availability(design["judge_pool"], performers(routes), listed)

    def available(j: str) -> Optional[str]:
        if j not in frame:
            return f"{SKIP_NO_PCM_ROW}: {j} has no scoring row in frame {rules['pcm_frame']}"
        ra = (routes.get(j) or {}).get("removes_at")
        if ra is not None and _utc(ra) <= end:
            return f"{SKIP_REMOVES_BEFORE_RUN_END}: {routes[j]['model_id']} removes at {ra}, run may read until {run_end}"
        return code(j)
    return available


def launch(design: Mapping[str, Any], routes: Mapping[str, Mapping[str, Any]], listed: Callable[[str], Optional[str]],
           *, rules: Mapping[str, Any], run_end: str) -> dict:
    """``pool_picker.seat_at_launch`` with ``deploy_availability`` (PoolExhausted when no seating meets B1/B2)."""
    bad_end = instant_problem(run_end)
    if bad_end:
        raise RunEndNotZoned(f"run_end: {bad_end}")        # a pause (PoolError), not a ValueError
    avail_raw = deploy_availability(design, routes, listed, rules, run_end=run_end)
    pool = design["judge_pool"]
    return JP.seat_at_launch(pool, design, avail_raw)         # the engine's own path, unchanged


def seating_report(design: Mapping[str, Any], seating: Mapping[str, Any]) -> dict:
    pool = design["judge_pool"]
    out = {}
    for k in sorted(pool["orders"], key=lambda s: int(s)):
        e = pool["orders"][k]
        out[f"L{k}"] = {"pool_ranked": [m["judge_id"] for m in e["members"]],
                        "seated": list(seating["seated"].get(k, [])),
                        "skipped": [s for s in seating["skipped"] if str(s["order"]) == str(k)],
                        "added_for_links": [a for a in seating["expanded"] if str(a["order"]) == str(k)],
                        "never_together": e["never_together"], "not_in_pool": e["not_in_pool"]}
    return out


ORDER_OK = "ORDER_OK"
#: an offered order that cannot seat min_seated_per_order eligible, NO-flagged judges (such an order pauses with
#: reason AWAITING_JUDGES)
ORDER_PAUSED_AWAITING_JUDGES = "ORDER_PAUSED_AWAITING_JUDGES"
ORDER_PAUSED_ONE_SEAT = ORDER_PAUSED_AWAITING_JUDGES          # older name, same status
ORDER_PAUSED_NO_PCM_ROW = "ORDER_PAUSED_NO_PCM_ROW"
ORDER_NOT_OFFERED = "ORDER_NOT_OFFERED"                            # a level outside the rules' offered_levels
AWAITING_JUDGES = "AWAITING_JUDGES"
LEVEL_NOT_OFFERED = "LEVEL_NOT_OFFERED"
LEVEL_CERTIFIED = "CERTIFIED_LEVEL"
LEVEL_UNCERTIFIED = "UNCERTIFIED_LEVEL"


def load_order_rules(path: str | Path) -> dict:
    """``aim.deploy.pool_failover_seat_rules.v1``: min_seated_per_order, pcm_frame, pcm_frame_judges (judges with a
    scoring row), certified_levels (boundary-certified, for labels) and offered_levels (L8 to L12 are offered)."""
    doc = _load(path, "aim.deploy.pool_failover_seat_rules.v1")
    m = doc.get("min_seated_per_order")
    if isinstance(m, bool) or not isinstance(m, int) or m < 1:
        raise PortInputError(f"{path}: min_seated_per_order must be an int >= 1")
    for key in ("pcm_frame_judges", "certified_levels", "offered_levels"):
        if not isinstance(doc.get(key), list):
            raise PortInputError(f"{path}: {key} must be a list")
    if not doc["offered_levels"]:
        raise PortInputError(f"{path}: offered_levels must not be empty")
    if not doc.get("pcm_frame"):
        raise PortInputError(f"{path}: pcm_frame is required")
    if "not_offered_levels" in doc:
        raise PortInputError(f"{path}: not_offered_levels is retired; use offered_levels")
    return {"min_seated_per_order": m, "pcm_frame": str(doc["pcm_frame"]),
            "offered_levels": sorted(int(k) for k in doc["offered_levels"]),
            "pcm_frame_judges": sorted(map(str, doc["pcm_frame_judges"])),
            "certified_levels": sorted(int(k) for k in doc["certified_levels"]), "source": str(doc.get("source", ""))}


def _awaiting(k: Any, why: str) -> str:
    return f"{AWAITING_JUDGES}: L{int(k)} {why}"


def _level_label(k, rules, *, seated_js=()) -> str:
    """CERTIFIED_LEVEL for a boundary-certified order."""
    k = int(k)
    return LEVEL_CERTIFIED if k in rules["certified_levels"] else LEVEL_UNCERTIFIED


def order_status(seated: Mapping[str, Sequence[str]], rules: Mapping[str, Any], *,
                 seating: Optional[Mapping[str, Any]] = None, run_end: Optional[str] = None) -> dict:
    """Per order: {status, reason, level_label, seated, no_pcm_row}.
    ORDER_NOT_OFFERED (reason LEVEL_NOT_OFFERED) for a level outside the rules' offered_levels; else
    ORDER_PAUSED_AWAITING_JUDGES (reason AWAITING_JUDGES) when fewer than min_seated_per_order eligible,
    NO-flagged judges are seated (the only order pause); ORDER_PAUSED_NO_PCM_ROW is a
    defensive check launch/failover can no longer produce; else ORDER_OK (reason empty)."""
    out = {}
    frame = set(rules["pcm_frame_judges"])
    if run_end is not None and instant_problem(run_end):          # pause every order, never raise
        return _run_end_pause(sorted(int(k) for k in seated), rules, instant_problem(run_end), seated=seated)
    for k in sorted(seated, key=lambda s: int(s)):
        js = list(seated[k])
        bad = sorted(j for j in js if j not in frame)
        reason = ""
        src = ((seating or {}).get("seat_source") or {}).get(str(k), "pool")
        if int(k) not in rules["offered_levels"]:
            st, reason = ORDER_NOT_OFFERED, f"{LEVEL_NOT_OFFERED}: L{int(k)} is not in offered_levels {rules['offered_levels']}"
        elif len(js) < rules["min_seated_per_order"]:
            st, reason = ORDER_PAUSED_AWAITING_JUDGES, _awaiting(
                k, f"seats {len(js)} of {rules['min_seated_per_order']} eligible, NO-flagged judges")
        elif bad:
            st = ORDER_PAUSED_NO_PCM_ROW
        else:
            st = ORDER_OK
        out[str(k)] = {"status": st, "reason": reason,
                       "level_label": _level_label(k, rules, seated_js=js),
                       "seated": js, "no_pcm_row": bad}
        if seating is not None:
            out[str(k)]["seat_source"] = src
            if str(k) in (seating.get("seat_status") or {}):
                out[str(k)]["seat_status"] = seating["seat_status"][str(k)]
    return out


ORDER_PAUSED_RUN_END_NOT_ZONED = "ORDER_PAUSED_RUN_END_NOT_ZONED"


def _run_end_pause(levels: Sequence[int], rules: Mapping[str, Any], why: str, *,
                   seated: Optional[Mapping[str, Sequence[str]]] = None) -> dict:
    """Every order paused with reason RUN_END_NOT_ZONED (a run whose latest end is unknown cannot be
    checked against a route's removes_at or a deadline, so it does not run)."""
    out = {}
    for k in levels:
        if int(k) not in rules["offered_levels"]:
            st = {"status": ORDER_NOT_OFFERED, "reason": f"{LEVEL_NOT_OFFERED}: L{int(k)} is not in offered_levels"}
        else:
            st = {"status": ORDER_PAUSED_RUN_END_NOT_ZONED, "reason": f"{RUN_END_NOT_ZONED}: L{int(k)} run_end: {why}"}
        js = list((seated or {}).get(str(k), []))
        out[str(int(k))] = dict(st, level_label=_level_label(k, rules, seated_js=js), seated=js, no_pcm_row=[])
    return out


def paused_order_status(levels: Sequence[int], exc: Exception, rules: Mapping[str, Any], *,
                        run_end: Optional[str] = None) -> dict:
    """Order status when the rule cannot seat a design at all (pool_picker.PoolError: POOL_EXHAUSTED / POOL_INVALID):
    every offered order of the design is ORDER_PAUSED_AWAITING_JUDGES with the rule's detail; an order outside
    offered_levels is ORDER_NOT_OFFERED."""
    out = {}
    if isinstance(exc, RunEndNotZoned) or (run_end is not None and instant_problem(run_end)):
        return _run_end_pause([int(x) for x in sorted(levels, key=int)], rules,
                              getattr(exc, "detail", None) or instant_problem(run_end))
    for k in sorted(int(x) for x in levels):
        if k not in rules["offered_levels"]:
            st = {"status": ORDER_NOT_OFFERED, "reason": f"{LEVEL_NOT_OFFERED}: L{k} is not in offered_levels"}
        else:
            st = {"status": ORDER_PAUSED_AWAITING_JUDGES,
                  "reason": _awaiting(k, f"cannot seat {rules['min_seated_per_order']} judges "
                                         f"({getattr(exc, 'code', type(exc).__name__)}: {getattr(exc, 'detail', exc)})")}
        out[str(k)] = dict(st, level_label=_level_label(k, rules, seated_js=()),
                           seated=[], no_pcm_row=[])
    return out


def failover_status(event: Mapping[str, Any], rules: Mapping[str, Any]) -> dict:
    """After ``pool_picker.failover``: the order status of its new seating (``seated_after``); an order the failover
    left with fewer than two judges pauses (a judge with no PCM row cannot be promoted)."""
    return order_status(event["seated_after"], rules)


__all__ = ["SKIP_NO_PCM_ROW", "SKIP_REMOVES_BEFORE_RUN_END", "deploy_availability", "ORDER_OK", "ORDER_NOT_OFFERED",
           "RUN_END_NOT_ZONED", "READ_TIME_NOT_ZONED", "ORDER_PAUSED_RUN_END_NOT_ZONED", "instant_problem", "RunEndNotZoned",
           "ORDER_PAUSED_ONE_SEAT", "ORDER_PAUSED_AWAITING_JUDGES", "AWAITING_JUDGES", "LEVEL_NOT_OFFERED",
           "paused_order_status", "ORDER_PAUSED_NO_PCM_ROW", "LEVEL_CERTIFIED", "LEVEL_UNCERTIFIED", "load_order_rules",
           "order_status", "failover_status", "STATUS", "PortInputError", "load_routes",
           "PAIR_TOO_THIN", "deploy_base", "build_design", "listing_from_file", "performers", "launch", "seating_report"]
