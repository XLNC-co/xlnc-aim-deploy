"""The judge pool with failover: per level an ordered pool (best first), the top reachable members seated, never a
never_together pair together, linking judges first inside a tie group, B1 and B2 checked; when a seated judge is
unavailable it is retired for the run and the next-ranked member is promoted. The pool itself is data (the calibration
pack carries it, see pool_pack.py); this module only seats and fails over.

The state of a run (judge_pool_state.json) is written atomically before any read of a new seating is made.
"""
from __future__ import annotations

import copy
import hashlib
import itertools
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from aim.deploy import connectivity as _conn
def sha256_json(obj: Any) -> str:
    """Canonical JSON sha256 (sorted keys, compact separators, UTF-8)."""
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                                     default=str).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PlannedRead:
    plan_index: int
    item_id: str
    person_id: str
    judge_id: str
    order_or_period: Any = None


POOL_SCHEMA = "judge_pool.v1"
STATE_SCHEMA = "judge_pool_state.v1"
STATE_NAME = "judge_pool_state.json"
POOL_RULE_ID = "MCPK_POOL_FAILOVER"
POOL_RULE = ("Per level, judges are ranked by MCpk, best first; the top reachable members are seated, never a dependent pair together, with linking judges first inside a tie group; when a seated judge is unavailable it is retired for the run and the next-ranked member is promoted; the order pauses only when B1/B2 can no longer be met.")
#: the providers the caller has a transport for; a pool member on any other provider stays in the pool and is
#: skipped as unreachable with its reason
REACHABLE_PROVIDERS = ("hosted",)

POOL_INVALID = "POOL_INVALID"
POOL_RANKING_MISMATCH = "POOL_RANKING_MISMATCH"
POOL_EXHAUSTED = "POOL_EXHAUSTED"
POOL_STATE_INVALID = "POOL_STATE_INVALID"
#: parse_status (and missing_code) of the closing row the paid adapter writes for a retired judge's read whose last
#: row was a failed parse attempt: kept, excluded from the fit, never a parse-failure count of the judge
JUDGE_RETIRED = "JUDGE_RETIRED"
#: pause codes that name one judge and retire it at once (its own figures)
FAILOVER_DIRECT_CODES = ("PARSE_FAILURE_HOLD", "PARSE_SPIKE_PAUSED")
#: pause codes that retire the named judge only when a fresh provider listing no longer lists its model
FAILOVER_LISTING_CODES = ("TRANSPORT_PRESEND_REFUSED", "TRANSPORT_ERROR")

SKIP_UNREACHABLE_PROVIDER = "UNREACHABLE_PROVIDER"
SKIP_NO_PERFORMER = "NO_PERFORMER"
SKIP_NOT_LISTED = "NOT_LISTED"
SKIP_RETIRED = "RETIRED"
SKIP_ALREADY_SEATED = "ALREADY_SEATED"
SKIP_NEVER_TOGETHER = "NEVER_TOGETHER"

_MAX_LINK_ROUNDS = 64


class PoolError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


class PoolExhausted(PoolError):
    def __init__(self, detail: str) -> None:
        super().__init__(POOL_EXHAUSTED, detail)


class ListingUnavailable(RuntimeError):
    """The provider listing could not be read (network, HTTP refusal): availability is unknown, nothing is decided."""


# ---------------------------------------------------------------------------------------------------- ranking


# ---------------------------------------------------------------------------------------------------- structure

def _order_entries(pool: Mapping[str, Any]) -> list:
    return [pool["orders"][k] for k in sorted(pool["orders"], key=_okey)]


def _okey(k: Any) -> tuple:
    s = str(k)
    return (0, int(s), "") if s.isdigit() else (1, 0, s)


def members_at(pool: Mapping[str, Any], order: Any) -> list:
    return list(pool["orders"][str(order)]["members"])


def all_members(pool: Mapping[str, Any]) -> list:
    return sorted({m["judge_id"] for e in _order_entries(pool) for m in e["members"]})


