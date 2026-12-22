"""Checks of the Cal-2027.01 pack against the published table, and the seating of one level from it.

Seating and failover are aim/deploy/pool_picker.py, pool_pack.py and pool_wiring.py, unchanged. This module only
checks: the pack, the routes file and the published table must describe the same seats, and the pack order must be
the MCpk order of the table under the tie rule. It adds the family rule when more than one seat is asked for, and it
words the skip of a seat that has no seat standard error. It reads no clock, no environment variable and no network.
"""
from __future__ import annotations

import itertools
import re
from datetime import datetime
from typing import Any, Mapping, Sequence

from aim.deploy import pool_pack as PP
from aim.deploy import pool_picker as JP
from aim.deploy import pool_wiring as PF
from aim.deploy import seat_data as sd

TIE_EPS = 1e-9
SEAT_PACK_INVALID = "SEAT_PACK_INVALID"
POOL_RANKING_MISMATCH = JP.POOL_RANKING_MISMATCH
ONE_LEVEL_ONLY = "ONE_LEVEL_ONLY"
SEAT_SE_MISSING = "SEAT_SE_MISSING"
SAME_FAMILY_GROUP = "SAME_FAMILY_GROUP"
PROVIDER = "hosted"

# The texts of this module; values in angle brackets are filled in.
PACK_INVALID_TEXT = "SEAT_PACK_INVALID: the pack or the routes file cannot be used, or the pack, the routes file and the published table do not describe the same seats."
RANKING_TEXT = "POOL_RANKING_MISMATCH: at L<level> the pack order is not the MCpk order of the published table."
ONE_LEVEL_TEXT = "ONE_LEVEL_ONLY: the Cal-2027.01 picker seats one level per order; <n> levels were given."
NO_SEAT_SE_TEXT = ("SEAT_SE_MISSING: <identity> at L<level> has no seat standard error, so the scorer would refuse its "
                   "ratings. Skipped.")
FAMILY_TEXT = "SAME_FAMILY_GROUP: <label>"

_FIELD = re.compile(r"<([a-z]+)>")
_DATE_SUFFIX = re.compile(r"@\d{4}-\d{2}-\d{2}$")


class SeatPackError(JP.PoolError):
    """A pause of the picker: code is SEAT_PACK_INVALID, POOL_RANKING_MISMATCH or ONE_LEVEL_ONLY, and detail is the
    whole sentence, code first, as the pause document prints it."""

    def __init__(self, code: str, message: str) -> None:
        ValueError.__init__(self, message)
        self.code = code
        self.detail = message


def render(template: str, **values: Any) -> str:
    """The template with each named field filled in; a field that is not given raises KeyError."""
    return _FIELD.sub(lambda m: str(values[m.group(1)]), template)


def one_level_only(n_levels: int) -> SeatPackError:
    return SeatPackError(ONE_LEVEL_ONLY, render(ONE_LEVEL_TEXT, n=n_levels))


def _byte_key(identity: str) -> bytes:
    return identity.encode("utf-8")


def _uncapped(seat: Any) -> float:
    # No uncapped MCpk is published for this calibration; it equals MCpk.
    return seat.mcpk


def _anchored_groups(members: Sequence[Any], value) -> list:
    """Cut an ordered list into groups. A group opens at its first member (the anchor) and takes each following
    member whose value differs from the anchor's by at most TIE_EPS; the comparison is always with the anchor."""
    groups: list = []
    for m in members:
        if groups and abs(value(groups[-1][0]) - value(m)) <= TIE_EPS:
            groups[-1].append(m)
        else:
            groups.append([m])
    return groups


