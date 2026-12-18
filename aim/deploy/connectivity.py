"""B1 and B2 of a planned judge seating: one connected component, and at least two linking judges per order
in a multi-order design (a linking judge is seated at more than one order). numpy and the standard library only.

A planned design is a dict::

    {"judge_family": {judge_id: family},
     "items_by_block": {item_block: [item_id, ...]},
     "situations_by_block": {situation_block: [situation_id, ...]},
     "planned": [{"judge_id", "order", "item_block", "situation_block"}, ...]}
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

import numpy as np


DEFAULT_MIN_LINKING_JUDGES = 2
DEFAULT_SITUATIONS_PER_ITEM = 30
DEFAULT_SITUATIONS_PER_CATEGORY = 10


class ConnectivityError(ValueError):
    """The design or observations cannot be read in the documented input forms."""


# --------------------------------------------------------------------------------------------------------------
# Normalizing inputs
# --------------------------------------------------------------------------------------------------------------

def _is_design(x: Any) -> bool:
    return isinstance(x, Mapping) and "planned" in x


def _design_cells(design: Mapping[str, Any]):
    """Yield ``(judge, order, item, situation)`` for every planned (judge, item, situation) cell."""
    ibb = design.get("items_by_block") or {}
    sbb = design.get("situations_by_block") or {}
    for a in design["planned"]:
        ib, sb = a["item_block"], a["situation_block"]
        if ib not in ibb or sb not in sbb:
            raise ConnectivityError(f"planned assignment names an unknown block: {a!r}")
        for s in sbb[sb]:
            for i in ibb[ib]:
                yield (a["judge_id"], a["order"], i, s)


def _obs_rows(obs: Iterable[Any]):
    """Yield ``(judge, order, item, situation, score)`` from observation rows (dicts)."""
    for r in obs:
        if not isinstance(r, Mapping):
            raise ConnectivityError("observation rows must be dicts")
        s = r.get("situation_id", r.get("person_id"))
        j = r.get("judge_id", r.get("rater_id"))
        if s is None or j is None or "item_id" not in r:
            raise ConnectivityError(f"observation row lacks situation, item or judge: {r!r}")
        yield (j, r.get("order"), r["item_id"], s, r.get("score"))


def _cells(x: Any) -> list:
    """``[(judge, order, item, situation, score or None), ...]`` from a planned design or observation rows."""
    if _is_design(x):
        return [(j, o, i, s, None) for j, o, i, s in _design_cells(x)]
    return list(_obs_rows(x))


class _UF:
    def __init__(self) -> None:
        self.p: dict = {}

    def find(self, a):
        self.p.setdefault(a, a)
        root = a
        while self.p[root] != root:
            root = self.p[root]
        while self.p[a] != root:
            self.p[a], a = root, self.p[a]
        return root

    def union(self, a, b) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def _sort_key(v: Any):
    return (str(type(v).__name__), str(v))


def _components(cells: Sequence[tuple]) -> list:
    """Node-id lists (``j:``, ``i:``, ``s:`` prefixes), one per connected component of the situation by item by judge
    graph; each list sorted, the lists sorted by their first member."""
    uf = _UF()
    for j, _o, i, s, _x in cells:
        uf.union(f"j:{j}", f"i:{i}")
        uf.union(f"i:{i}", f"s:{s}")
    groups: dict = {}
    for n in list(uf.p):
        groups.setdefault(uf.find(n), []).append(n)
    return sorted((sorted(g) for g in groups.values()), key=lambda g: g[0])


def _order_key(o: Any):
    return (0, o) if isinstance(o, (int, float)) and not isinstance(o, bool) else (1, str(o))


def _seats(cells: Sequence[tuple]) -> dict:
    seats: dict = {}
    for j, o, _i, _s, _x in cells:
        seats.setdefault(j, set()).add(o)
    return {j: sorted(os_, key=_order_key) for j, os_ in sorted(seats.items(), key=lambda kv: _sort_key(kv[0]))}


# --------------------------------------------------------------------------------------------------------------
# B1 to B3
# --------------------------------------------------------------------------------------------------------------

@dataclass
class ConnectivityResult:
    """B1, B2 and B3 on a design or on data. ``passed`` is true when none of the three fails."""

    b1: dict
    b2: dict
    b3: dict
    components: list = field(default_factory=list)
    seats: dict = field(default_factory=dict)
    linking_judges_by_order: dict = field(default_factory=dict)
    orders: list = field(default_factory=list)
    reference_order: Any = None
    full_rank: bool = True
    excluded: dict = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return bool(self.b1["pass"] and self.b2["pass"] and self.b3["pass"])

    @property
    def broken(self) -> list:
        return [k.upper() for k in ("b1", "b2", "b3") if not getattr(self, k)["pass"]]

    def to_doc(self) -> dict:
        return {"b1": self.b1, "b2": self.b2, "b3": self.b3, "passed": self.passed, "broken": self.broken,
                "components": self.components, "seats": {str(j): list(o) for j, o in self.seats.items()},
                "linking_judges_by_order": {str(o): list(js) for o, js in self.linking_judges_by_order.items()},
                "orders": list(self.orders), "reference_order": self.reference_order,
                "full_rank": self.full_rank, "excluded": self.excluded}


def seat_design_matrix(seats: Mapping[Any, Sequence[Any]], reference_order: Any):
    """Rows are (judge, order) seats; columns are the judge effects then the order effects (reference order fixed
    at 0). Its rank decides whether judge and order effects are separately identified."""
    rows = [(j, o) for j, os_ in seats.items() for o in os_]
    js = sorted(seats, key=_sort_key)
    os_ = sorted({o for _, o in rows if o != reference_order}, key=_order_key)
    X = np.zeros((len(rows), len(js) + len(os_)))
    for k, (j, o) in enumerate(rows):
        X[k, js.index(j)] = 1.0
        if o != reference_order:
            X[k, len(js) + os_.index(o)] = 1.0
    return rows, js, os_, X


def _pick_reference(orders: Sequence[Any], reference_order: Any) -> Any:
    if reference_order is not None and reference_order in orders:
        return reference_order
    return orders[len(orders) // 2] if orders else None


def _linking_by_order(seats: Mapping[Any, Sequence[Any]], orders: Sequence[Any]) -> dict:
    return {o: sorted((j for j, os_ in seats.items() if o in os_ and len(os_) > 1), key=_sort_key) for o in orders}


def _check_cells(cells: Sequence[tuple], *, floors: Optional[Mapping[str, int]], min_linking_judges: int,
                 reference_order: Any, n_categories: Optional[int]) -> ConnectivityResult:
    floors = dict(floors or {})
    per_item = int(floors.get("situations_per_item", DEFAULT_SITUATIONS_PER_ITEM))
    per_cat = int(floors.get("situations_per_category", DEFAULT_SITUATIONS_PER_CATEGORY))

    comps = _components(cells)
    b1 = {"pass": len(comps) == 1 and bool(cells), "n_components": len(comps),
          "components": comps if len(comps) != 1 else [], "limit": "one connected component"}
    if not cells:
        b1["detail"] = "no data"

    seats = _seats(cells)
    orders = sorted({o for _j, o, _i, _s, _x in cells}, key=_order_key)
    ref = _pick_reference(orders, reference_order)
    links = _linking_by_order(seats, orders)
    rows, js, os_, X = seat_design_matrix(seats, ref)
    full_rank = bool(X.size == 0 or int(np.linalg.matrix_rank(X)) == X.shape[1])
    order_status: dict = {}
    for o in orders:
        n = len(links[o])
        if len(orders) == 1:
            order_status[str(o)] = "OK (single order)"
        elif n == 0:
            order_status[str(o)] = "DISCONNECTED (no judge shared with another order; local scale only)"
        elif n < min_linking_judges:
            order_status[str(o)] = (f"INCONCLUSIVE for cross-order claims involving this order "
                                    f"({n} linking judge, minimum {min_linking_judges})")
        else:
            order_status[str(o)] = "OK"
    multi = len(orders) > 1
    # Order components: orders are linked only through judges seated at more than one order.
    uf = _UF()
    for j, os_j in seats.items():
        for o in os_j:
            uf.union(f"j:{j}", f"o:{o}")
    order_components: dict = {}
    for o in orders:
        order_components.setdefault(uf.find(f"o:{o}"), []).append(o)
    b2_pass = (not multi) or (all(len(links[o]) >= min_linking_judges for o in orders) and full_rank
                              and len(order_components) == 1)
    b2 = {"pass": bool(b2_pass), "multi_order": multi, "min_linking_judges": min_linking_judges,
          "reference_order": ref, "order_status": order_status,
          "short_orders": [o for o in orders if multi and len(links[o]) < min_linking_judges],
          "order_components": list(order_components.values()), "seat_design_full_rank": full_rank,
          "limit": f"at least {min_linking_judges} linking judges per order in a multi-order design"}

    # B3 support: distinct situations per item, and per (item, category) when scores are present.
    sit_by_item: dict = {}
    sit_by_cat: dict = {}
    scored = any(x is not None for *_r, x in cells)
    for _j, _o, i, s, x in cells:
        sit_by_item.setdefault(i, set()).add(s)
        if x is not None:
            sit_by_cat.setdefault(i, {}).setdefault(int(x), set()).add(s)
    short_items = sorted(((i, len(v)) for i, v in sit_by_item.items() if len(v) < per_item),
                         key=lambda t: _sort_key(t[0]))
    short_cats = []
    if scored:
        for i in sorted(sit_by_cat, key=_sort_key):
            cats = range(n_categories) if n_categories else sorted(sit_by_cat[i])
            for c in cats:
                n = len(sit_by_cat[i].get(c, ()))
                if n < per_cat:
                    short_cats.append({"item_id": i, "category": int(c), "situations": n})
    b3 = {"pass": bool(cells) and not short_items and not short_cats,
          "situations_per_item_floor": per_item, "situations_per_category_floor": per_cat,
          "short_items": [{"item_id": i, "situations": n} for i, n in short_items],
          "short_categories": short_cats,
          "min_situations_per_item": min((len(v) for v in sit_by_item.values()), default=0),
          "categories_checked": bool(scored)}
    return ConnectivityResult(b1=b1, b2=b2, b3=b3, components=comps, seats=seats,
                              linking_judges_by_order=links, orders=orders, reference_order=ref,
                              full_rank=full_rank)


def check_connectivity(design_or_obs: Any, *, floors: Optional[Mapping[str, int]] = None,
                       min_linking_judges: int = DEFAULT_MIN_LINKING_JUDGES, reference_order: Any = None,
                       n_categories: Optional[int] = None) -> ConnectivityResult:
    """B1 to B3 on a planned design (support counted from the planned cells at yield 1) or on observation rows.

    ``floors`` may carry ``situations_per_item`` and ``situations_per_category`` (effective registry values).
    ``n_categories`` makes a category with no data count as short; without it only observed categories are checked.
    """
    return _check_cells(_cells(design_or_obs), floors=floors, min_linking_judges=min_linking_judges,
                        reference_order=reference_order, n_categories=n_categories)