def check_pool(pool: Any, planned: Sequence[Mapping[str, Any]], judge_family: Mapping[str, str],
               items_by_block: Mapping[str, Any], situations_by_block: Mapping[str, Any]) -> dict:
    """Structural check of a declared pool against its design (POOL_INVALID): the schema and rule id; one entry per
    planned order whose blocks are the planned rows' blocks; members unique, ranked 1..n with non-decreasing tie
    groups, each with a family, a provider and a model id; ``never_together`` pairs of members; and the planned rows
    exactly the pool's nominal seating (``nominal_planned``). Returns a deep copy."""
    bad = POOL_INVALID
    if not isinstance(pool, Mapping) or pool.get("schema") != POOL_SCHEMA:
        raise PoolError(bad, f"judge_pool.schema must be {POOL_SCHEMA!r}")
    if pool.get("rule_id") != POOL_RULE_ID:
        raise PoolError(bad, f"judge_pool.rule_id must be {POOL_RULE_ID!r}")
    seats = pool.get("seats_per_order")
    if isinstance(seats, bool) or not isinstance(seats, int) or seats < 1:
        raise PoolError(bad, "judge_pool.seats_per_order must be an integer >= 1")
    orders = pool.get("orders")
    if not isinstance(orders, Mapping) or not orders:
        raise PoolError(bad, "judge_pool.orders must be a non-empty object")
    planned_orders = {str(a["order"]) for a in planned}
    if set(map(str, orders)) != planned_orders:
        raise PoolError(bad, f"judge_pool orders {sorted(orders, key=_okey)} are not the planned orders "
                             f"{sorted(planned_orders, key=_okey)}")
    for key, e in orders.items():
        if not isinstance(e, Mapping):
            raise PoolError(bad, f"order {key}: not an object")
        if str(e.get("order")) != str(key):
            raise PoolError(bad, f"order {key}: its 'order' field is {e.get('order')!r}")
        if e.get("item_block") not in items_by_block or e.get("situation_block") not in situations_by_block:
            raise PoolError(bad, f"order {key}: undefined block")
        for a in planned:
            if str(a["order"]) == str(key) and (a["item_block"], a["situation_block"]) != (e["item_block"],
                                                                                           e["situation_block"]):
                raise PoolError(bad, f"order {key}: planned blocks differ from the pool's")
        members = e.get("members")
        if not isinstance(members, list) or not members:
            raise PoolError(bad, f"order {key}: members must be a non-empty list")
        ids, last_group = [], -1
        for n, m in enumerate(members, start=1):
            j = m.get("judge_id") if isinstance(m, Mapping) else None
            if not isinstance(j, str) or not j or j in ids:
                raise PoolError(bad, f"order {key}: member {n} has a missing or repeated judge_id")
            if m.get("rank") != n:
                raise PoolError(bad, f"order {key}: {j} has rank {m.get('rank')!r}, expected {n}")
            g = m.get("tie_group")
            if isinstance(g, bool) or not isinstance(g, int) or g < last_group or g > last_group + 1:
                raise PoolError(bad, f"order {key}: {j} tie_group {g!r} out of sequence")
            last_group = g
            if not m.get("provider") or not m.get("model_id"):
                raise PoolError(bad, f"order {key}: {j} has no provider or model_id")
            if j not in judge_family:
                raise PoolError(bad, f"order {key}: pool member {j} has no family in judge_family")
            ids.append(j)
        for p in e.get("never_together") or []:
            pair = p.get("judges") if isinstance(p, Mapping) else None
            if not isinstance(pair, list) or len(pair) != 2 or len(set(pair)) != 2 or not set(pair) <= set(ids) \
                    or not p.get("reason"):
                raise PoolError(bad, f"order {key}: never_together entry {p!r} is not a pair of members with a reason")
    out = json.loads(json.dumps(pool))
    try:
        nominal = nominal_planned(out, items_by_block, situations_by_block, judge_family)
    except PoolExhausted as exc:
        raise PoolError(bad, f"even with every member reachable the pool cannot seat the design: {exc.detail}") \
            from None
    if _rows_key(nominal) != _rows_key(planned):
        raise PoolError(bad, f"the planned rows are not the pool's nominal seating {_rows_key(nominal)}")
    return out