def expected_order(seats_at_level: Sequence[Any]) -> list:
    """[(identity, tie_group)] in the order of the tie rule: MCpk, highest first, exactly equal values in byte order
    of the identity; tie groups anchored at their first member; inside a group the uncapped MCpk, grouped again the
    same way; inside a sub-group the smaller MCpk standard error first when every member has one, else byte order."""
    ranked = sorted(seats_at_level, key=lambda s: (-s.mcpk, _byte_key(s.identity)))
    out = []
    for number, group in enumerate(_anchored_groups(ranked, lambda s: s.mcpk)):
        group = sorted(group, key=lambda s: (-_uncapped(s), _byte_key(s.identity)))
        for sub in _anchored_groups(group, _uncapped):
            if all(s.mcpk_se is not None for s in sub):
                sub = sorted(sub, key=lambda s: (s.mcpk_se, _byte_key(s.identity)))
            else:
                sub = sorted(sub, key=lambda s: _byte_key(s.identity))
            out.extend((s.identity, number) for s in sub)
    return out


def _seats_at(data: Any, level: int) -> list:
    return sorted((s for s in data.seats.values() if s.level == level), key=lambda s: s.rank_within_order)


def _instant(text: Any) -> datetime:
    if not isinstance(text, str):
        raise ValueError(text)
    when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if when.tzinfo is None:
        raise ValueError(text)
    return when


def _is_int(value: Any, want: int) -> bool:
    return type(value) is int and value == want


def _same_seats(pack: Mapping, routes: Mapping, data: Any) -> bool:
    """True when the pack, the routes and the published table describe the same seats (every rule but the order)."""
    levels = list(getattr(data, "levels", sd.LEVELS))
    keys = [str(level) for level in levels]
    ps = pack["pool_seating"]
    rules = ps["seat_rules"]
    if pack["schema"] != PP.PACK_SCHEMA or rules["offered_levels"] != levels or rules["certified_levels"] != []:
        return False
    if not _is_int(rules["min_seated_per_order"], 1) or pack["rater_pair_terms"] != []:
        return False
    if ps["dependence_unknown_pairs"] != {k: [] for k in keys}:
        return False
    pins = pack["pins"]
    if pins["published_table_sha256"] != data.table_sha256 or pins["step_values_sha256"] != data.step_values_sha256:
        return False
    if rules["pcm_frame"] != getattr(data, "step_file", sd.STEP_FILE) + " sha256 " + data.step_values_sha256:
        return False
    rows = {}
    for row in pack["judges"]:
        if row["id"] in rows:
            return False
        rows[row["id"]] = row
    cells = {(identity, int(k)) for identity, row in rows.items() for k in row["levels"]}
    if cells != set(data.seats) or set(pack["judge_pool"]) != set(keys):
        return False
    for level, k in zip(levels, keys):
        members = pack["judge_pool"][k]
        seats = {s.identity: s for s in _seats_at(data, level)}
        if len(members) != len(set(members)) or set(members) != set(seats):
            return False
        for identity in members:
            cell, seat = rows[identity]["levels"][k], seats[identity]
            if type(cell["tie_group"]) is not int or type(cell["pool_position"]) is not int:
                return False
            if (cell["mcpk"], cell["mcpk_se"], cell["seat_scoring"]) != (seat.mcpk, seat.mcpk_se, seat.seat_scoring):
                return False
        model_ids = [routes[identity]["model_id"] for identity in members]
        if len(model_ids) != len(set(model_ids)):
            return False
    scored = {s.identity for s in data.seats.values() if s.seat_scoring == "SCORED"}
    refused = {s.identity for s in data.seats.values() if s.seat_scoring == "REFUSED"}
    frame = rules["pcm_frame_judges"]
    if scored & refused or len(frame) != len(set(frame)) or set(frame) != scored:
        return False
    if set(routes) != set(rows):
        return False
    for identity, route in routes.items():
        if route["provider"] != PROVIDER or route["model_id"] != _DATE_SUFFIX.sub("", identity):
            return False
        cutoffs = {s.not_pickable_after for s in data.seats.values() if s.identity == identity}
        if len(cutoffs) != 1:
            return False
        (cutoff,) = cutoffs
        removes_at = route.get("removes_at")
        if cutoff is None:
            if removes_at is not None:
                return False
        elif removes_at is None or _instant(removes_at) != datetime.fromisoformat(cutoff):
            return False
    return True


