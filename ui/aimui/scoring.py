# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Scoring for the local app.

placeholder_score is only for explicit mock demo mode. Live jobs build a seat order and
score through the calibrated seat scorer.
"""
import json
import math

from .seats import score as seat_score


def placeholder_score(categories):
    n = len(categories)
    if n == 0:
        return {"state": "NO_SCOREABLE_READS", "location": None, "standard_error": None, "n_scoreable": 0}
    if len(set(categories)) == 1:
        return {"state": "EXTREME", "location": None, "standard_error": None, "n_scoreable": n}
    mean = sum(categories) / n
    if n < 2:
        se = None
    else:
        var = sum((c - mean) ** 2 for c in categories) / (n - 1)
        se = math.sqrt(var / n)
    return {
        "state": "PLACEHOLDER",
        "location": round(mean, 4),
        "standard_error": None if se is None else round(se, 4),
        "n_scoreable": n,
    }


def order_document(level, ratings):
    """Seat order from (identity, category) ratings. No raw text and no key."""
    return {
        "schema": "aim.deploy." + "seat_order.v1",
        "level": int(level),
        "ratings": [{"identity": ident, "category": int(cat)} for ident, cat in ratings],
    }


def _seats_for_reads(level, item_reads, pack_id=None, nearest=False):
    from aim.deploy.pack_select import load_seat_data
    data = load_seat_data(pack_id=pack_id)
    seats = {}
    for raw in item_reads:
        ident = raw["judge"]
        key = (ident, int(level))
        if key in data.seats:
            seats[ident] = data.seats[key]
            continue
        if nearest:
            from aim.deploy.passive_runtime_bank import nearest_seat
            seat = nearest_seat(data, ident, level)
            if seat is not None:
                seats[ident] = seat
            continue
        for (name, _lv), seat in data.seats.items():
            if name == ident:
                seats[ident] = seat
                break
    usable = [raw for raw in item_reads if raw.get("judge") in seats and raw.get("item_id")]
    return data, seats, usable


def _bank_for_scoring(pack_id=None, bank=None):
    if bank is not None:
        return bank
    from aim.deploy.passive_runtime_bank import select_runtime_bank
    return select_runtime_bank(pack_id=pack_id)


def multi_item_score(level, item_reads, pack_id=None, bank=None):
    """Score usable (item, judge, category) reads with the multi-item adaptive engine."""
    from aim.deploy.multi_item_adaptive import score_reads
    bank = _bank_for_scoring(pack_id, bank)
    if not bank:
        return {"state": "HOLISTIC_FALLBACK", "document": None}
    if bank.get("pair_correlations_v3") is not None:
        data, seats, usable = _seats_for_reads(level, item_reads, pack_id, nearest=True)
    else:
        data, seats, usable = _seats_for_reads(level, item_reads, pack_id)
    if not usable:
        return {"state": "NO_SCOREABLE_READS", "document": None}
    doc = score_reads(bank, int(level), usable, seats, data.rho_cal_by_level)
    return {"state": "MULTI_ITEM", "document": doc, "bank": bank}


def portfolio_score(level, item_reads, pack_id=None, n_texts=1, lsl=None, target=None, bank=None):
    """Score a multi-text portfolio with honest across-text pooling."""
    from aim.deploy.multi_item_adaptive import load_cut_table
    from aim.deploy.portfolio_pooling import score_portfolio
    bank = _bank_for_scoring(pack_id, bank)
    if not bank:
        return {"state": "HOLISTIC_FALLBACK", "document": None}
    if bank.get("pair_correlations_v3") is not None:
        data, seats, usable = _seats_for_reads(level, item_reads, pack_id, nearest=True)
    else:
        data, seats, usable = _seats_for_reads(level, item_reads, pack_id)
    if not usable:
        return {"state": "NO_SCOREABLE_READS", "document": None}
    cuts = load_cut_table()
    doc = score_portfolio(
        bank, int(level), usable, seats, data.rho_cal_by_level, cuts,
        n_texts=n_texts, lsl=lsl, target=target,
    )
    state = "PORTFOLIO" if int(n_texts or 1) > 1 else "MULTI_ITEM"
    if not doc.get("scored"):
        state = "OUT_OF_GRID" if doc.get("reason") == "OUT_OF_GRID" else state
    return {"state": state, "document": doc, "bank": bank}


def active_portfolio_score(ratings, pack_id=None, lsl=None, target=None, fallback_level=10):
    """Score active-task ratings with independent-task pooling and Taguchi capability."""
    from aim.deploy.mhc_active_tasks import load_active_task_pack
    from aim.deploy.multi_item_adaptive import load_cut_table
    from aim.deploy.portfolio_pooling import score_active_portfolio
    from aim.deploy.pack_select import load_seat_data
    pack = load_active_task_pack()
    data = load_seat_data(pack_id=pack_id)
    cuts = load_cut_table()
    judges = sorted({row.get("judge") for row in ratings if row.get("judge")})
    doc = score_active_portfolio(
        pack, ratings, data=data, judges=judges,
        rho_cal_by_level=data.rho_cal_by_level, cuts=cuts,
        lsl=lsl, target=target, fallback_level=fallback_level,
    )
    return {"state": "ACTIVE_PORTFOLIO", "document": doc, "pack": pack}


def calibrated_score(level, ratings, seat_pipe=None):
    """Score a live order with the existing seat scorer pipe. Returns the scorer document or an error object."""
    order = order_document(level, ratings)
    raw = json.dumps(order).encode("utf-8")
    if seat_pipe is None:
        status, body = seat_score(raw)
    else:
        status, body = seat_pipe.score(raw)
    try:
        doc = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, AttributeError):
        return {"state": "SCORER_FAILED", "http_status": status, "document": None}
    return {"state": "CALIBRATED", "http_status": status, "document": doc, "order": order}