def _rows_key(rows: Iterable[Mapping[str, Any]]) -> list:
    return sorted((str(a["order"]), str(a["judge_id"]), str(a["item_block"]), str(a["situation_block"])) for a in rows)


def nominal_planned(pool: Mapping[str, Any], items_by_block: Mapping[str, Any], situations_by_block: Mapping[str, Any],
                    judge_family: Optional[Mapping[str, str]] = None) -> list:
    """The planned rows of the pool's seating with every member on a provider with a transport assumed listed (what the
    forecast and approval bind); a member on another provider is never in the nominal seating."""
    provider = {m["judge_id"]: str(m["provider"]) for e in _order_entries(pool) for m in e["members"]}
    got = seat_at_launch(pool, {"items_by_block": items_by_block, "situations_by_block": situations_by_block,
                                "judge_family": dict(judge_family or {})},
                         lambda j: None if provider.get(j) in REACHABLE_PROVIDERS else SKIP_UNREACHABLE_PROVIDER)
    return got["planned"]


# ---------------------------------------------------------------------------------------------------- seating

def _memo(available: Callable[[str], Optional[str]]) -> Callable[[str], Optional[str]]:
    cache: dict = {}

    def f(j: str) -> Optional[str]:
        if j not in cache:
            cache[j] = available(j)
        return cache[j]
    return f


def _conflict(pool: Mapping[str, Any], order: Any, judge: str, others: Iterable[str]) -> Optional[str]:
    others = set(others)
    for p in pool["orders"][str(order)].get("never_together") or []:
        a, b = p["judges"]
        if judge in (a, b):
            other = b if judge == a else a
            if other in others:
                return f"{SKIP_NEVER_TOGETHER}: with {other} at L{order} ({p['reason']})"
    return None


def _pick(pool: Mapping[str, Any], order: Any, n: int, avail: Callable[[str], Optional[str]], *,
          exclude: Mapping[str, str], company: Iterable[str], prefer: Iterable[str] = (),
          only: Optional[set] = None) -> tuple:
    """Walk the order's members by rank (tie groups kept together; inside a group ``prefer`` first) and take up to
    ``n``. Returns (chosen, skipped): every member walked past before the seats filled, with its reason."""
    prefer = set(prefer)
    company = set(company)
    chosen: list = []
    skipped: list = []
    for _g, grp in itertools.groupby(members_at(pool, order), key=lambda m: m["tie_group"]):
        grp = sorted(grp, key=lambda m: (0 if m["judge_id"] in prefer else 1, m["rank"]))
        for m in grp:
            if len(chosen) >= n:
                break
            j = m["judge_id"]
            if only is not None and j not in only:
                continue
            why = exclude.get(j) or avail(j) or _conflict(pool, order, j, company | set(chosen))
            if why:
                skipped.append({"judge_id": j, "order": pool["orders"][str(order)]["order"], "rank": m["rank"],
                                "reason": why})
                continue
            chosen.append(j)
        if len(chosen) >= n:
            break
    return chosen, skipped


def _design_of(pool: Mapping[str, Any], base: Mapping[str, Any], seated: Mapping[str, Sequence[str]]) -> dict:
    rows = []
    for key in sorted(seated, key=_okey):
        e = pool["orders"][key]
        for j in seated[key]:
            rows.append({"judge_id": j, "order": e["order"], "item_block": e["item_block"],
                         "situation_block": e["situation_block"]})
    return {"judge_family": dict(base.get("judge_family") or {}), "items_by_block": dict(base["items_by_block"]),
            "situations_by_block": dict(base["situations_by_block"]), "planned": rows}


