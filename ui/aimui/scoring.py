# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Scoring for the local app.

placeholder_score is only for explicit mock demo mode. Live jobs build a seat order and
score through the calibrated seat scorer.
"""
import json
import math

from .labels import REFUSALS
from .seats import ENVIRONMENT_KIND, RESULT_KEYS_OF_ONE_DOCUMENT, not_started_body, process_pipe

PACK_MISMATCH = "PACK_MISMATCH"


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


def _seat_levels(seats, usable):
    """The level of the seat used for each judge. With no seat at the scoring level it is another level."""
    return {raw["judge"]: int(seats[raw["judge"]].level) for raw in usable}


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
        return {"state": "NO_SCOREABLE_READS", "document": None, "seat_data": data}
    doc = score_reads(bank, int(level), usable, seats, data.rho_cal_by_level)
    return {"state": "MULTI_ITEM", "document": doc, "bank": bank, "seat_data": data,
            "seat_levels": _seat_levels(seats, usable)}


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
        return {"state": "NO_SCOREABLE_READS", "document": None, "seat_data": data}
    cuts = load_cut_table()
    doc = score_portfolio(
        bank, int(level), usable, seats, data.rho_cal_by_level, cuts,
        n_texts=n_texts, lsl=lsl, target=target,
    )
    state = "PORTFOLIO" if int(n_texts or 1) > 1 else "MULTI_ITEM"
    if not doc.get("scored"):
        state = "OUT_OF_GRID" if doc.get("reason") == "OUT_OF_GRID" else state
    return {"state": state, "document": doc, "bank": bank, "seat_data": data,
            "seat_levels": _seat_levels(seats, usable)}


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


def score_with_pack(order_text, pack_id, seat_pipe=None):
    """One order scored with the seats of the named pack: (HTTP status, body).

    Same interpreter rule as SeatPipe.score, with --pack added so the pack selected at this moment is never read.
    Without a pack id the pipe scores with the selected pack, as before.
    """
    pipe = process_pipe() if seat_pipe is None else seat_pipe
    if not pack_id:
        return pipe.score(order_text)
    with pipe._lock:
        kept = pipe.kept
    last_environment = None
    for program in ([kept] if kept is not None else pipe.candidates()):
        got = pipe.run_child(program, ["--order", "-", "--pack", pack_id], order_text)
        try:
            doc = json.loads(got[1].decode("utf-8")) if got is not None else None
        except (ValueError, UnicodeDecodeError):
            doc = None
        if not isinstance(doc, dict) or not all(k in doc for k in RESULT_KEYS_OF_ONE_DOCUMENT):
            continue
        refusal = doc.get("refusal")
        if doc.get("scored") is False and isinstance(refusal, dict) and refusal.get("kind") == ENVIRONMENT_KIND:
            last_environment = got[1]
            continue
        with pipe._lock:
            pipe.kept = program
        return 200, got[1]
    if last_environment is not None:
        return 200, last_environment
    return 503, not_started_body()


def _pack_version(pack_id):
    """The calibration_version the scorer writes for this pack, or None when the pack cannot be loaded.

    Some packs have a calibration_version that does not hold the pack id, so the whole string is compared.
    """
    from aim.deploy.pack_select import load_seat_data
    try:
        return load_seat_data(pack_id=pack_id).calibration_version
    except Exception:
        return None


def refuse_other_pack(scored, pack_id):
    """The scored object unchanged, or a PACK_MISMATCH error with no number when another pack scored the order.

    A refusal that names no pack holds no number and passes unchanged.
    """
    doc = scored.get("document") if isinstance(scored, dict) else None
    if not pack_id or not isinstance(doc, dict):
        return scored
    used = doc.get("calibration_version")
    if used is None and not doc.get("scored"):
        return scored
    expected = _pack_version(pack_id)
    if expected is not None and used == expected:
        return scored
    return {
        "state": PACK_MISMATCH,
        "http_status": scored.get("http_status"),
        "document": None,
        "error": {
            "code": PACK_MISMATCH,
            "message": REFUSALS[PACK_MISMATCH],
            "pack_id": pack_id,
            "pack_calibration_version": expected,
            "scorer_calibration_version": used,
        },
        "order": scored.get("order"),
    }


def calibrated_score(level, ratings, seat_pipe=None, pack_id=None):
    """Score a live order with the seats of pack_id. Returns the scorer document or an error object."""
    order = order_document(level, ratings)
    raw = json.dumps(order).encode("utf-8")
    status, body = score_with_pack(raw, pack_id, seat_pipe)
    try:
        doc = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, AttributeError):
        return {"state": "SCORER_FAILED", "http_status": status, "document": None}
    return {"state": "CALIBRATED", "http_status": status, "document": doc, "order": order}