def check_pack(pack: Mapping, routes: Mapping, data: Any) -> None:
    """Raises SeatPackError: SEAT_PACK_INVALID unless the pack, the routes (as pool_wiring.load_routes returns them)
    and the published table describe the same seats; POOL_RANKING_MISMATCH when, at a level, the pack order, a tie
    group or a pool position differs from the order of the tie rule and the table's rank_within_order."""
    try:
        same = _same_seats(pack, routes, data)
    except (KeyError, TypeError, ValueError, AttributeError):
        same = False
    if not same:
        raise SeatPackError(SEAT_PACK_INVALID, PACK_INVALID_TEXT)
    rows = {row["id"]: row for row in pack["judges"]}
    for level in getattr(data, "levels", sd.LEVELS):
        k = str(level)
        seats = _seats_at(data, level)
        rank = {s.identity: s.rank_within_order for s in seats}
        want = expected_order(seats)
        got = [(identity, rows[identity]["levels"][k]["tie_group"]) for identity in pack["judge_pool"][k]]
        positions = [rows[identity]["levels"][k]["pool_position"] for identity in pack["judge_pool"][k]]
        order_ranks = [rank[identity] for identity, _group in want]
        if got != want or positions != list(range(1, len(want) + 1)) or order_ranks != positions:
            raise SeatPackError(POOL_RANKING_MISMATCH, render(RANKING_TEXT, level=level))


def family_pairs(level: int, data: Any) -> list:
    """never_together entries for every two members of the level with the same family group, unknown included."""
    pairs = []
    for a, b in itertools.combinations(_seats_at(data, level), 2):
        if a.family_group == b.family_group:
            pairs.append({"judges": sorted([a.identity, b.identity]),
                          "reason": render(FAMILY_TEXT, label=a.family_group)})
    return pairs


def seat_one_level(pack: Mapping, routes: Mapping, listed, data: Any, *, level: int, seats: int,
                   run_end: str) -> dict:
    """check_pack, then the unchanged picker for one level: {rules, design, seating, orders}. With more than one seat
    the family pairs are added to the level's never_together list and the pool is checked again. A skip of a member
    whose seat is REFUSED is worded as the scorer's reason. Raises pool_picker.PoolError for a pause."""
    check_pack(pack, routes, data)
    rules = PP.rules_from_pack(pack)
    design = PF.build_design(pack, [level], routes, seats=seats, rules=rules)
    if seats > 1:
        entry = design["judge_pool"]["orders"][str(level)]
        have = {tuple(p["judges"]) for p in entry["never_together"]}
        entry["never_together"].extend(p for p in family_pairs(level, data) if tuple(p["judges"]) not in have)
        design["planned"] = JP.nominal_planned(design["judge_pool"], design["items_by_block"],
                                               design["situations_by_block"], design["judge_family"])
        JP.check_pool(design["judge_pool"], design["planned"], design["judge_family"], design["items_by_block"],
                      design["situations_by_block"])
    seating = PF.launch(design, routes, listed, rules=rules, run_end=run_end)
    orders = PF.seating_report(design, seating)
    report = orders["L%d" % level]
    report["skipped"] = [dict(entry) for entry in report["skipped"]]
    for entry in report["skipped"]:
        seat = data.seats.get((entry["judge_id"], level))
        if str(entry["reason"]).startswith(PF.SKIP_NO_PCM_ROW) and seat is not None \
                and seat.seat_scoring == "REFUSED":
            entry["reason"] = render(NO_SEAT_SE_TEXT, identity=seat.identity, level=level)
    return {"rules": rules, "design": design, "seating": seating, "orders": orders}


__all__ = ["TIE_EPS", "SEAT_PACK_INVALID", "POOL_RANKING_MISMATCH", "ONE_LEVEL_ONLY", "SEAT_SE_MISSING",
           "SAME_FAMILY_GROUP", "PROVIDER", "SeatPackError", "render", "one_level_only", "expected_order",
           "check_pack", "family_pairs", "seat_one_level"]