def _links_ok(pool: Mapping[str, Any], base: Mapping[str, Any], seated: Mapping[str, Sequence[str]]) -> tuple:
    if any(not seated.get(k) for k in pool["orders"]):
        return False, [k for k in pool["orders"] if not seated.get(k)]
    res = _conn.check_connectivity(_design_of(pool, base, seated))
    short = [str(o) for o in (res.b2.get("short_orders") or [])]
    return bool(res.b1["pass"] and res.b2["pass"]), short


def _ensure_links(pool: Mapping[str, Any], base: Mapping[str, Any], seated: dict, avail: Callable[[str], Optional[str]],
                  *, retired: Iterable[str], read_at: Mapping[str, Iterable[str]]) -> list:
    """B1/B2 on the seating; a short order is linked by (a) adding at it the next-ranked member already seated at
    another order, else (b) seating one of its non-linking judges at another order where it is a member. Mutates
    ``seated`` and returns the additions; PoolExhausted when no addition can make B1/B2 hold."""
    retired = set(retired)
    added: list = []
    for _round in range(_MAX_LINK_ROUNDS):
        ok, short = _links_ok(pool, base, seated)
        if ok:
            return added
        empty = [k for k in pool["orders"] if not seated.get(k)]
        if empty:
            raise PoolExhausted(f"no reachable pool member left at orders {sorted(empty, key=_okey)}")
        progress = False
        for k in sorted(short, key=_okey):
            here = set(seated[k])
            elsewhere = {j for o, js in seated.items() if o != k for j in js}
            exclude = {**{r: SKIP_RETIRED for r in retired}, **{j: SKIP_ALREADY_SEATED for j in here}}
            got, _sk = _pick(pool, k, 1, avail, exclude=exclude, company=set(read_at.get(k, ())) | here,
                             only=elsewhere)
            if got:
                seated[k].append(got[0])
                added.append({"judge_id": got[0], "order": pool["orders"][k]["order"],
                              "why": f"B2: links L{pool['orders'][k]['order']} (seated at another order)"})
                progress = True
                break
            # (b) a non-linking judge seated here joins another order where it is a member
            linking = {j for j in elsewhere if j in here}
            for j in [x for x in seated[k] if x not in linking]:
                for o in sorted(pool["orders"], key=_okey):
                    if o == k or j in seated[o] or j not in {m["judge_id"] for m in members_at(pool, o)}:
                        continue
                    if avail(j) or _conflict(pool, o, j, set(read_at.get(o, ())) | set(seated[o])):
                        continue
                    seated[o].append(j)
                    added.append({"judge_id": j, "order": pool["orders"][o]["order"],
                                  "why": f"B2: links L{pool['orders'][k]['order']} (also seated at "
                                         f"L{pool['orders'][o]['order']})"})
                    progress = True
                    break
                if progress:
                    break
            if progress:
                break
            # (c) the next-ranked member of this order seated nowhere yet that is also a member of another order: it
            # is seated at both, so it links them
            seated_any = {j for js in seated.values() for j in js}
            for m in members_at(pool, k):
                j = m["judge_id"]
                if j in seated_any or j in retired or avail(j) or \
                        _conflict(pool, k, j, set(read_at.get(k, ())) | here):
                    continue
                other = next((o for o in sorted(pool["orders"], key=_okey) if o != k
                              and j in {x["judge_id"] for x in members_at(pool, o)}
                              and not _conflict(pool, o, j, set(read_at.get(o, ())) | set(seated[o]))), None)
                if other is None:
                    continue
                seated[k].append(j)
                seated[other].append(j)
                for o in (k, other):
                    added.append({"judge_id": j, "order": pool["orders"][o]["order"],
                                  "why": f"B2: links L{pool['orders'][k]['order']} and "
                                         f"L{pool['orders'][other]['order']} (next-ranked member of both)"})
                progress = True
                break
            if progress:
                break
        if not progress:
            raise PoolExhausted(f"B1/B2 cannot be met: orders {sorted(short, key=_okey)} have fewer than two "
                                "linking judges and no reachable pool member can link them")
    raise PoolExhausted("B1/B2 linking did not settle")


def seat_at_launch(pool: Mapping[str, Any], base: Mapping[str, Any], available: Callable[[str], Optional[str]]) -> dict:
    """The launch seating: per order the top ``seats_per_order`` reachable members (``available(judge)`` None when
    seatable, else the reason), never a ``never_together`` pair, linking judges first inside a tie group; then
    B1/B2 (``_ensure_links``). Returns {seated, skipped, expanded, planned}; PoolExhausted when it cannot hold."""
    avail = _memo(available)
    seats = int(pool["seats_per_order"])
    count: dict = {}
    for e in _order_entries(pool):
        for m in e["members"]:
            count[m["judge_id"]] = count.get(m["judge_id"], 0) + 1
    multi = {j for j, n in count.items() if n > 1}
    seated: dict = {}
    skipped: list = []
    for key in sorted(pool["orders"], key=_okey):
        got, sk = _pick(pool, key, seats, avail, exclude={}, company=(), prefer=multi)
        seated[key] = got
        skipped.extend(sk)
    expanded = _ensure_links(pool, base, seated, avail, retired=(), read_at={})
    return {"seated": seated, "skipped": skipped, "expanded": expanded,
            "planned": _design_of(pool, base, seated)["planned"]}


def availability(pool: Mapping[str, Any], performers: Mapping[str, Any], listed: Callable[[str], Optional[str]]
                 ) -> Callable[[str], Optional[str]]:
    """``available(judge)``: None when seatable now, else the recorded reason: its provider has no transport in this
    build (REACHABLE_PROVIDERS); the bound judge request gives it no performer; the provider does not list its model
    (``listed(model_id)``, which may raise ListingUnavailable)."""
    provider = {m["judge_id"]: str(m["provider"]) for e in _order_entries(pool) for m in e["members"]}

    def available(j: str) -> Optional[str]:
        p = provider.get(j)
        if p not in REACHABLE_PROVIDERS:
            return f"{SKIP_UNREACHABLE_PROVIDER}: provider {p!r} has no transport in this build"
        perf = performers.get(j)
        if not perf:
            return f"{SKIP_NO_PERFORMER}: the bound judge request names no performer for {j}"
        why = listed(str(perf["model_id"]))
        return None if why is None else f"{SKIP_NOT_LISTED}: {why}"
    return available


# ---------------------------------------------------------------------------------------------------- state

def new_state(pool: Mapping[str, Any], seating: Mapping[str, Any], base_plan_size: int, at: str) -> dict:
    read_at = {k: list(v) for k, v in seating["seated"].items()}
    return {"schema": STATE_SCHEMA, "rule_id": POOL_RULE_ID, "pool_sha256": sha256_json(pool),
            "launch": {"at": at, "seated": {k: list(v) for k, v in seating["seated"].items()},
                       "skipped": list(seating["skipped"]), "expanded": list(seating["expanded"]),
                       "planned": list(seating["planned"]), "base_plan_size": int(base_plan_size)},
            "events": [], "seated": {k: list(v) for k, v in seating["seated"].items()}, "retired": [],
            "read_at": read_at}


def load_state(run_dir: Path, pool: Mapping[str, Any]) -> Optional[dict]:
    p = Path(run_dir) / STATE_NAME
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PoolError(POOL_STATE_INVALID, f"{STATE_NAME}: {exc}") from None
    if doc.get("schema") != STATE_SCHEMA or doc.get("pool_sha256") != sha256_json(pool):
        raise PoolError(POOL_STATE_INVALID, f"{STATE_NAME} is not this run's pool state (schema or pool sha differs)")
    return doc


def write_state(run_dir: Path, state: Mapping[str, Any]) -> None:
    """Atomic: a temp file, fsynced, renamed over the state, the folder fsynced."""
    p = Path(run_dir) / STATE_NAME
    tmp = p.with_name(p.name + ".tmp")
    data = (json.dumps(state, sort_keys=True, indent=1) + "\n").encode("utf-8")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, p)
    dfd = os.open(str(p.parent), os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def seated_design(design: Mapping[str, Any], pool: Mapping[str, Any], state: Mapping[str, Any]) -> dict:
    """The design the run collects: the launch seating plus every judge promoted or added since (retired judges stay
    planned: their reads are kept). The pool itself stays on the design."""
    rows = [dict(a) for a in state["launch"]["planned"]]
    have = {(str(a["order"]), a["judge_id"]) for a in rows}
    for ev in state["events"]:
        for add in ev["seated_rows"]:
            k = (str(add["order"]), add["judge_id"])
            if k not in have:
                have.add(k)
                rows.append(dict(add))
    return dict(design, planned=rows)


def effective_plan(base_plan: Sequence[PlannedRead], state: Mapping[str, Any]) -> list:
    """The collection plan: the launch plan without the reads each failover moved, plus the reads it added (new
    plan indices, in the order recorded)."""
    dropped = {int(i) for ev in state["events"] for i in ev["dropped"]}
    out = [p for p in base_plan if p.plan_index not in dropped]
    for ev in state["events"]:
        for pi, iid, sid, jid, order in ev["new_reads"]:
            out.append(PlannedRead(int(pi), str(iid), str(sid), str(jid), order))
    return out


def failover(pool: Mapping[str, Any], base: Mapping[str, Any], state: dict, judge: str, trigger: Mapping[str, Any],
             available: Callable[[str], Optional[str]], plan: Sequence[PlannedRead], terminal: Callable[[int], bool],
             at: str) -> dict:
    """Retire ``judge`` for the rest of the run and promote the next-ranked reachable member at every order it held
    (never one that read there with a dependent partner, never a retired one; linking judges first inside a tie
    group), then B1/B2 again. Its unfinished reads (``terminal(plan_index)`` False) move to the promoted judge under
    new plan indices; reads of judges added to link an order cover that order's whole block. Returns the event and
    updates ``state`` in place; PoolExhausted (state untouched) when B1/B2 cannot be met."""
    if judge in state["retired"]:
        raise PoolError(POOL_STATE_INVALID, f"{judge} is already retired")
    avail = _memo(available)
    seated = copy.deepcopy(state["seated"])
    orders = [k for k in sorted(seated, key=_okey) if judge in seated[k]]
    if not orders:
        raise PoolError(POOL_STATE_INVALID, f"{judge} is not seated")
    retired = set(state["retired"]) | {judge}
    read_at = {k: set(v) for k, v in state["read_at"].items()}
    for k in orders:
        seated[k] = [j for j in seated[k] if j != judge]
    promoted, skipped = {}, []
    for k in orders:
        exclude = {**{r: SKIP_RETIRED for r in retired}, **{j: SKIP_ALREADY_SEATED for j in seated[k]}}
        prefer = {j for o, js in seated.items() if o != k for j in js}
        got, sk = _pick(pool, k, 1, avail, exclude=exclude, company=read_at.get(k, set()) | set(seated[k]),
                        prefer=prefer)
        skipped.extend(sk)
        if got:
            seated[k].append(got[0])
            promoted[k] = got[0]
    expanded = _ensure_links(pool, base, seated, avail, retired=retired, read_at=read_at)
    # the plan changes
    nxt = max((p.plan_index for p in plan), default=-1) + 1
    have = {(p.item_id, p.person_id, p.judge_id) for p in plan}
    dropped, kept, unreplaced, new_reads = [], [], [], []
    by_order: dict = {}
    for p in plan:
        if p.judge_id != judge:
            continue
        if terminal(p.plan_index):
            kept.append(p.plan_index)
        else:
            dropped.append(p.plan_index)
            by_order.setdefault(str(p.order_or_period), []).append(p)
    for k in orders:
        r = promoted.get(k)
        cells = sorted(by_order.get(str(pool["orders"][k]["order"]), []), key=lambda p: (p.person_id, p.item_id))
        if r is None:
            unreplaced.extend(p.plan_index for p in cells)
            continue
        for p in cells:
            if (p.item_id, p.person_id, r) in have:
                continue
            have.add((p.item_id, p.person_id, r))
            new_reads.append([nxt, p.item_id, p.person_id, r, p.order_or_period])
            nxt += 1
    for add in expanded:
        e = pool["orders"][str(add["order"])]
        for sid in sorted(map(str, base["situations_by_block"][e["situation_block"]])):
            for iid in sorted(map(str, base["items_by_block"][e["item_block"]])):
                if (iid, sid, add["judge_id"]) in have:
                    continue
                have.add((iid, sid, add["judge_id"]))
                new_reads.append([nxt, iid, sid, add["judge_id"], e["order"]])
                nxt += 1
    rows = []
    for k, r in sorted(promoted.items(), key=lambda kv: _okey(kv[0])):
        e = pool["orders"][k]
        rows.append({"judge_id": r, "order": e["order"], "item_block": e["item_block"],
                     "situation_block": e["situation_block"]})
    for add in expanded:
        e = pool["orders"][str(add["order"])]
        rows.append({"judge_id": add["judge_id"], "order": e["order"], "item_block": e["item_block"],
                     "situation_block": e["situation_block"]})
    event = {"n": len(state["events"]) + 1, "at": at, "retired": judge,
             "trigger": {"code": str(trigger.get("code")), "detail": str(trigger.get("detail") or "")[:500]},
             "orders": [pool["orders"][k]["order"] for k in orders],
             "promoted": {k: v for k, v in sorted(promoted.items(), key=lambda kv: _okey(kv[0]))},
             "skipped": skipped, "expanded": expanded, "seated_rows": rows,
             "kept_plan_indices": kept, "kept_label": "KEPT_READS_OF_RETIRED_JUDGE (never deleted)",
             "dropped": dropped, "unreplaced_plan_indices": unreplaced, "new_reads": new_reads,
             "seated_after": {k: list(v) for k, v in sorted(seated.items(), key=lambda kv: _okey(kv[0]))}}
    state["events"].append(event)
    state["seated"] = event["seated_after"]
    state["retired"] = sorted(retired)
    for k, js in seated.items():
        read_at.setdefault(k, set()).update(js)
    state["read_at"] = {k: sorted(v) for k, v in read_at.items()}
    return event


def report(state: Optional[Mapping[str, Any]]) -> Optional[dict]:
    """The run-context record of the pool: the launch seating with its skip reasons, every failover, and each retired
    judge's kept reads (labeled, never deleted)."""
    if state is None:
        return None
    return {"rule_id": state["rule_id"], "rule": POOL_RULE, "pool_sha256": state["pool_sha256"],
            "launch": {k: state["launch"][k] for k in ("seated", "skipped", "expanded")},
            "failovers": [{k: ev[k] for k in ("n", "at", "retired", "trigger", "orders", "promoted", "skipped",
                                              "expanded", "kept_plan_indices", "kept_label",
                                              "unreplaced_plan_indices")}
                          | {"moved_reads": len(ev["dropped"]), "new_reads": len(ev["new_reads"])}
                          for ev in state["events"]],
            "retired": list(state["retired"]), "seated_now": state["seated"]}


__all__ = ["POOL_SCHEMA", "POOL_RULE", "POOL_RULE_ID", "STATE_NAME", "REACHABLE_PROVIDERS", "POOL_INVALID",
           "POOL_RANKING_MISMATCH", "POOL_EXHAUSTED", "POOL_STATE_INVALID", "JUDGE_RETIRED", "FAILOVER_DIRECT_CODES",
           "FAILOVER_LISTING_CODES", "PoolError", "PoolExhausted", "ListingUnavailable",
           "check_pool", "nominal_planned", "seat_at_launch", "availability", "new_state", "load_state",
           "write_state", "seated_design", "effective_plan", "failover", "report", "members_at", "all_members"]
